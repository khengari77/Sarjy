# Worker routes (`/internal/…`)

The internal API is the contract between the voice worker
([`services/voice-agent/`](../../../../services/voice-agent/)) and the API. It
carries everything a turn needs that must outlive one process: the frozen
context snapshot, the command lookup, tool results, budget reservations, memory
consent and the durable reply. It is also where most of the per-turn database
statements are spent, so each route is written for a fixed statement budget and
is pinned by a test.

Source: [`apps/api/app/routes/worker.py`](../../../../apps/api/app/routes/worker.py),
registered by `register_worker_routes`. Wordle's internal tools are generated in
[`apps/api/app/routes/wordle_tools.py`](../../../../apps/api/app/routes/wordle_tools.py)
but share the auth/claim helpers here; they are described in
[`wordle-actions-system-routes.md`](wordle-actions-system-routes.md).

## Where it sits

These routes are on the critical path of a voice call: `turn_start` is the first
blocking API call of a user turn, `finalized_command` runs on the reply path
before generation, the tool routes run while the model is streaming, and
`finalize` makes the reply durable before the worker reports completion.
`/internal/*` is **outside** the `/v1/` middleware gates (see
[`README.md`](README.md)), so every handler checks `x-agent-secret` itself.

```mermaid
sequenceDiagram
    autonumber
    participant W as voice worker
    participant A as API (this module)
    participant DB as database
    participant P as provider

    Note over W,A: call start (warm, bootstrap, intro)
    W->>A: POST /internal/agent/warm
    A->>DB: SELECT 1 on 3 sessions
    A-->>W: {ok: true}
    W->>A: POST /internal/agent/bootstrap
    A->>DB: UPDATE voice_sessions SET status=active, pipeline.bootstrapped
    A->>DB: SELECT user_settings
    A-->>W: pipeline, instructions, expires_at, intro

    Note over W,A: one user turn
    W->>A: POST /internal/agent/turn/start
    A->>DB: locked conversation+turn+settings+session read
    A->>DB: one UNION ALL context read
    A->>DB: INSERT turns (+ memory proposal write when armed)
    A-->>W: turn_id, frozen snapshot, memory_proposal
    W->>A: POST /internal/agent/command
    A->>DB: one joined session+turn+conversation read
    A->>DB: effect writes only when the utterance is a command
    A-->>W: command or null, memory_op or null
    W->>A: POST /internal/agent/tool/... (weather or memory or wordle)
    A->>DB: claim tool_calls (committed before the effect)
    A->>P: external provider call (weather only)
    A->>DB: complete or fail the claim
    A-->>W: tool result or {"error": code}
    W->>A: POST /internal/agent/turn/finalize
    A->>DB: shared conversation lock, INSERT assistant turn
    A-->>W: assistant turn id
    W->>A: POST /internal/agent/turn/metrics
    A->>DB: INSERT turn_metrics (insert-ignore on turn_id)
    A-->>W: {recorded: bool}
```

## Auth and shared helpers

`_require_agent_secret` compares `x-agent-secret` with `config.agent_service_secret`
using `secret_matches` (constant-time) and raises 401 `WORKER_AUTH_REQUIRED`.
The budget route calls it inline instead of through the guard.

`_session_guard(config)` returns the `worker_session` closure used as the guard
for most routes. It checks the secret, loads `VoiceSession` by `x-session-id`,
requires `room_name == x-room-name`, and applies `_session_is_active`. The
allowed window comes from `_session_window`: statuses
`starting|active` with `expires_at > now`, or with `allow_ended=True` also
`ended` while `expires_at > now - 60s`. `_session_is_active` combines the window
with `call_is_live` from the pure policy
([`apps/api/app/domain/sessions.py`](../../../../apps/api/app/domain/sessions.py)).
Failure is 403 `SESSION_NOT_ACTIVE`.

`_live_conversation` loads the conversation and raises 404 when it is missing or
tombstoned. With `share=True` it takes a shared row lock
(`with_for_update(read=True)`) held to the end of the request; only `finalize`
uses that, because it is the only route that commits the request session after
the check. The docstring records that `memory/confirm`, `memory/auto` and
`memory-propose` commit early and write through separate sessions, so they only
get the check and a delete racing them can leave a row holding the fact text —
an accepted erasure gap tracked in the source comment.

Fast-path reads. Three hot routes do not call the guard first. `turn_start` via
`_turn_start_context`, `finalized_command` and `agent_weather` issue one joined
read that reproduces the guard's acceptance conditions in SQL; if anything fails
they fall back to `_session_guard` plus the individual reads so the 401/403/404
codes cannot drift. `_turn_start_context` uses
`_locked_turn_context_for_session`, which joins `VoiceSession`,
`Conversation`, the existing `Turn`, `UserSetting`, the owner's `UsageWindow` and today's DeepSeek
ledger row, and locks only the conversation; `_locked_turn_context` is the fallback version without the
session join.

## Request and response models

