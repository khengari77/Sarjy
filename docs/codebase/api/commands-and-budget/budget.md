# Budget

This file covers the durable provider spending ledger (`services/budget.py`), the pure
limits and calendar-day helper (`domain/budget.py`), and the neighbouring pipeline
settings reader (`services/pipeline_settings.py`). A reservation is a conservative cap
written before a provider request, never an invoice total, and the ledger is monotonic
per day: nothing refunds or settles a reservation.

## Where it sits

- `routes/worker.py` serves `POST /internal/development/reserve` with
  `reserve` (aliased there as the development reservation) and maps
  `ValueError` to HTTP 429.
- `app/main.py` builds the Jev reserve callback from `reserve_jev_request`.
- `services/titles.py` uses `guarded_openai_request` and `reserve`;
  `services/memory.py` uses `guarded_openai_request` and `reserve_in_transaction`;
  `services/memory_producer.py` uses `reserve`.
- `domain/budget.py` is imported by `services/budget.py`, `app/config.py`,
  `services/titles.py`, `services/memory_producer.py` and `services/voice-agent/main.py`
  (plus tests).
- `services/pipeline_settings.py` is imported only by `routes/system.py` and
  `routes/voice.py`; it reads credentials and defaults and never touches
  `development_budgets`.
- The ledger table is `development_budgets` with primary key `(day, provider)` and a
  `reserved_units` counter.

Source: [`services/budget.py`](../../../../apps/api/app/services/budget.py),
[`domain/budget.py`](../../../../apps/api/app/domain/budget.py),
[`services/pipeline_settings.py`](../../../../apps/api/app/services/pipeline_settings.py).

## Walkthrough

`reserve_in_transaction` is the writer for reservations; `record_spend` is the second writer, for DeepSeek
spend that already happened (see "DeepSeek: real spend"). `reserve_in_transaction` rejects a provider outside
`DAILY_LIMITS`, chooses units (the explicit argument, else the character count for
`deepgram_tts`, else `REQUEST_UNITS[provider]`), chooses the limit (explicit or the
module cap), and rejects `units <= 0` or `units > limit` with
`DAILY_BUDGET_EXHAUSTED` before any SQL. It computes the Tripoli day with `budget_day` and
calls `insert_or_increment`, which is one statement:

```
INSERT ... ON CONFLICT (day, provider)
DO UPDATE SET reserved_units = reserved_units + N
WHERE reserved_units <= limit - N
RETURNING reserved_units
```

A `None` return means the increment was refused (or the helper rejected the amount), so
the function raises `DAILY_BUDGET_EXHAUSTED`. Success returns
`{day, provider, reserved_units, remaining_units, unit}`.

`reserve` runs the same statement in the caller's session and owns the commit/rollback
boundary; the docstring requires a clean session. `guarded_openai_request` accepts either a
session factory or an existing session (used only to discover its engine), commits one
OpenAI reservation in a fresh session before calling the request callable, and never
commits or rolls back the caller's business session. A delivery failure keeps the charge.
`reserve_jev_request` reserves one Jev request in its own committed session and returns
`False` on any exception, deliberately conflating exhaustion with an unavailable ledger.

```mermaid
sequenceDiagram
    participant C as caller (worker / titles / memory)
    participant B as budget.reserve_in_transaction
    participant U as insert_or_increment
    participant DB as development_budgets
    C->>B: provider, units, limit, now
    B->>B: validate provider, units, limit
    B->>B: day = budget_day(now)
    B->>U: one conditional upsert
    U->>DB: INSERT ... ON CONFLICT DO UPDATE ... RETURNING
    alt reserved_units returned
        DB-->>U: new reserved_units
        U-->>B: reserved_units
        B-->>C: snapshot with remaining_units
    else refused
        DB-->>U: no row
        U-->>B: None
        B-->>C: ValueError DAILY_BUDGET_EXHAUSTED
    end
```

