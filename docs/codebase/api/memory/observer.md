# The background Jev memory observer

This file covers the background observer for **Automatic** memory mode: the
service that asks Jev to rate a finalized user turn (`services/memory_observer.py`)
and the shared `auto` save gate it calls (`services/memory_save.py`). The pure
question wording and decision rule it reuses live in `domain/memory_observer.py`
and are documented in [search-and-tools.md](search-and-tools.md). The observer
runs off the reply path, behind a default-off flag, and every ordinary failure
is a quiet no-op.

## Purpose

After a user turn is finalized, the observer asks Jev three choice questions
about that turn: does it state a lasting fact, which sensitivity tier fits it,
and does it retract an earlier fact. When the answers allow it, the server
extracts at most one fact with the DeepSeek title model and then either saves it
without asking (`auto` mode), leaves a pending proposal for the browser card, or
does nothing. It never edits the reply and never blocks the turn.

## Where it sits

- `routes/worker.py` owns the lifecycle. `_schedule_memory_observer` is called
  from the `finalize` route after the reply row is committed, and queues
  `run_memory_observer` on `BackgroundTasks`. It runs only when
  `config.memory_observer_enabled` is true, `body.status == "completed"`, the
  triggering turn is a `user` turn, the text is neither an exact nor an
  unsupported command, `app.state.ui_classifier` is the live `JevUiClient`,
  `turn_armed_memory_proposal` is false (turn start did not arm a spoken
  "should I remember?" question, which only the user may answer) and
  `turn_has_memory_tool_call` is false. `_eligible` re-checks
  `turn_armed_memory_proposal` on the reloaded turn.
- `services/memory_observer.py` imports `build_observer_request`,
  `parse_observer_response`, `observer_plan`, `MAX_OBSERVER_CHARS` and
  `ObserverAnswers` from `domain/memory_observer.py`; `classify_sensitivity`,
  `combine`, `has_long_number` and `Decision` from `domain/memory_policy.py`;
  `reserve` from `services/budget.py`; `load_effective_memory_mode` from
  `services/memory_mode.py`; `MEMORY_PRODUCER_PROVIDER` from
  `services/memory_producer.py`; `memory_propose_tool` from
  `services/memory_tools.py`; `save_without_asking` from
  `services/memory_save.py`; and `DEEPSEEK_TITLE_MODEL`, `DEEPSEEK_TITLE_URL`
  and `_message_content` from `services/titles.py`.
- `services/memory_save.py` is the shared `auto` save gate. Both the reply
  flow's `_save_without_asking` in `routes/worker.py` and the observer's
  `_write` call `save_without_asking`, so a model-proposed fact passes the same
  policy, keyword, conflict and hidden-fact checks on both paths.
- The Jev call goes through `JevUiClient.ask` (`services/jev_ui.py`) and the
  DeepSeek call reuses the title model, so the observer adds no new provider
  client.

## Walkthrough

1. **Schedule.** `_schedule_memory_observer` builds no work unless the flag,
   status, role, command and memory-tool checks all pass. It passes
   `config.memory_producer_daily_units` as the budget limit and
   `_memory_secret(config)` as the signing secret.
2. **Eligibility.** `run_memory_observer` returns immediately when `jev` is
   `None` or the secret is empty. `_observe` builds `key = observer_key(turn_id)`
   (`memobs:<turn_id>`, cut to 100 characters) and calls `_eligible`: the
   conversation must exist, not be deleted and belong to the owner; the turn
   must exist, belong to that conversation and be a `user` turn; the key must not
   already appear in `context_operations` or `memory_write_requests`; and the
   effective memory mode must be `auto`.
3. **Keyword floor.** `_observe` computes
   `floor = classify_sensitivity(user_text)` and returns before any provider
   call when the text hits the `credential` tier, contains a long number
   (`has_long_number`) or exceeds `MAX_OBSERVER_CHARS` (2000).
4. **Rate with Jev.** `_jev_answers` calls `jev.ask(key, build_observer_request(user_text))`
   and parses the body with `parse_observer_response`. A raised exception or a
   malformed body becomes `None` and logs `memory observer skipped: JEV_FAILURE`.
   `observer_plan("auto", floor, answers, explicit=False)` is checked before
   extraction: `SKIP` (no fact, credential, or not `auto`) ends the run.