| Model | Fields | Used by |
|---|---|---|
| `BudgetReservation` | `provider` (`openai`/`deepgram_tts`/`deepseek`), `characters` 0–500 | reserve |
| `AgentInput` | `request_id` 1–100, `text` 1–12000, `wordle_open` bool or null | turn/start |
| `AgentOutput` | `turn_id`, `text` ≤20000, `status` `completed`/`interrupted`/`failed` | finalize |
| `TurnMetricsInput` | `turn_id` ≤36, `stt_ms`, `eot_ms`, `llm_ttft_ms`, `tts_ttfb_ms`, `ttfa_ms`, `stages` | metrics |
| `TurnStageMetrics` | ~35 named `StrictInt` stages (0–120000 ms; cache/byte fields have their own caps), `extra="forbid"` | metrics |
| `CommandInput` | `turn_id` 1–100 | command |
| `CommandResponse` | `command: CommandResult|null`, `memory_op: {choice, probability}|null` | command |
| `CommandPeekResponse` | `memory_op: {choice, probability}|null`, `answer: {choice, probability}|null` | command/peek |
| `WeatherInput` | `turn_id`, `request_id`, `city` 1–120, `country` ≤120 | weather |
| `MemoryToolBase` | `turn_id`, `request_id`, both 1–100 | memory tools |
| `MemoryProposeInput` | base + `fact` 1–1000, `background_save` (default `false`) | memory-propose |
| `MemoryQueryInput` | base + `query` 1–500 | memory-recall |
| `MemoryForgetInput` | base + `topic` ≤500, `scope` `topic`/`this_chat`/`everything`, legacy `query` ≤500 | memory-forget |
| `MemoryConfirm` | `token` 1–20000, `decision` `save`/`discard`/`replace` | memory/confirm |
| `MemoryAuto` | `token` 1–20000 | memory/auto |
| `MemorySave` | `token` 1–20000 | memory/save |
| `MemoryOpAnswer` | `choice`, `probability` | nested in command response |

Booleans are rejected for metric fields because `StrictInt` is used; any extra
field is a 422 because both metric models set `extra="forbid"`.

## Budget

### `POST /internal/development/reserve` — `development_reservation`

Prepay units for the provider that is about to be called. Auth is a direct
`x-agent-secret` comparison that raises a bare 401 (no `detail.code`, unlike the
other worker routes). `deepseek` always answers
`{"provider":"deepseek","enabled":false,"reserved_units":0,"remaining_units":null,"unit":"micro_usd"}`
without a write: the model's daily budget counts real spend when a turn's usage arrives
(`_record_turn_metrics`) and is checked at turn start (`_refuse_if_spent`), so a reservation here would
count the same call twice. A worker that still sends one keeps working.

Otherwise `services.budget.reserve` runs `reserve_in_transaction` (atomic
insert-or-increment on `development_budgets` for `(day, provider)` with a limit
check) and commits. Deepgram TTS passes
`limit=deepgram_daily_characters` and spends characters; OpenAI uses the
defaults. Response:
`{"day","provider","reserved_units","remaining_units","unit"}`. At the limit the
service raises `ValueError` → 429 `{"detail":{"code": "DAILY_BUDGET_EXHAUSTED"}}`.

- Tables: `development_budgets`.
- Idempotency: **none, on purpose** — every call spends units.
- Critical path: warm. The worker reserves the LLM before generating and TTS
  characters before text reaches the provider.
- Registered by `_register_budget_routes`.

## Warm-up

### `POST /internal/agent/warm` — `warm`

No session, turn or budget reservation. `_register_warm_route` defines a
`probe` helper that opens a session from the factory and runs `SELECT 1`; the
handler runs the request session's `SELECT 1` and two extra probes concurrently
with `asyncio.gather` so the next turn and the Jev reservation session are
already warm. If `app.state.ui_classifier` exposes `warm`, it is queued as a
`BackgroundTasks` task through `_warm_jev`, which swallows exceptions and logs at
debug level.

Response `{"ok": true}`; failure inside the Jev warm-up never changes it.
Idempotent and safe to repeat; the worker rate-limits itself to roughly once per
20 s. Tables: none. Critical path: warm (fire-and-forget while speech starts).

## Bootstrap and greeting

### `POST /internal/agent/bootstrap` — `bootstrap`

Guard without ended grace. Copies the stored pipeline, adds
`"bootstrapped": true`, then a conditional `UPDATE voice_sessions` sets
`status="active"` and the new pipeline only while the row is still
`starting|active` and unexpired. A zero rowcount is 403 `SESSION_NOT_ACTIVE`.

It then normalises the pipeline, reads `user_settings`, and computes the
introduction with `intro_for` unless the pipeline says `intro_delivery == "browser"`
(then the browser plays it and the response carries `intro: null`). Response
`{"pipeline","instructions","expires_at","intro"}` where `intro` is
`{"kind":"full"|"short","text":…}` or null.

- Tables: `voice_sessions` (write), `user_settings` (read).
- Idempotency: rewriting the same values and re-returning the same body; nothing
  is consumed, so a retry after a dropped response is safe.
- Critical path: warm (call start; runs concurrently with the LiveKit connect).
- Registered by `_register_session_routes`.

