# Routing and dispatch

This file covers three things that are easy to confuse. `services/actions.py` is the
live authorized dispatcher that owns every effect reached from a command. `services/jev.py`
and `domain/routing.py` are the older Jev intent/tier/complexity routing stack; only shared
primitives from them are used at runtime. `services/action_extraction.py` is an
LLM-based action extractor with no runtime caller.

## Where it sits

- `services/actions.py` is imported by `services/commands.py` (`dispatch_action`,
  `dispatch_setting`), `routes/actions.py` (`dispatch_action`, `dispatch_setting`,
  `settings_value`) and `routes/voice.py` (`clear_saved_voice`). It is on the
  `/command` request but makes no provider call.
- `services/jev.py` is imported at runtime only by `services/jev_ui.py`, which takes
  `JEV_ENDPOINT`, `JevCircuitBreaker` and `ReservationCallback`. `JevClient` is imported
  only by `tests/test_jev_routing.py` and `scripts/day2_routing_benchmark.py`.
- `domain/routing.py` is live for `JEV_MODEL` and `ReservationRequest`, imported by
  `domain/ui_routing.py`, `services/jev_ui.py`, `domain/memory_observer.py`,
  `services/jev.py` and `services/action_extraction.py`. Its validation and decision
  helpers have no runtime caller outside `services/jev.py`.
- `services/action_extraction.py` is imported only by `tests/test_action_extraction.py`,
  `tests/test_day2_routing_benchmark.py` and `scripts/day2_routing_benchmark.py`.
- Dispatcher writes: `user_settings`, `setting_revisions`, `setting_write_requests`,
  `context_operations`, `conversations`, and `session_gate`.

Source: [`services/actions.py`](../../../../apps/api/app/services/actions.py),
[`services/jev.py`](../../../../apps/api/app/services/jev.py),
[`domain/routing.py`](../../../../apps/api/app/domain/routing.py),
[`services/action_extraction.py`](../../../../apps/api/app/services/action_extraction.py).

## `services/actions.py` — the live authorized dispatcher

Purpose: models propose actions, deterministic handlers own effects, and the dispatcher
owns each short transaction and its durable idempotency key. One effect per
`(owner, request_id)`; a same-key retry with a different fingerprint is a 409.

### Walkthrough

`dispatch_action` first builds its own `async_sessionmaker` from the caller's bind, so it
never commits or rolls back a session the caller may still be reading. It hashes the key
with `_dispatch_key` and the fingerprint with `_dispatch_fingerprint`, rejects
`SelectApprovedVoice` with `422 USE_SETTINGS_ENDPOINT` (voice has exactly one writer, the
settings path), and looks for a handler `prepare` hook.

When a handler can prepare, `_claim_preparation` inserts a `preparing` `ContextOperation`
row with a lease. A completed row replays; a live `preparing` row is waited on with
`_wait_for_preparation`; an expired row is recovered. The prepare call runs in its own
read session and `_store_prepared` serialises the result (maximum 64 KiB, lease-fenced).
The effect transaction then runs `_dispatch_transaction` and `_record_completion`
completes or inserts the `ContextOperation`. Any failure deletes the preparation claim.

`_dispatch_transaction` takes the `session_gate` marker (serialising read-modify-write on
SQLite and PostgreSQL), verifies the conversation belongs to the owner and is not
deleted, replays a completed key, checks the preparation lease, then branches: settings
actions use `_apply_setting`; chat-scope `SetMemoryMode` uses
`_apply_conversation_memory_mode`; navigation/call-control/help use
`_navigation_result`; everything else uses `_run_handler`.