5. **Extract one fact.** `_extract` returns when the DeepSeek key is blank. With
   `reserve_budget` true it opens a session and calls
   `reserve(db, MEMORY_PRODUCER_PROVIDER, units=1, limit=budget_limit)`; a
   `ValueError` (a refused reservation) logs `memory observer skipped: BUDGET`
   and returns. `fetch_observer_fact` then POSTs the title model once
   under `OBSERVER_FACT_TIMEOUT_SECONDS`, asking for strict JSON
   `{"fact": "..."}`. The plan is recomputed with
   `combine(floor, classify_sensitivity(fact))`, so the keyword floor can raise
   the model's tier but never lower it. A `SKIP` plan writes nothing.
6. **Propose, then maybe save.** `_write` reopens a session and re-checks the
   conversation, the effective mode and `_already_observed`, then calls
   `memory_propose_tool` with `confirmation_id=key`. This records one pending
   `memory_write_requests` row. When the plan is not `Decision.SAVE` (the `ASK`
   branch), `_write` stops and the proposal stays pending for the browser card.
   When the plan is `SAVE`, it calls
   `save_without_asking(..., idempotency_key=key)`.
7. **The shared save gate.** `save_without_asking` re-reads the proposal with
   `proposal_summary`, requires `plan_for_proposal("auto", fact, explicit=False,
   negated=negated) is Decision.SAVE`, `latin_only(fact)` (the English keyword
   net cannot judge another script), no `has_long_number`, no
   `proposal_conflicts` and no `hidden_fact_exists`. It then re-reads the
   effective mode: `off` returns a `MEMORY_OFF` rejection, a mode other than
   `auto` keeps the proposal, and `auto` calls `auto_commit_memory` with
   `MemoryService`. Any leftover doubt keeps the proposal instead of saving it.

```mermaid
sequenceDiagram
    participant W as routes/worker.py
    participant O as run_memory_observer
    participant DB as database
    participant J as JevUiClient.ask
    participant B as budget ledger
    participant D as DeepSeek title model
    participant S as save_without_asking
    W->>O: BackgroundTasks (flag, completed, no memory tool)
    O->>DB: _eligible (owner, user turn, auto, not memobs key)
    O->>O: classify_sensitivity and keyword floor
    O->>J: ask(memobs:<turn_id>, build_observer_request)
    J->>B: reserve one jev request
    J->>J: POST observer questions
    J-->>O: answers or None
    O->>O: parse_observer_response + observer_plan
    alt SKIP
        O-->>W: return, no write
    else ASK or SAVE
        O->>B: reserve one memory_producer unit
        O->>D: POST fact JSON (8 s)
        D-->>O: {"fact": ...} or failure
        O->>DB: memory_propose_tool(confirmation_id=key)
        alt ASK
            O-->>W: pending proposal only
        else SAVE
            O->>S: save_without_asking(idempotency_key=key)
            S->>DB: auto_commit_memory (journal + memory)
        end
    end
```

## `services/memory_observer.py`

> `apps/api/app/services/memory_observer.py`

Purpose (module docstring): after a finalized user turn, Jev rates whether the
turn states a lasting fact, its sensitivity tier and whether it retracts an
earlier fact; the server then saves, asks or skips. The observer runs off the
reply path, behind a default-off flag.

### Constants