### `POST /internal/agent/intro-played` — `intro_played`

Guard without ended grace, then `mark_intro_seen(db, voice.owner_id)` and
`{"ok": true}`. It does not verify that the intro was full or worker-delivered;
the worker only calls it after a full greeting plays through.
`mark_intro_seen` inserts the `user_settings` row with an insert-ignore and then
sets `intro_seen_at` only while it is null, so a duplicate is harmless.

- Tables: `user_settings`. Critical path: warm. Same registration function.

## Turn start (hot)

### `POST /internal/agent/turn/start` — `turn_start`

`_turn_start_context` checks the secret, then tries
`_locked_turn_context_for_session`, which requires a matching live session and a
non-deleted conversation and locks the conversation row. When the session is not
live it falls back to the guard and `_locked_turn_context`, which keeps the
403/404 codes.

If a turn with the same `(conversation_id, request_id)` already exists, the
handler returns `_replayed_turn_response`: the first `turn_id`, the stored
`snapshot` unchanged and `_replayed_proposal`. `_replayed_proposal` reads the
lookup key from the snapshot and asks `memory_write_requests` (via
`load_proposal`) for the authoritative state; a scrubbed, saved, discarded or
in-flight proposal comes back with `token: null` so a replay can never mint or
reuse a writable confirmation.

Main path, in order:

1. `_start_early_classification` starts Jev on the transcript in
   `app.state.classification_store` unless `wordle_open` is true.
2. Build the user `Turn` (`role="user"`, `status="completed"`).
3. `_context_instructions` computes the effective memory mode (forced `off` in
   Wordle mode), calls `_memory_proposal`, drops a credential proposal before it
   is recorded, and in `auto` mode drops any proposal, so no spoken question is
   armed (act → show → undo). With `PERSONA_ENABLED` the pipeline instructions
   carry Sarjy's character, and when the observer is also ready (its flag and
   Jev, `observer_ready`) an `auto` chat outside Wordle gets
   `persona.automatic_memory_rule` appended, so a fact mentioned in passing is
   answered in one call and left to the observer. It then appends
   `PENDING_MEMORY_INSTRUCTION` (only in `ask` mode) or
   `SENSITIVE_MEMORY_INSTRUCTION`. When the rule was sent it also returns
   `True`, and the snapshot records `automatic_memory_rule: true`.
   The snapshot also records `wordle_open`, which the memory observer reads. `strict_capture`
   is on when a model classifier exists.
4. `read_context_inputs(..., combined_read=True)` reads history, memory
   candidates, retractions, tool results, exclusions and the weather evidence.
5. `_compile_turn_context` wraps `compile_turn_context` and maps
   `CONTEXT_BUDGET_EXCEEDED` to 413.
6. The snapshot is `compiled.to_snapshot()` plus `weather_policy` (frozen so the
   later weather call authorises against this revision) plus the proposal lookup
   key only.
7. `_model_request_memories` loads the `Memory` rows behind the included ids:
   rows the candidate read already loaded, plus a follow-up query for any
   included memory it did not supply.
8. `record_proposal` writes an armed proposal (if any); `validate_assembly`
   checks manifest and snapshot agree.
9. Insert the turn and commit. An `IntegrityError` means a concurrent retry won:
   roll back, re-read the winner by `(conversation_id, request_id)` and return its
   replay.

Response `{"turn_id","context","memory_proposal"}`.

- Statements: 3 for a plain text (joined lock read, combined context read, turn
  insert), pinned by `tests/test_turn_start_statements.py`; an armed proposal
  adds the `memory_write_requests` statement, and `_model_request_memories` can
  add one more when the candidate read did not supply every included row.
- Tables: `conversations`, `turns`, `user_settings`, `voice_sessions`,
  `memories` (read), `context_exclusions`, `tool_calls`, `memory_write_requests`.
- Idempotency: unique `(conversation_id, request_id)` on `turns`; replay returns
  the first snapshot (so a retry keeps the first attempt's Wordle popup state).
- Critical path: **HOT** — the first blocking API call of a turn.
- Registered by `_register_turn_routes`.

### Daily spend refusal at turn start

After `_refuse_if_used_up`, `turn_start` calls `_refuse_if_spent` with today's `deepseek` row of
`development_budgets` (`reserved_units`, or null when nothing was spent yet). The row comes from the same
locked statement (`_todays_deepseek_row`: one more outer join on `(day, provider)`, read and never locked),
so the check costs no statement. With `deepseek_budget_enabled` on and the day's spend at or above
`deepseek_daily_micro_usd` it raises 429 `{"detail": {"code": "DAILY_BUDGET_EXHAUSTED"}}`. A replay is
never refused, and a turn already started is never cut off, so the day can end above the cap by the turns
that were running. `GLOBAL_LIMITS_ENABLED` does not affect this check.

### Usage refusal at turn start

After the replay check and before step 1, `turn_start` calls `_refuse_if_used_up` with
the owner's `UsageWindow` row, so a replay is never refused. The row comes from the locked
turn-start statement (one more outer join on the owner; only the conversation is locked), so the
check costs no statement. It calls `services/usage.refusal` and raises 429 with detail
`{"code": "USAGE_LIMIT_REACHED", "resets_at", "resets_in_seconds"}` when the owner's
window is used up. With `USAGE_LIMIT_ENABLED=false` the row is ignored and nothing is refused.

## Command (hot)

### `POST /internal/agent/command` — `finalized_command`

One joined read of `VoiceSession`, the selected `Turn` columns (`id`, `role`,
`conversation_id`, `request_id`, `text`, `json_extract` of
`snapshot.revision` and `snapshot.model_request.settings_revision`) and
`Conversation`. It is accepted only if the session is live, the turn is
`role="user"`, the conversation is not deleted and the secret matches;
otherwise it falls back to the guard, `db.get(Turn)` and `_live_conversation`,
which preserves 401/403/404. An assistant turn id is a 404.

`expected_revision` falls back to `conversation.revision` and
`settings_revision` to `user_settings.revision` or 0 when the snapshot lacks
them. The app's Jev classifier is wrapped in `StoredClassifier` (waits for the
early classification started by turn/start) and then in `_RecordingClassifier`,
which records the single classification result and exposes
`memory_op()` as `{"choice","probability"}`.