## `services/budget.py`

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `reserve_in_transaction` | Validates provider, units and limit, computes the Tripoli day, runs the single conditional upsert and returns the ledger snapshot. | `db`, `provider`, `characters`, `now`, `units`, `limit` → `dict` |
| `record_spend` | Adds units already spent to the day's row in the caller's transaction; an unconditional upsert that is never refused and may pass the limit. `units <= 0` does nothing. | `db`, `provider`, `units`, `now` → `None` |
| `spent_out` | Whether the day's recorded spend (`None`: nothing yet) has reached the limit. | spend or `None`, limit → `bool` |
| `reserve` | Runs the same reservation in the caller's session, commits on success and rolls back on error. | `db`, `provider`, `characters`, keywords → `dict` |
| `guarded_openai_request` | Commits an OpenAI reservation in a dedicated session before delivering the request; never touches the caller's session; delivery errors keep the reservation. | session or factory, request callable → request result |
| `reserve_jev_request` | Reserves one Jev request in its own committed session; any error returns `False` and nothing raises. | factory, `limit` → `bool` |
| `set_global_limits` | Sets the module switch `_GLOBAL_LIMITS["enabled"]`; `create_app` calls it with `Settings.global_limits_enabled`. | `bool` → `None` |
| `global_limits_enabled` | Reads the module switch. | → `bool` |

Module tables: `REQUEST_UNITS` = `openai` 20 000, `deepseek` 7 000, `jev` 1,
`memory_producer` 1; `DAILY_LIMITS` = `openai` 1 000 000, `deepseek` 250 000,
`deepgram_tts` 50 000, `jev` 2 000, `memory_producer` 1 000;
`CHARACTER_PROVIDERS = frozenset({"deepgram_tts"})`; `UNIT_LABELS` maps `deepgram_tts`
to `characters`, `jev` and `memory_producer` to `requests`, and everything else to
`micro_usd`.

### Global limits switch

When `GLOBAL_LIMITS_ENABLED=false`, `reserve_in_transaction` returns early before any
validation or SQL with `{"day", "provider", "enabled": False, "reserved_units": 0,
"remaining_units": None, "unit"}`. No ledger row is written, so every caller of `reserve`,
`guarded_openai_request` and `reserve_jev_request` passes. The per-user usage window
below is the guard then.

## `services/usage.py` and `domain/usage.py` — per-user usage window

A window opens at the owner's first charged turn and lasts `USAGE_WINDOW_HOURS`. Cost is
counted in Sarjy tokens: every model call's completion tokens plus its prompt tokens
divided by `USAGE_INPUT_DIVISOR`. The whole feature is off unless `USAGE_LIMIT_ENABLED=true`.
Table: `usage_windows` (`UsageWindow`, migration `0022_usage_windows`). Times are epoch
seconds.

Source: [`services/usage.py`](../../../../apps/api/app/services/usage.py),
[`domain/usage.py`](../../../../apps/api/app/domain/usage.py).

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `sarjy_tokens` | Sums prompt and completion over all calls (negatives clamp to 0) and returns `completion + prompt // input_divisor`; `input_divisor < 1` raises `ValueError`. | calls, `input_divisor` → `int` |
| `WindowState` | Frozen dataclass `tokens_used`, `limit`, `resets_at` (epoch seconds or `None`); `exhausted` is `tokens_used >= limit`; `percent_used` is capped at 100. | — |
| `window_state` | A missing or expired window reads as a fresh empty one with `resets_at=None`. | `started_at`, `tokens_used`, `now`, `window_seconds`, `limit` → `WindowState` |
| `current` | Reads the owner's `UsageWindow` row and returns its `window_state`. | `db`, owner, config, `now` → `WindowState` |
| `check` | `None` when disabled or not exhausted; else `{"code": USAGE_LIMIT_REACHED, "resets_at", "resets_in_seconds"}`. | `db`, owner, config, `now` → `dict \| None` |
| `charge` | One `INSERT ... ON CONFLICT DO UPDATE` built with `insert_for`; its `CASE` restarts an expired window with this turn's tokens or adds them to the open one. Tokens `<= 0` return 0 with no SQL. | `db`, owner, tokens, config, `now` → new total `int` |
| `USAGE_LIMIT_REACHED` | The refusal code string. | — |
| `refusal` | `check` for a window row the caller already read (turn start reads it with its locked statement). | row or None, config → refusal detail or None |
| `_window_seconds` / `_now` | Window length in seconds; the injected or current epoch second. | — |