| Constant | Value | Meaning |
|---|---|---|
| `MAX_OBSERVER_FACT_CHARS` | `200` | An extracted fact longer than this is rejected. |
| `OBSERVER_FACT_TIMEOUT_SECONDS` | `8.0` | DeepSeek extraction deadline, also the `fetch_observer_fact` default. |
| `MEMORY_TOOL_NAMES` | `("memory_propose", "memory_forget", "memory_recall")` | `tool_calls.name` values that mark a turn as already handled on the reply path. |
| `KEY_PREFIX` | `"memobs:"` | Prefix of the per-turn idempotency key. |
| `_SYSTEM_PROMPT` | at most one durable personal fact; only `{"fact": "..."}`; at most 200 characters; only the user's turn; never credentials, identity or card numbers, phone numbers or email addresses; `{"fact": ""}` when none | Extraction prompt. |

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ObserverJev` | Protocol for the injected client: `async ask(request_id, body)`. | → `dict \| None` |
| `parse_observer_fact_content` | Strictly reads the model JSON: a string that parses to a dict whose `fact` is a non-empty string of at most `MAX_OBSERVER_FACT_CHARS`; everything else is `None`. | content → `str \| None` |
| `build_observer_fact_messages` | Builds `[{system: _SYSTEM_PROMPT}, {user: "User: …"}]`, truncating the user text to `MAX_OBSERVER_CHARS`. | user text → `list[dict[str, str]]` |
| `fetch_observer_fact` | `fetch_observer_fact(user_text, *, api_key, transport=None, timeout=8.0) -> str \| None`. Blank key or text → `None`; POSTs `DEEPSEEK_TITLE_URL` with `DEEPSEEK_TITLE_MODEL`, `temperature=0`, `max_tokens=200`, `thinking={"type": "disabled"}` and `stream=False`; `TimeoutError`, `httpx.HTTPError` and `ValueError` → `None`; parses `_message_content(data)`. | user text, key → `str \| None` |
| `observer_key` | `f"{KEY_PREFIX}{turn_id}"[:100]`. | turn id → `str` |
| `turn_armed_memory_proposal` | True when the turn snapshot holds a `memory_proposal` dict, i.e. turn start armed a spoken proposal; the observer then never writes, so a spoken "no" always wins. | turn → `bool` |
| `turn_has_memory_tool_call` | True when any `tool_calls` row for this turn has a name in `MEMORY_TOOL_NAMES`. | db, turn id → `bool` |
| `_already_observed` | True when a `context_operations` row has this `idempotency_key` or a `memory_write_requests` row has this `request_key` for the owner. | db, owner, key → `bool` |
| `_eligible` | Re-reads the conversation and user turn, requires the owner, no deletion, `_already_observed` false and effective mode `auto`. | sessions, conversation/owner/turn ids, key → `bool` |
| `_jev_answers` | Calls `jev.ask` and `parse_observer_response`; any exception logs `JEV_FAILURE` and returns `None`. | jev, key, user text → `ObserverAnswers \| None` |
| `_extract` | Reserves one `memory_producer` unit (when enabled), fetches the fact, re-plans with the keyword floor and returns `(fact, plan)` only when the plan is not `SKIP`. | sessions, user text, floor, answers, DeepSeek key, budget limit, flags → `tuple[str, Decision] \| None` |
| `_write` | Re-checks the conversation, mode and idempotency; proposes with `confirmation_id=key`; on `SAVE`, saves through `save_without_asking` with `idempotency_key=key`; on `ASK`, leaves the proposal pending. | sessions, ids, key, fact, plan, embedder, secret → `None` |
| `_observe` | The internal pipeline: guards, eligibility, keyword floor, Jev questions, extraction and write. | sessions, observer inputs → `None` |
| `run_memory_observer` | Public background boundary; calls `_observe` inside one `try` and logs any escaped exception. | sessions, observer inputs → `None` |

## `services/memory_save.py`

> `apps/api/app/services/memory_save.py`

Purpose (module docstring): the model and the worker only ever propose; this
module is the one place that decides whether an `auto` proposal may be committed
without a question, so the memory-propose tool and the observer apply the same
checks.

### Constants

| Constant | Value |
|---|---|
| `MEMORY_OFF_NOTE` | "Memory is turned off, so nothing was saved. Tell the user memory is off; do not claim it was saved." |
| `AUTO_SAVED_NOTE` | "Saved. Tell the user in one short sentence what you remembered; the app shows an undo. Do not ask a question and do not offer to save it again." |
| `ALREADY_SAVED_NOTE` | "That is already saved. Tell the user it is already saved; do not propose it again." |
| `AUTO_SAVE_FAILED_NOTE` | "The save could not be confirmed. Tell the user you could not confirm it was saved; do not claim it was saved and do not ask them to confirm." |

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `latin_only` | True only when the text has at least one letter and every letter has a Unicode name starting with `LATIN`. The keyword safety net only knows English, so another script is never judged safe by it. | text → `bool` |
| `save_without_asking` | `save_without_asking(db, embedder, proposed, *, owner_id, conversation_id, secret, idempotency_key=None) -> dict`; the full gate described in the walkthrough. It returns the original proposal when doubtful, `{"status": "rejected", "error": "MEMORY_OFF" \| "MEMORY_SAVE_FAILED" \| "MEMORY_ALREADY_SAVED", "message": …}` on a terminal outcome, or `{"status": "saved", "change_id": …, "message": AUTO_SAVED_NOTE}`. | db, embedder, proposal, ids, secret, optional key → `dict` |

## Idempotency and budgets

The per-turn key is `memobs:<turn_id>`, truncated to 100 characters by
`observer_key`. It is reused in three places so a retried background task cannot
write twice: as the Jev `request_id` in `ask`, as the proposal
`confirmation_id` passed to `memory_propose_tool` (which becomes
`memory_write_requests.request_key`), and as the `idempotency_key` passed to
`save_without_asking` and then `auto_commit_memory` (which becomes
`context_operations.idempotency_key`). `_already_observed` checks both the
journal and the proposal row before doing any work, so a repeat of the same turn
writes no second memory and no second journal entry; the journal key is
`memobs:<turn_id>` rather than the usual `memauto:<confirmation_id>`.

The path is budgeted as one Jev request and one `memory_producer` unit per
observed turn. The Jev request is reserved by `JevUiClient._request` against
`jev_daily_requests` (2,000 by default) and is not spent when the turn is
ineligible or hits the keyword floor. The `memory_producer` unit is reserved
against `memory_producer_daily_units` (1,000 by default) immediately before the
DeepSeek extraction, so a `SKIP` before extraction spends no unit. The flag is
`MEMORY_OBSERVER_ENABLED` (`config.memory_observer_enabled`), default `false`;
it is independent of `TEMPORARY_MEMORY_PRODUCER_ENABLED` and of the memory mode,
and the observer still requires an effective mode of `auto`.

## Failure behaviour

- `run_memory_observer` is the only public boundary and catches every
  `Exception`; it logs one warning with `conversation_id`, `turn_id` and
  `owner_id`, so a background failure never reaches `finalize` or the reply.
- Ineligibility, a blank secret, a missing Jev client, a keyword-floor hit, an
  already-observed turn, a non-`auto` mode, a blank DeepSeek key, a malformed
  Jev body, a malformed extraction, an empty fact and a `SKIP` plan are all
  silent no-ops.
- A Jev exception logs `memory observer skipped: JEV_FAILURE` and writes
  nothing; a malformed body becomes no answers and is otherwise silent. A budget
  refusal logs `memory observer skipped: BUDGET` and writes nothing. Provider
  timeout, `httpx.HTTPError` and JSON decode failure in `fetch_observer_fact`
  all become `None` and write nothing.
- `save_without_asking` returns a proposal instead of raising when a policy,
  script, long-number, conflict or hidden-fact check is doubtful. A save error
  (`MemoryCaptureError`, `ValueError`, `HTTPException`) rolls back and returns
  `MEMORY_SAVE_FAILED`; a concurrent winner returns `MEMORY_ALREADY_SAVED`. Once
  a write is attempted, the observer never falls back to a question or to a
  claim that the fact was saved.
- The `ASK` branch deliberately keeps one pending `memory_write_requests` row.
  A retraction (`answers.negated`), a low-confidence answer (`< 0.85`), a
  `health`/`finance`/`third_party` tier or a non-Latin fact therefore reaches
  the browser card instead of being saved silently.

Tests: `tests/test_memory_observer_route.py` (flag off, `auto` save with a
journal entry, credential/long-number and `ask`/`off` mode guards, a turn that
already used a memory tool, Jev `None`/malformed/timeout, keyword floor, ASK
keeping a pending proposal, non-Latin fact, the same turn twice, deleted
conversation, escaped failure) and the `ask` cases in
`tests/test_jev_ui_commands.py`.