`handle_finalized_utterance` is called with
`request_id=command_request_id(turn_id)` (`"command:" + sha256(turn_id)[:32]`),
the frozen revisions, and `app.state.action_handlers`. The response is
`{"command": CommandResult|null, "memory_op": …|null}`; `memory_op` is only
returned when `command` is null, so the worker can force a memory tool from the
same Jev answer.

- Statements: 2 with nothing pending, pinned by
  `tests/test_command_statements.py`; a command adds the writes of its
  subordinate service. No UPDATE happens when no proposal is pending.
- Tables: depends on the utterance — `user_settings`, `setting_revisions`,
  `setting_write_requests`, `session_gate` for settings; `conversations` for
  memory mode; `context_operations`, `context_exclusions`, `context_revisions`
  for exclusions/restore; `memory_capture_decisions`, `memories`,
  `memory_write_requests` for memory decisions. Navigation/theme/unsupported
  write nothing.
- Idempotency: the request id is derived from the turn, and the subordinate
  dispatchers own durable keys and replay committed outcomes.
- Critical path: **HOT** — after turn/start, before generation; skipped for a
  turn the worker answers locally with a Wordle line.
- Registered by `_register_command_routes`.

## Tools

### `POST /internal/agent/tool/weather` — `agent_weather`

The fast path is one joined `VoiceSession` + `Turn` read; on any failure it
falls back to the guard plus `db.get(Turn)` (404 on mismatch), then
`_live_conversation` (404 when tombstoned).

Policy comes from the frozen `turn.snapshot.weather_policy` through
`decide_weather_request`: the city the model chose (with its country) is
allowed — a city named earlier, one Sarjy offered and the user accepted with
"Yes.", or a misheard name the model corrected. The privacy guard stays: a city
that belongs only to an excluded or hidden memory is refused
(`LOCATION_EXCLUDED`) unless the user names it in the current turn; a city in
both included and excluded sets is allowed. A blank city is refused
(`CITY_REQUIRED`). A snapshot without `weather_policy` cannot say what was
excluded, so only a city named in the turn is allowed there
(`LOCATION_CONTEXT_REQUIRED`).

Every call first claims through `claim_tool_operation`, which inserts/reads
`tool_calls` with `operation_key=request_id`, `name="get_current_weather"` and
an arguments fingerprint `{city, country}`. `_claim_replay` maps the claim:
completed → stored result; pending → 409 `TOOL_OPERATION_IN_PROGRESS`; failed →
the stored body; unknown → 503 `TOOL_OPERATION_UNKNOWN`. A claim error keeps its
own status/code (`TOOL_OPERATION_CONFLICT` on a changed fingerprint,
`TOOL_OPERATION_UNAVAILABLE`).

A refusal is then recorded with `fail_tool_operation` (state `failed`, the
refusal code as `error_code`) and returns **200** `weather_error_body(code)`,
`{"error": code, "message": …}`; it never reaches the provider, and a replay of
the same call returns the same refusal. An allowed claim is **committed before**
the network call.

Fresh call: `get_current_weather`; a `WeatherError` becomes
`weather_error_body(code, exc.places)` and is classified with `terminal_state`
— unknown becomes `unknown_tool_operation` and that 200 body on this first call
(a replay of that state is a 503), terminal becomes `fail_tool_operation` with
the body stored for replay. The `message` tells the model what to do next (ask
for the city, ask which country, say the weather service did not answer); an
`AMBIGUOUS_LOCATION` message lists the matching places. Any other exception is recorded as unknown and
returned as 503 `TOOL_DELIVERY_UNKNOWN`. A completion conflict also leaves the
operation unknown and returns 503.

- Guard statements: one joined read, pinned by
  `tests/test_weather_route_statements.py`.
- Tables: `voice_sessions`, `turns`, `conversations`, `tool_calls`.
- Critical path: **HOT** while a tool-using reply is generated.
- Registered by `_register_tool_routes`.

