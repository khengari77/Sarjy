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

`reserve_in_transaction` is the only writer. It rejects a provider outside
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
| `reserve` | Runs the same reservation in the caller's session, commits on success and rolls back on error. | `db`, `provider`, `characters`, keywords → `dict` |
| `guarded_openai_request` | Commits an OpenAI reservation in a dedicated session before delivering the request; never touches the caller's session; delivery errors keep the reservation. | session or factory, request callable → request result |
| `reserve_jev_request` | Reserves one Jev request in its own committed session; any error returns `False` and nothing raises. | factory, `limit` → `bool` |

Module tables: `REQUEST_UNITS` = `openai` 20 000, `deepseek` 7 000, `jev` 1,
`memory_producer` 1; `DAILY_LIMITS` = `openai` 1 000 000, `deepseek` 250 000,
`deepgram_tts` 50 000, `jev` 2 000, `memory_producer` 1 000;
`CHARACTER_PROVIDERS = frozenset({"deepgram_tts"})`; `UNIT_LABELS` maps `deepgram_tts`
to `characters`, `jev` and `memory_producer` to `requests`, and everything else to
`micro_usd`.

### Caller overrides

`POST /internal/development/reserve` forwards `body.characters` and, for `deepseek`, the
configured `deepseek_request_micro_usd` and `deepseek_daily_micro_usd`; for
`deepgram_tts` it forwards `deepgram_daily_characters`. When
`deepseek_budget_enabled` is false and the provider is `deepseek`, the route returns
`enabled: false`, `reserved_units: 0` and `remaining_units: null` without charging. The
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
| `budget_day` | Rejects a naive datetime, converts to `Africa/Tripoli` and returns the ISO date. | aware `datetime` → `str` |

Constants: `OPENAI_DAILY_MICRO_USD = 1_000_000`,
`OPENAI_REQUEST_MICRO_USD = 20_000`, `DEEPGRAM_DAILY_CHARACTERS = 50_000`,
`DEEPSEEK_DAILY_MICRO_USD = 250_000`, `JEV_DAILY_REQUESTS = 2000`,
`MEMORY_PRODUCER_DAILY_UNITS = 1000`, `DEEPSEEK_MAX_INPUT_TOKENS = 16_384`,
`DEEPSEEK_MAX_OUTPUT_TOKENS = 1_024`,
`DEEPSEEK_PEAK_INPUT_MICRO_USD_PER_MILLION = 300_000`,
`DEEPSEEK_PEAK_OUTPUT_MICRO_USD_PER_MILLION = 1_200_000`,
`DEEPSEEK_MINIMUM_REQUEST_MICRO_USD` (6144, computed at import),
`DEEPSEEK_REQUEST_MICRO_USD = 7_000`, and
`DEEPSEEK_MAX_REQUEST_BYTES = 16_384`.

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
| `configured_keys` | Returns the credential attribute names that are set, from `KEYS.values()` plus `DEEPSEEK_API_KEY`. | `Settings` → `set[str]` |
| `default_tts` | Returns the fixed TTS default `DEEPGRAM_TTS`. | → `tuple[str, str]` |
| `tts_credential_key` | Returns the credential key for the default TTS provider. | `Settings` → `str` |
| `default_llm` | Returns `("openai_direct", "gpt-6-luna")` when `default_llm_provider == "openai_direct"`, else `("deepseek_direct", "deepseek-flash")`. | `Settings` → `tuple[str, str]` |

`configured_keys` lowercases each key name to find the attribute, so it reports
`DEEPGRAM_API_KEY`, `OPENAI_API_KEY` and `DEEPSEEK_API_KEY` when present. The module
reads no table and makes no provider call.

Tests: `tests/test_budget.py::test_settings_boot_without_voice_ids_and_fall_back_to_the_deepgram_default`
and `::test_malformed_voice_allow_list_still_fails_at_boot` cover the settings/default
shape used here.