Rules: only a window that is already used up refuses a turn, so a reply is never cut off
and one reply may overshoot the limit. The single statement means concurrent charges at
the window edge never lose an update (`tests/test_action_leases_postgres.py`).
Callers: `routes/worker.py` (`_refuse_if_used_up`, `_record_turn_metrics`) and
`routes/usage.py`. Tests: `tests/test_usage_window.py`, `tests/test_worker_usage.py`.

### DeepSeek: real spend

The model's daily budget is not reserved per call. It is counted from what each turn reports:

- **Counted** in `_record_turn_metrics` (`routes/worker.py`): `deepseek_cost_micro_usd(usage_calls)` is added
  to the day's `deepseek` row with `record_spend`, in the transaction that inserts the metrics row, so a
  replayed upload adds nothing. `record_spend` is an unconditional increment: the money is already spent,
  so the row may pass the limit.
- **Checked** at `POST /internal/agent/turn/start`: `_refuse_if_spent` reads the day's row from the locked
  turn-start statement and answers 429 `DAILY_BUDGET_EXHAUSTED` when `spent_out(spent, deepseek_daily_micro_usd)`.
- **Switch:** `deepseek_budget_enabled`. `GLOBAL_LIMITS_ENABLED` does not apply to it.

`deepseek_cost_micro_usd` prices uncached prompt tokens at `DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION`,
cached ones at `DEEPSEEK_PEAK_CACHE_HIT_MICRO_USD_PER_MILLION` (6 000, from DeepSeek's price list for
`deepseek-flash` on 1 Dec 2026) and completion tokens at `DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION`, summed
over the turn's calls and rounded up. Peak prices are used at every hour (off-peak is half), and a call that
reports no cache split is priced as uncached, so a reported call is never understated.

Consequences: the cap is applied to the next turn, so the day can end above it by the turns that were
running. A model call cancelled before it reported usage, and a turn whose metrics upload never arrives, are
not counted. Title generation still reserves a fixed estimate into the same row through `reserve`
(`services/titles.py`), which follows `GLOBAL_LIMITS_ENABLED`.

Tests: `tests/test_deepseek_budget.py`.

### Caller overrides

`POST /internal/development/reserve` forwards `body.characters` and, for
`deepgram_tts`, `deepgram_daily_characters`. For `deepseek` the route always returns
`enabled: false`, `reserved_units: 0` and `remaining_units: null` without charging (see
"DeepSeek: real spend" below). The
Jev callback uses `jev_daily_requests`.

### Invariants and gotchas

- A provider outside `DAILY_LIMITS` is a programming error →
  `ValueError("Unsupported development budget")`.
- `units <= 0` or `units > limit` raises `DAILY_BUDGET_EXHAUSTED` before any SQL.
- One statement means concurrent writers cannot lose an increment or exceed the limit on
  the conflict path. `insert_or_increment` itself refuses `amount <= 0` or
  `amount > limit`.
- There is no settle, refund or release path. `reserved_units` only increases for a
  `(day, provider)` row, and a request that later fails keeps its reservation. The reset
  is the next day's row.
- `budget_day` requires an aware datetime and converts to `Africa/Tripoli`; a naive
  datetime raises `ValueError("An aware timestamp is required")`.
- `reserve` is the compatibility boundary that owns commit/rollback and must be used with
  a clean session.
- `guarded_openai_request` builds a new `async_sessionmaker` from the caller's engine, so
  a later rollback of the caller cannot un-charge the budget; it never commits or rolls
  back the caller's session.