### Memory tools — `agent_memory_propose`, `agent_memory_forget`, `agent_memory_recall`

All three call `_run_memory_tool`, which reads the session, its live
conversation and the turn in one joined statement (`_tool_turn`; the weather
route uses it too). Anything unusual (wrong secret, inactive session, deleted
conversation, a turn of another conversation) falls back to the guard (no ended
grace), the live-conversation check and the turn read in that order, so the
401/403/404 answers are unchanged. The turn must have `role="user"` (404). It then claims `tool_calls` with the
route's `name` and arguments, replays through `_claim_replay`, commits the
claim, and runs the effect inside `_finish_tool_operation`. That helper runs the
effect exactly once after the durable claim: a `MemoryCaptureError` is rolled
back, recorded as a failed tool and returned as **200** `{"error": code}`; any
other exception is recorded as unknown and raised as 503
`TOOL_DELIVERY_UNKNOWN`; a completion conflict also becomes 503 unknown. The
committed claim means a later retry of a failed effect still reports the failure
rather than claiming success.

- `agent_memory_propose` (`MemoryProposeInput`, name `memory_propose`,
  arguments `{fact}`). The effect re-reads the effective mode; `off` returns
  `{"status":"rejected","error":"MEMORY_OFF","message":…}`; a credential returns
  `MEMORY_SENSITIVE` without recording the text; otherwise `memory_propose_tool`
  returns `{"status":"proposed","proposal":{token,text,explicit,negated,confirmation_id,confirmation_revision,question},"message"}`
  or a rejection (`MEMORY_FACT_NOT_REMEMBERABLE`, `MEMORY_ALREADY_SAVED`). In
  `auto` mode a proposed result goes through `_save_without_asking` (below).
  With `background_save: true` it goes through `_clear_for_background_save`
  instead: the same checks (`auto_save_blocked`, reusing the mode this request
  already read; `memory/save` reads it again before writing) run now and a fact that needs
  consent still comes back `proposed`; when they all pass the answer is
  `{"status":"saving","token","spoken","message"}` with nothing written yet, and
  the worker finishes it through `memory/save`. The arguments recorded in
  `tool_calls` stay `{fact}`.
- `agent_memory_forget` (`MemoryForgetInput`, name `memory_forget`, arguments
  `{topic, scope}`). The legacy `query` field fills `topic` and forces scope
  `topic` only when `topic` is empty; when both are sent, the explicit `topic`
  and `scope` win. `memory_forget_tool` refuses `everything`
  (`MEMORY_GLOBAL_RETRACTION_UNAVAILABLE`), previews `this_chat` or `topic`, and
  arms a pending hide in `context_operations` rather than hiding.
- `agent_memory_recall` (`MemoryQueryInput`, name `memory_recall`, arguments
  `{query}`). `memory_recall_tool` does an uncapped lexical search, or lists the
  newest visible memories when the query names nothing, and returns snippets
  within a character budget
  (`{"status":"ok","memories":[{"content"}],"total","truncated","message"}`).
  Read-only apart from the claim.
- Tables: `tool_calls` plus `memories`, `memory_terms`, `context_exclusions`,
  `memory_write_requests`, `context_operations`, `memory_capture_decisions`
  depending on the effect.
- Critical path: **HOT** on tool-using turns.
- Registered by `_register_memory_tool_routes`.

`_memory_secret` (called with the settings) is the signing secret shared by `_memory_proposal`,
the confirm route and the memory tools: it is `context_proposal_secret` when set
and `agent_service_secret` otherwise, so the token minted at turn/start can be
verified by the decision routes.

`_save_without_asking` is the reply flow's thin adapter around
`save_without_asking` in `services/memory_save.py`, the auto-mode decision shared
with the background observer. It saves only when `plan_for_proposal("auto", …)`
is `SAVE`, the text is `latin_only` (the English keyword safety net cannot judge
other scripts), it has no long number, it does not conflict with a saved fact,
the owner has not hidden the same fact, and the mode re-read just before the
write is still `auto`. Any doubt returns the original proposal. Once a save is
attempted, failure returns
`{"status":"rejected","error":"MEMORY_SAVE_FAILED"}` and a concurrent winner
returns `MEMORY_ALREADY_SAVED`; neither falls back to asking or to claiming
success. See [../memory/observer.md](../memory/observer.md) for the shared gate.

## Memory decisions

### `POST /internal/agent/memory/confirm` — `confirm_memory_route`

Guard with ended grace (a spoken "yes" can arrive just after the call ends).
Live conversation check. For a non-discard decision it re-reads the effective
memory mode (409 `MEMORY_OFF` when the user turned memory off after the proposal
was armed) and `_refuse_unsaveable` re-runs the pure policy on the signed
proposal, refusing a credential with 409 `MEMORY_SENSITIVE` even after a spoken
yes. `confirm_memory` then applies the proposal revision.