`dispatch_setting` is the owner-scoped path. It rejects a non-setting action and rejects
a chat-scope `SetMemoryMode` with `422 INVALID_SETTING_ACTION` because a chat-scoped mode
would be a silent no-op at owner level. When the action names a voice id, it first checks
the committed receipt with `_setting_receipt` (so a replay works while the catalogue is
down), then checks the approved set and calls `catalog.require`. Every other action skips
that separate session (#264): the replay check inside the transaction reads the same
receipt. Then, in one transaction, it takes the gate, checks the receipt, applies the
setting and inserts the receipt.

```mermaid
flowchart TD
    A["dispatch_action(action)"] --> B{"SelectApprovedVoice?"}
    B -- yes --> X["422 USE_SETTINGS_ENDPOINT"]
    B -- no --> C{"handler has prepare?"}
    C -- no --> E["_dispatch_transaction"]
    C -- yes --> D["_claim_preparation"]
    D -- replay --> Z["stored result"]
    D -- in progress --> D1["_wait_for_preparation"] --> Z
    D -- resume --> P["use stored prepared payload"]
    D -- winner --> P1["prepare in read session"] --> P2["_store_prepared"] --> E
    P --> E
    E --> F["gate, conversation check, replay, lease check"]
    F --> G{"action kind"}
    G -- setting --> G1["_apply_setting"]
    G -- chat memory mode --> G2["_apply_conversation_memory_mode"]
    G -- navigation / call control / help --> G3["_navigation_result"]
    G -- other --> G4["_run_handler"]
    G1 --> H["_record_completion"]
    G2 --> H
    G3 --> H
    G4 --> H
    H --> Z
```

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `_lease_expiry` | Computes a preparation lease expiry from `LEASE_SECONDS`. | → `str` |
| `_lease_expired` | Delegates to `services.leases.lease_expired`. | value → `bool` |
| `settings_value` | Maps a `UserSetting` row (or `None`) to `UserSettings`. | row → `UserSettings` |
| `clear_saved_voice` | Drops a dead saved voice, bumps the revision and appends a `SettingRevision`. | db, `owner_id` → `None` |
| `_replay_result` | Returns a stored result or raises 503 `ACTION_REQUEST_UNKNOWN`. | existing row → result |
| `EffectSession` | Narrow session wrapper for handlers. Mutation methods delegate; `commit`, `rollback` and `begin` raise 503 `ACTION_TRANSACTION_OWNED`. | — |
| `dispatch_action` | Owns factory, key, fingerprint, optional preparation and one effect transaction. | keyword args → result dict |
| `_preparation_values` | Builds the `preparing` claim row values, including the lease. | ids, key, fingerprint, lease → `dict` |
| `_existing_claim_outcome` | Returns replay / in-progress / None; owner or fingerprint mismatch raises 409 `IDEMPOTENCY_CONFLICT`. | existing row, owner, fingerprint → tuple `\| None` |
| `_recover_expired_claim` | Renews the lease when a prepared payload exists (resume), otherwise deletes and re-inserts (winner). | claim session, existing row, ids → tuple |
| `_claim_preparation` | Checks conversation ownership, inserts the claim with `insert_ignore`, then handles existing and expired claims. | factory, ids, key, fingerprint → tuple |
| `_store_prepared` | Serialises the prepared payload (maximum 64 KiB) and updates the claim under its lease. | factory, id, lease, prepared → `None` |
| `_wait_for_preparation` | Polls for up to 5 s at 10 ms; completed replays, failed/unknown raises 503, timeout raises 409 `ACTION_IN_PROGRESS`. | factory, key, owner, fingerprint → result |
| `_delete_preparation` | Lease-fenced delete of a preparation row. | factory, id, lease → `None` |
| `dispatch_setting` | Owner-scoped settings write with receipt-before-catalogue replay and a gate-serialised transaction. | keyword args → result dict |
| `_setting_receipt` | Returns a committed settings result or `None`; a fingerprint mismatch raises 409. | factory, owner, key, fingerprint → result `\| None` |
| `_dispatch_transaction` | One effect transaction: gate, conversation check, replay, lease check, effect branch, completion. | db, ids, action, handlers, prepared → result |
| `_dispatch_key` | `sha256("dispatch:" + owner + ":" + request_id)`. | owner, request id → `str` |
| `_setting_key` | `sha256("setting:" + owner + ":" + request_id)`. | owner, request id → `str` |
| `_setting_fingerprint` | Canonical JSON hash of the expected revision and the action. | revision, action → `str` |
| `_dispatch_fingerprint` | Canonical JSON hash of conversation id, expected revision and action. | ids, action → `str` |
| `_replay` | Returns a completed payload; owner/fingerprint mismatch raises 409; otherwise `None`. | existing row, owner, fingerprint → result `\| None` |
| `_apply_setting` | Revision compare-and-set, applies the action, writes `UserSetting` and `SettingRevision`, returns `{kind, settings, changed}`. | db, owner, revision, action → `dict` |
| `_navigation_result` | history / memory_explorer / help / client-effect payloads. | action → `dict` |
| `_apply_conversation_memory_mode` | One conditional UPDATE of `conversations` (revision CAS, live only); returns settings, mode and effective mode. | db, conversation, revision, action → `dict` |
| `_run_handler` | Looks up the handler (503 if absent) and passes `prepared` only when the handler has a `prepare` hook. | db, ids, action, handlers, prepared → handler result |
| `_record_completion` | Lease-fenced completion or a new completed `ContextOperation`; a lost lease raises 409 `ACTION_LEASE_LOST`. | db, ids, key, fingerprint, result → `None` |

Module data: `SETTING_ACTIONS` (speed, voice, captions, memory mode),
`CONVERSATION_SETTING_ACTIONS` (speed, captions), `PREPARATION_LEASE_SECONDS` (alias of
`LEASE_SECONDS`) and `PREPARED_MAX_BYTES = 64 * 1024`.

### Invariants and gotchas

- A handler cannot commit: `EffectSession.commit`, `rollback` and `begin` raise
  503 `ACTION_TRANSACTION_OWNED`; the dispatcher owns the one commit.
- Preparation runs once outside the effect transaction and is stored under a lease, so a
  concurrent duplicate waits instead of preparing twice.
- A same-key retry with a different fingerprint is a 409, never a second effect.
- `dispatch_setting` deliberately has no conversation parameter: a preference must be
  writable before any conversation exists, and inventing one would leak into history.
- The committed settings receipt is checked before catalogue validation, so a replay does
  not depend on the voice provider being available.
- The conversation memory-mode update is one conditional UPDATE guarded by the revision
  and `deleted_at IS NULL`, so a concurrent PUT and command cannot both win.
- `_run_handler` passes `prepared` only to handlers that expose `prepare`; the others get
  six standard kwargs: `db`, `owner_id`, `conversation_id`, `request_id`,
  `expected_revision` and `action`.
- `_record_completion` with a prepared operation is lease-fenced; a lost lease rolls back
  the effects with 409 `ACTION_LEASE_LOST`.

### Tests

`tests/test_actions.py`, `tests/test_action_transactions.py`,
`tests/test_action_leases.py`, `tests/test_action_leases_postgres.py`, plus the settings
and memory-mode cases in `tests/test_finalized_commands.py` and
`tests/test_memory_mode_chat.py`.

## `services/jev.py` — the older routing client

Purpose: one-request, zero-retry classification of intent, response tier and complexity,
with reservation-first delivery, a circuit breaker and a safe bypass. The client keeps no
cache and no ledger.

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `JevCircuitBreaker` | Three consecutive operational failures open a five-minute bypass window; local conditions do not count. | — |
| `_classification_state` | Builds the bounded routing state, mapping `InstructionTooLong` and `ValueError` to a bypass reason. | instruction, context → `(state, error)` |
| `JevClient` | One-request, zero-retry routing classifier; requires a callable reserve callback and a positive deadline. | — |
| `JevClient.classify` | Guard, shape state, build payload, reserve inside the same total deadline, post, check status, validate, then success or failure. | keyword args → `RoutingOutcome` |
| `JevClient._post` | Per-call `AsyncClient`, bearer auth, no redirects. | payload → `httpx.Response` |
| `JevClient._status_failure` | 200 → `None`; 402 or credit wording → `CREDIT_EXHAUSTED`; else `PROVIDER_FAILURE`. | response → `str \| None` |
| `JevClient._bypass` | Builds a `RoutingOutcome(kind="bypass", reason=...)` with elapsed time. | ids, reason, start → `RoutingOutcome` |

`JevCircuitBreaker` exposes `consecutive_failures`, `open_until`, `is_open`,
`record_failure` and `record_success`. `JevClient` also has `circuit`, `_guard`,
`_elapsed` and `_failure`.

Constants: `JEV_ENDPOINT`, `DEFAULT_DEADLINE_SECONDS = 0.75`,
`DEFAULT_FAILURE_THRESHOLD = 3`, `DEFAULT_BYPASS_SECONDS = 300.0`,
`MICRO_USD_PER_INPUT_TOKEN = 0.042`, and `ReservationCallback`.

### Invariants and gotchas

- The routing deadline is one total bound covering both reservation and network; the UI
  classifier uses separate bounds (0.3 s reservation, 1.2 s provider).
- `_post` creates a new client per call, so it does not reuse connections; the live UI
  client does.
- Missing key and an open circuit are bypasses and send nothing.
- The circuit records only provider or validation failures; a reservation denial or an
  oversized instruction does not count.
- `JevClient` has no runtime importer. Only the endpoint, the breaker class and the
  callback alias are live.

### Tests

`tests/test_jev_routing.py` (validation, eligibility, bounding, immutability) and
`tests/test_day2_boundaries.py`.

## `domain/routing.py` — pure routing contracts

Purpose: question wording, bounded state construction, strict payload validation and the
decision/eligibility rules for the older routing stack. It performs no I/O.

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ClassificationError` | Carries a machine code for an unusable vendor body. | `code` → exception |
| `InstructionTooLong` | Raised instead of truncating the current instruction. | → exception |
| `classification_questions` | Returns a fresh deep copy of `CLASSIFICATION_QUESTIONS`. | → `dict` |
| `_canonical_json` | Sorted, compact JSON used for size accounting. | value → `str` |
| `build_classification_state` | Bounds the instruction (4000 chars) and adds newest-first context while it fits under `MAX_STATE_CHARS`; sets `context_truncated`. | instruction, context → `dict` |
| `_state` | Builds the `{current_instruction, recent_context, context_truncated}` object. | instruction, context, omitted → `dict` |
| `build_systemone_request` | `{model, state, questions}` for the routing client and benchmark. | state → `dict` |
| `UsageMetadata` | `input_tokens` and `output_tokens`, both non-negative. | — |
| `ReservationRequest` | `request_id`, `provider`, `model`, estimated tokens/cost, `purpose` (`classification` or `extraction`). | — |
| `RoutingOutcome` | Immutable `kind` (`decision`, `clarification`, `bypass`) plus decision, reason, usage and elapsed time. | — |
| `RoutingOutcome.kind_is_consistent` | Validator: finite elapsed, a decision required for decision/clarification, no decision for bypass, and a reason for bypass/clarification. | → self |
| `RoutingOutcome.automatic_action_eligible` | Decision + supported intent + `permits_automatic_action()`. | → `bool` |
| `authorize_automatic_action` | Adds the typed-action kind check to the eligible outcome. | outcome, action → `bool` |
| `decision_policy` | Resolves a `ResponsePolicy` from the decision's tier. | decision, preference → `ResponsePolicy` |
| `_choice_answer` | Validates one answer: type, option, confidence, probability sum and maximum selected choice. | answers, name, options → `(choice, probabilities, confidence)` |
| `_confidence` | Finite number in `[0, 1]`; booleans rejected. | answer → `float` |
| `_probabilities` | Exact option set, finite values in `[0, 1]`. | answer, options → `dict[str, float]` |
| `_usage` | Optional usage block; malformed values yield `None`. | payload → `UsageMetadata \| None` |
| `validate_classification_payload` | Requires the exact model and the three questions, builds a `Decision`, and turns ambiguous or low-confidence action intents into `clarification`. | payload, ids, policy version → `RoutingOutcome` |

Constants and data: `JEV_MODEL = "jev-1.14.0"`, `ROUTING_POLICY_VERSION`,
`MAX_INSTRUCTION_CHARS = 4000`, `MAX_STATE_CHARS = 6000`, `MAX_CONTEXT_ENTRIES = 12`,
`MAX_CONTEXT_ENTRY_CHARS = 800`; question names `INTENT_QUESTION`,
`TIER_QUESTION`, `COMPLEXITY_QUESTION`; tables `INTENT_CRITERIA`, `TIER_OPTIONS`,
`TIER_BY_OPTION`, `COMPLEXITY_CRITERIA`, `CLASSIFICATION_QUESTIONS` and
`ACTION_INTENTS`.

### Invariants and gotchas

- The current instruction is never shortened; an oversized instruction raises
  `InstructionTooLong`.
- Context is added newest-first while the canonical JSON fits; older entries are omitted
  rather than pretending the context is complete.
- Validation rejects a substituted model, unknown options, a probability sum outside
  tolerance, and a declared choice that is not the maximum.
- Vendor confidence is informational; the decision carries the validated distribution.
- `JEV_MODEL` and `ReservationRequest` are the only live pieces for the UI classifier.
  `validate_classification_payload` and `RoutingOutcome` are used only by the older
  routing client and tests; `authorize_automatic_action` and `decision_policy` have no
  runtime caller.

### Tests

`tests/test_jev_routing.py` and `tests/test_day2_boundaries.py`.

## `services/action_extraction.py` — unused LLM extraction

Purpose: bounded, side-effect-free extraction of one typed action from text, with a
deterministic exact fast path, structural safety checks, reservation-before-generation and
clarification outcomes. It never dispatches an action and never mutates state.

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `GenerationResult` | Optional wrapper for a generated payload plus usage. | — |
| `GenerationConfig` | Provider, model, max output tokens and per-million prices; `prices_are_finite` rejects non-finite prices. | — |
| `GenerationRequest` | Bounded prompt (max 4000 chars), model, max output tokens and `response_format="json"`. | — |
| `ExtractionOutcome` | `action`/`clarification`, `source` (`exact`/`generated`/`none`), reason and usage. | — |
| `ExtractionOutcome.kind_is_consistent` | Action requires an action and a non-`none` source; clarification requires a reason and forbids an action. | → self |
| `unsafe_utterance_reason` | Returns `QUOTED_UTTERANCE`, `NEGATED_UTTERANCE` or `COMPOUND_UTTERANCE` from structural markers. | text → `str \| None` |
| `_ordered_unique` | Sorted unique non-empty strings. | sequence → `tuple` |
| `_bounded_context` | Keeps at most the 4 newest entries, trims each to 400 chars with an ellipsis, and returns them oldest-first. | context → `list[str]` |
| `_action_examples` | Allowed JSON examples filtered by `allowed_kinds`. | kinds → `list[str]` |
| `build_extraction_prompt` | Builds one JSON-only prompt; overflowing prompt first drops context, then raises `InstructionTooLong`. | text, allowed ids, context, kinds → `str` |
| `_restriction_reason` | Returns `UNSUPPORTED_ACTION`, `UNSUPPORTED_VOICE` or `UNSUPPORTED_OPERATION`. | action, allowed lists → `str \| None` |
| `_clarification` | Builds a clarification outcome. | reason, usage → `ExtractionOutcome` |
| `_parse_generated_payload` | Unwraps `GenerationResult`, parses JSON strings and requires a mapping. | raw → `(mapping \| None, usage)` |
| `extract_action` | Validates dependencies, bounds text, tries the exact path, checks structural safety, builds the prompt, reserves and generates, then parses the outcome. | text, callbacks, config, allowed ids → `ExtractionOutcome` |
| `_validate_inputs` | Missing reserve/generate/config/request id raises immediately. | callbacks, config, id → `None` |
| `_exact_outcome` | `parse_exact_command` plus restriction checks. | instruction, allowed lists → `ExtractionOutcome \| None` |
| `_prompt` | Error-mapped `build_extraction_prompt`. | instruction, allowed lists → `(prompt, error)` |
| `_generated_outcome` | NoAction / unsupported / invalid → clarification; otherwise `parse_action` plus restrictions. | payload, usage, allowed lists → `ExtractionOutcome` |
| `_reservation` | Token estimate `ceil(len(prompt) / 4)`, cost from the configured prices, `purpose="extraction"`. | request id, prompt, config → `ReservationRequest` |
| `_generate_payload` | Reservation denial or generation exception returns a reason, never an action. | reservation, prompt, config, callbacks → `(payload, usage, error)` |

Constants: `EXTRACTION_MODEL = "deepseek-flash"`, `MAX_INSTRUCTION_CHARS = 500`,
`MAX_PROMPT_CHARS = 4000`, `MAX_CONTEXT_ENTRIES = 4`, `MAX_CONTEXT_ENTRY_CHARS = 400`.
Safety tables: `_NEGATION_TOKENS`, `_COMPOUND_MARKERS`, `_QUOTE_CHARS` and the sentence
regexes.

### Invariants and gotchas

- Reservation denial and generation failure never produce an action.
- Quoted, negated or compound utterances never reach generation.
- Voice and operation ids must come from the caller's approved lists.
- The current instruction is never shortened; context is dropped first.
- There is no runtime importer: this is the replaced extraction stack, kept for tests and
  the benchmark.

### Tests

`tests/test_action_extraction.py` and `tests/test_day2_routing_benchmark.py`.