- `reserve_jev_request` returning `False` means "do not send"; the caller treats it as a
  miss, not an error.

### Tests

`tests/test_budget.py` (Tripoli day, provider separation and restart survival,
concurrency and next-day reset, single statement, refusal keeping the total,
accumulation, exact-limit boundary), `tests/test_budget_transactions.py`,
`tests/test_worker_budget.py` (TTS reservation before text reaches the provider,
exhausted budget not forwarding text, request bounds), `tests/test_deepseek_budget.py`,
`tests/test_context_provider_budget.py`,
`tests/test_jev_ui_commands.py::test_jev_ledger_counts_requests_and_denies_at_limit`,
and `tests/test_day2_boundaries.py`.

## `domain/budget.py`

Purpose: pure constants and the calendar-day helper; conservative reservations, never
invoice totals.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `deepseek_reservation_micro_usd` | Worst-case micro-USD for 16 384 input plus 1 024 output tokens at peak prices, rounded up. | input/output tokens → `int` |
| `deepseek_cost_micro_usd` | What a turn's model calls cost at peak prices from their reported tokens (`prompt`, `completion`, optional `cached`), rounded up. | iterable of call mappings → `int` |
| `budget_day` | Rejects a naive datetime, converts to `Africa/Tripoli` and returns the ISO date. | aware `datetime` → `str` |

Constants: `OPENAI_DAILY_MICRO_USD = 1_000_000`,
`OPENAI_REQUEST_MICRO_USD = 20_000`, `DEEPGRAM_DAILY_CHARACTERS = 50_000`,
`DEEPSEEK_DAILY_MICRO_USD = 250_000`, `JEV_DAILY_REQUESTS = 2000`,
`MEMORY_PRODUCER_DAILY_UNITS = 1000`, `DEEPSEEK_MAX_INPUT_TOKENS = 16_384`,
`DEEPSEEK_MAX_OUTPUT_TOKENS = 1_024`,
`DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION = 300_000`,
`DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION = 1_200_000`,
`DEEPSEEK_PEAK_CACHE_HIT_MICRO_USD_PER_MILLION = 6_000`,
`DEEPSEEK_MINIMUM_REQUEST_MICRO_USD` (6144, computed at import),
`DEEPSEEK_REQUEST_MICRO_USD = 7_000`, and
`DEEPSEEK_MAX_REQUEST_BYTES = 192_000` (its own limit, no longer tied to the token cap).

Gotcha: the charged DeepSeek amount (7 000) is larger than the computed minimum (6 144).
`config.Settings` validates `minimum <= request <= daily` when the DeepSeek budget gate is
enabled.

Tests: `tests/test_budget.py::test_budget_day_is_tripoli_calendar_day`,
`tests/test_worker_budget.py::test_deepseek_request_bound`,
`tests/test_deepseek_budget.py` (including
`::test_reservation_covers_the_peak_token_bound` and
`::test_invalid_enabled_configuration_fails_fast`).

## `services/pipeline_settings.py`

Purpose: read provider configuration without leaking `Settings` into the domain. It is a
neighbour, not part of command or budget decisions.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `configured_keys` | Returns the credential attribute names that are set, from `KEYS.values()`. | `Settings` → `set[str]` |
| `default_tts` | Returns the fixed TTS default `DEEPGRAM_TTS`. | → `tuple[str, str]` |
| `default_llm` | Returns `DEEPSEEK_LLM`, `("deepseek_direct", "deepseek-flash")`, the only generation model. | `Settings` → `tuple[str, str]` |

`configured_keys` lowercases each key name to find the attribute, so it reports
`DEEPGRAM_API_KEY` and `DEEPSEEK_API_KEY` when present. The module
reads no table and makes no provider call.

Tests: `tests/test_budget.py::test_settings_boot_without_voice_ids_and_fall_back_to_the_deepgram_default`
and `::test_malformed_voice_allow_list_still_fails_at_boot` cover the settings/default
shape used here.