Response is the service dict, typically
`{"status":"saved"|"already_saved"|"corrected"|"discarded","memory": …|null}`
with optional `idempotent`, `promoted`, `previous_content`, `previous_subject`.
Idempotency lives in `memory_write_requests` plus
`memory_capture_decisions(confirmation_id, revision)`: a replay returns the
recorded response with `idempotent=true`, and a different decision after
resolution is 409 `MEMORY_PROPOSAL_RESOLVED`. `MemoryCaptureError` keeps its
status/code; a `ValueError` becomes 429 for `DAILY_BUDGET_EXHAUSTED` and 422
otherwise.

- Tables: `voice_sessions`, `conversations`, `memories`,
  `memory_write_requests`, `memory_capture_decisions`, and the auto journal in
  `context_operations` for replacements.
- Critical path: warm (only turns with a spoken confirmation).
- Registered by `_register_memory_routes`.

### `POST /internal/agent/memory/auto` — `auto_memory_route`

Guard with ended grace, live conversation, mode `off` → 409 `MEMORY_OFF`, then
`auto_commit_memory`, which re-checks the pure policy and refuses anything that
needs consent with 409 `MEMORY_NEEDS_CONSENT`. Response
`{"status":"saved","change":{…}}` or `{"status":…,"change":null}`; the journal
key `memauto:<confirmation_id>` makes a replay return the same change.

- Tables: `memories`, `memory_capture_decisions`, `memory_write_requests`,
  `context_operations`.
- Registered by `_register_auto_memory_route`.
- **Caller note:** no production caller exists in this repository outside tests
  and the generated contracts; the route is a complete API contract for an
  external worker. Whether a deployed worker calls it is unverified here.

### `POST /internal/agent/memory/save` — `background_save_route`

The second half of an automatic save the propose tool answered `saving` for
(`background_save: true`, Automatic mode, every check passed). Guard with ended
grace and live conversation, then `finish_background_save`
(`services/memory_save.py`):

1. A commit already journalled under `memauto:<confirmation_id>` returns the same
   change (`committed_change`), so a retry never re-runs checks the first commit
   changed the answer to.
2. `auto_save_blocked` runs the propose tool's checks again (policy, script, long
   number, hidden fact, memory mode), because they may have changed since the
   tool answered. Since 2 Dec, a conflict with a saved fact is no longer a reason
   to ask: `auto_commit_memory` replaces it, and the change says "Updated" with Undo. A fact that now needs consent returns
   `{"status":"rejected","error":"MEMORY_NEEDS_CONSENT"}` and is not saved; memory
   off returns `MEMORY_OFF`.
3. `commit_auto_save` writes through `auto_commit_memory` exactly as the
   synchronous path does: `{"status":"saved","change":{…}}`, or
   `MEMORY_ALREADY_SAVED` / `MEMORY_SAVE_FAILED`.

An invalid or foreign token is the `MemoryCaptureError` status (4xx).

- Tables: as `memory/auto`.
- Critical path: none. The worker calls it after the reply (#264).
- Registered by `_register_background_save_route`.

### `POST /internal/agent/command/peek` — `peek_command`

Read-only. The same joined session, conversation and turn read as the tool routes (`_tool_turn`), then the
classification `turn/start` already started for this turn (`classification_store.take`, the same key `/command`
uses). It waits at most `PEEK_WAIT_SECONDS` (2 s, shielded, so the task `/command` will reuse is never cancelled)
and answers `{"memory_op": {"choice", "probability"} | null}`. It applies nothing and starts no classification:
`/internal/agent/command` stays the one place a command is applied and the authority on `memory_op`. The worker
uses the answer only to start a held forced model call early (`EARLY_MEMORY_TOOL`). `answer` is Jev's yes / no /
other from the same classification, `null` when Jev also heard a specific request (`answered_family`); the worker
reads it for its own memory question when the exact consent words miss (`_jev_memory_answer`).

- Tables: read only (`voice_sessions`, `conversations`, `turns`).
- Registered by `_register_command_peek_route`.

## Finalize and metrics (hot)

### `POST /internal/agent/turn/finalize` — `finalize`

Guard with ended grace, then `_live_conversation(..., share=True)` so the shared
conversation lock is held until this request commits — a delete either finished
first (404) or waits and erases this write. The user turn must exist in this
session's conversation (404 otherwise).

The assistant `request_id` is `"reply:" + turn_id`. If that turn already exists
the handler returns `{"id": existing.id}` without comparing text or status. A
new assistant `Turn` copies `included_record_ids` from the user snapshot into
`snapshot.derivation = {turn_id, record_ids}` and commits; an `IntegrityError`
rolls back, re-reads the winner and returns its id.

After the commit (the reply is already durable) background tasks are queued:
`generate_conversation_title` (conditional write to `conversations.title`, may
reserve LLM budget), `_schedule_temporary_memory_producer` when enabled and
eligible. The memory observer is not queued here: the worker calls
`POST /internal/agent/memory/observe` after a `completed` or `interrupted`
finalize (below), and the observer accepts `interrupted` only for a turn whose
snapshot carries `automatic_memory_rule`. The
producer helper skips anything that is not a completed conversational reply — it
requires `temporary_memory_producer_enabled`, `status == "completed"`, a user
turn that was not taken while Wordle was open (`turn_in_wordle`), and neither an
exact command nor an unsupported command — then queues
`run_temporary_memory_producer` with the DeepSeek key and budget limit.
`POST /internal/agent/memory/observe {turn_id}` (`_register_observe_route`,
input `MemoryObserveInput`) is called by the worker after a persisted
`completed` reply. It runs the voice-session guard with `allow_ended=True`,
loads the live conversation, and commits to release the request session. With
`memory_observer_enabled` off it answers `{"change": null}`. Otherwise it awaits
`run_memory_observer` with `app.state.ui_classifier`, the memory-producer budget
limit and `_memory_secret`, and answers `{"change": ...}`; the worker publishes a
non-null change as a `MemoryChange` command. All eligibility checks live in the
service; see [../memory/observer.md](../memory/observer.md).

- Tables: `voice_sessions`, `conversations`, `turns`; background
  `conversations`, `development_budgets` and temporary-memory rows.
- Idempotency: unique `(conversation_id, "reply:"+turn_id)`; a replay ignores
  differing text/status.
- Critical path: **HOT** (the reply is durable before this returns; called after
  playout).
- Registered by `_register_turn_routes`.

### `POST /internal/agent/turn/metrics` — `turn_metrics`

Guard with ended grace, then `_record_turn_metrics`: live conversation, the turn
must exist in this conversation and be `role="user"` (404 otherwise), and one
`turn_metrics` row is inserted with
`usage=_metrics_usage(body)` using `insert_ignore` on `turn_id`. `_metrics_usage`
stores `{"stages": ...}` plus `"calls"` when the body has `usage_calls` (a list of up to 16
`ModelUsage` items, each `prompt`, `completion` and optional `cached` as strict ints from 0 to 1 000 000;
`cached` is the part of `prompt` the provider served from its cache, 0 when unreported).
When the row was inserted and `deepseek_budget_enabled` is on, the handler adds
`deepseek_cost_micro_usd(usage_calls)` to today's `deepseek` ledger row with `services/budget.record_spend`
in the same transaction; this is the only place the model's daily spend is counted.
When the row was inserted and `USAGE_LIMIT_ENABLED` is on, the handler charges
`sarjy_tokens(usage_calls)` to the owner's window with `services/usage.charge` in the
same transaction. A replayed upload inserts nothing and charges nothing. Response `{"recorded": bool}` —
`recorded` is false for a duplicate. Metrics are best-effort: the worker treats a
failure as a log line and never blocks speech, and the route runs after finalize.

- Tables: `turns` (read), `turn_metrics` (write), `usage_windows` (write when enabled).
- Idempotency: unique `turn_metrics.turn_id`.
- Critical path: warm (after finalize).
- Registered by `_register_turn_routes`.

## Gotchas

- **Liveness is checked in SQL and in Python.** The fast joins imitate the guard
  exactly and fall back rather than inventing new codes; tests assert every
  rejection for command, weather and turn/start.
- **The guard trusts the session row** for the conversation link and does not
  re-check ownership of `VoiceSession.conversation_id`; ownership checks happen
  where a conversation is written (`_live_conversation` visibility) and in
  `voice_sessions.owner_id` for bootstrap/intro.
- **Replay must not recompile.** turn/start returns the frozen snapshot
  untouched, including the Wordle rules and the armed proposal state of the
  first attempt.
- **Memory off beats an armed proposal**: confirm and auto re-read the effective
  mode; turn/start forces `off` for Wordle turns.
- **Finalize takes the shared lock; memory confirm/auto do not** (accepted
  erasure gap documented on `_live_conversation`).
- **Two different ended-grace rules**: `bootstrap` and `intro_played` use the
  plain guard (no grace); finalize, metrics, confirm and auto accept `ended` for
  60 seconds. `failed` is never accepted.
- **A failed tool is a terminal result**, not a retryable one: the claim is
  committed before the effect, so a retry replays the failure.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_worker_routes` | composition point | app + config/db/session factory/embedder/catalog → registers every internal route, passes the guard and Wordle source |
| `_require_agent_secret` | constant-time secret check | request, config → None or 401 `WORKER_AUTH_REQUIRED` |
| `_session_window` | allowed statuses + expiry cutoff | `allow_ended` → `(statuses, cutoff_iso)` |
| `_session_is_active` | session liveness predicate | voice, room name, `allow_ended` → bool |
| `_session_guard` | route guard factory | config → `worker_session(request, db, allow_ended=False)` |
| `_live_conversation` | conversation visibility (and optional delete lock) | db, id, `share` → conversation or 404 |
| `_locked_turn_context` | fallback locked read | db, conversation id, request id → `(conversation, turn|null, setting|null, usage window|null, day's DeepSeek spend|null)` |
| `_locked_turn_context_for_session` | hot locked read | db, session id, request id, room name → the five rows plus the day's DeepSeek spend (both last, may be null) or None |
| `_todays_deepseek_row` | join condition for today's DeepSeek ledger row | → SQL condition on `(day, provider)` |
| `_turn_start_context` | hot-path context resolver | db, request, request id, guard, config → conversation, turn, setting, session, usage window, spend |
| `_memory_secret` | signing secret selector | config → `context_proposal_secret` or `agent_service_secret` |
| `_memory_proposal` | propose a fact from a turn | config, owner/chat/turn ids, text, `strict` → proposal dict or None |
| `_context_instructions` | prompt additions + proposal | config, pipeline, owner/chat/turn, mode, wordle flag, `observer_ready` → `(instructions, proposal|null, left_to_observer)` |
| `_replayed_proposal` | authoritative proposal on replay | db, owner, turn → proposal/state dict or None |
| `_replayed_turn_response` | replay body | db, owner, turn → `{turn_id, context, memory_proposal}` |
| `_refuse_unsaveable` | credential veto | token, config, owner/chat, mode → None or 409 `MEMORY_SENSITIVE` |
| `_start_early_classification` | early Jev kick-off | app, conversation id, body → None (side effect in the classification store) |
| `_record_turn_metrics` | metrics write, the day's real DeepSeek spend, and the usage charge | db, voice, body, config → `{recorded}` |
| `_metrics_usage` | metrics `usage` JSON | body → `{stages, calls?}` |
| `_refuse_if_used_up` | turn-start usage refusal | usage window row or None, config → None or 429 `USAGE_LIMIT_REACHED` |
| `_refuse_if_spent` | turn-start daily spend refusal | the day's spend or None, config → None or 429 `DAILY_BUDGET_EXHAUSTED` |
| `ModelUsage` | one model call's tokens | `prompt`, `completion`, optional `cached` (0..1 000 000) |
| `_compile_turn_context` | compiler adapter | revision, instructions, history, memories, tool results, current turn, exclusions, pipeline → compiled or 413 |
| `_model_request_memories` | memory rows for the frozen request | db, owner, chat, included ids, candidates → list of `Memory` |
| `_register_budget_routes` | reserve route | app, config, db → registers `development_reservation` |
| `_register_warm_route` | warm route | app, config, db, session factory → registers `warm` |
| `_warm_jev` | background Jev warm | awaitable → None (exceptions logged at debug) |
| `_register_session_routes` | bootstrap/intro | app, db, guard → registers `bootstrap`, `intro_played` |
| `_register_turn_routes` | turn routes | app, config, db, guard, session factory, embedder → registers `turn_start`, `finalize`, `turn_metrics` |
| `_register_command_routes` | command route | app, config, db, guard, catalog, approved ids, secret → registers `finalized_command` |
| `_register_tool_routes` | weather route | app, config, db, guard → registers `agent_weather` |
| `_register_memory_tool_routes` | memory tools | app, config, db, guard, embedder → registers the three tool handlers |
| `_register_memory_routes` | confirm route | app, config, db, guard, embedder → registers `confirm_memory_route` |
| `_register_auto_memory_route` | auto route | app, config, db, guard, embedder → registers `auto_memory_route` |
| `_schedule_temporary_memory_producer` | post-finalize producer | config, background, factory, voice, user turn, reply turn, body → None |
| `_register_observe_route` | observe route | app, config, db, guard, factory, embedder → registers `observe_memory_route` |
| `_claim_replay` | claim → response/error mapping | claim → result dict, 409 or 503 |
| `_finish_tool_operation` | terminal-state writer | db, operation key, effect → result dict, 200 error dict or 503 |
| `_run_memory_tool` | shared memory/Wordle tool body | guard, db, request, body, name, arguments, effect → result dict |
| `_save_without_asking` | reply-flow adapter to `save_without_asking` | db, config, embedder, proposal, owner/chat → saved/rejected/proposal dict |
| `_RecordingClassifier` | wraps Jev to capture `memory_op` | inner classifier → `classify`, `memory_op` |
| `_RecordingClassifier.classify` | one Jev call | request id, instruction → result |
| `_RecordingClassifier.memory_op` | expose the recorded answer | None → `{choice, probability}` or None |

## Tests

Hot-path statement and replay behaviour:
`tests/test_turn_start_statements.py`, `tests/test_command_statements.py`,
`tests/test_weather_route_statements.py`, `tests/test_worker_callbacks.py`,
`tests/test_worker_connections.py`, `tests/test_early_classification.py`,
`tests/test_worker_authoritative_context.py`,
`tests/test_worker_turn_metrics.py`, `tests/test_worker_usage.py`, `tests/test_worker_warm.py`,
`tests/test_worker_budget.py`.

Commands and tools: `tests/test_worker_commands.py`,
`tests/test_worker_command_followups.py`, `tests/test_tool_operation_routes.py`,
`tests/test_memory_tool_routes.py`, `tests/test_memory_forced_tool.py`,
`tests/test_weather_undo_acceptance.py`, `tests/test_wordle_tool_routes.py`.

Memory consent and background work: `tests/test_memory_proposal_api.py`,
`tests/test_memory_capture.py`, `tests/test_memory_auto.py`,
`tests/test_memory_producer.py`, `tests/test_conversation_titles.py`,
`tests/test_intro_greeting.py`, `tests/test_session_lifecycle.py`.
