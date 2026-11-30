# Domain: accounts, contracts, access and settings

This file covers the pure domain modules that define account policy, the shared
immutable contracts, shared-secret comparison, call admission and voice-id
rules. None of them imports a web framework, a database driver or a provider
client; the services and routes own the I/O.

## Where these modules sit

| Module | Callers | Hot path | Tables |
|---|---|---|---|
| [`apps/api/app/domain/accounts.py`](../../../../apps/api/app/domain/accounts.py) | `services/accounts.py`, `routes/accounts.py`, `tests/test_accounts.py` | No | none |
| [`apps/api/app/domain/contracts.py`](../../../../apps/api/app/domain/contracts.py) | routes, services, the voice worker, `infrastructure/database.py`, the contract exporter | Indirectly, on call start and each turn payload | none |
| [`apps/api/app/domain/secrets.py`](../../../../apps/api/app/domain/secrets.py) | `main.py`, `routes/worker.py`, `routes/wordle.py`, `routes/accounts.py`, `domain/context_operations.py` | At the start of protected requests | none |
| [`apps/api/app/domain/sessions.py`](../../../../apps/api/app/domain/sessions.py) | `routes/voice.py`, `routes/worker.py`, `services/conversation_delete.py` | Call start and each worker request | none |
| [`apps/api/app/domain/voices.py`](../../../../apps/api/app/domain/voices.py) | `config.py`, `services/voices.py`, `routes/voice.py` | No | none |
| [`apps/api/app/domain/__init__.py`](../../../../apps/api/app/domain/__init__.py) | package marker only | No | none |

## accounts.py — account policy

**Purpose.** Defines the accepted shape of addresses, passwords and session
tokens, and the fixed-window arithmetic used for attempt limits. It never
touches the credential provider or a table.

**Walkthrough.** `routes/accounts.py` calls `normalized_email` and
`acceptable_password` before any provider call, and `services/accounts.py`
calls `valid_session_token` when it accepts, replaces or revokes a session
token. Attempt limiting uses `window_start` to floor the current instant to a
fixed window, then `retry_after_seconds` to tell the caller how long to wait
when the limit is reached. `AttemptLimit` instances name the three limits and
their windows; `services/accounts.py` turns each into a keyed row in
`account_attempt_windows`.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `AttemptLimit` | Frozen value object for one limit | `name`, `attempts`, `window: timedelta` | Stored as constants only |
| `normalized_email` | Comparison form of an address | `str -> str \| None` | Strips and lower-cases; rejects more than 254 characters or a non-match of `_EMAIL`; never raises |
| `acceptable_password` | Password shape check | `str -> bool` | At least 8 characters, at most 72 UTF-8 **bytes**, no NUL; unencodable text is rejected |
| `valid_session_token` | Session-token shape check | `str -> bool` | Exactly 43 characters of `[A-Za-z0-9_-]` |
| `window_start` | Floor an instant to a fixed window | `(datetime, timedelta) -> datetime` | Epoch-aligned integer seconds; returns an aware UTC datetime |
| `retry_after_seconds` | Seconds until the window rolls | `(datetime, timedelta) -> int` | At least 1; rounds up with `int(remaining) + 1` |

**Constants.** `SESSION_TTL` is 30 days; `PASSWORD_MIN` is 8 and
`PASSWORD_MAX_BYTES` is 72; `EMAIL_MAX` is 254; `SOURCE_LIMIT` is 30 attempts
per 10 minutes; `EMAIL_SOURCE_LIMIT` is 10 per 10 minutes; `SIGN_UP_LIMIT` is
60 per hour; `ATTEMPT_RETENTION` is one day.

**Invariants and gotchas.** Only failures are counted, so a success gives the
attempt back and people sharing one address do not consume each other's budget.
There is deliberately no email-only limit: the module comment says it would let
a stranger lock an owner out. `window_start` uses `datetime.timestamp()`, so it
relies on callers passing aware instants.

**Tests.** `tests/test_accounts.py`, in particular
`test_normalized_email_is_stable_and_bounded`,
`test_accepted_passwords_fit_the_provider`, `test_windows_contain_their_instant`,
`test_a_stranger_cannot_lock_an_owner_out_from_elsewhere` and
`test_successes_do_not_use_up_a_shared_address`.

## contracts.py — immutable shared contracts

**Purpose.** Defines the frozen Pydantic models and string enums exchanged
between routes, services, the worker and the generated TypeScript client. Every
transform returns a new model and never mutates its input.

**Where it sits.** `routes/worker.py` builds and validates `ModelRequest` and
`UserSettings` before dispatch; `routes/actions.py` validates actions with
`parse_action`; `routes/voice.py` uses `TIER_CAPS`, `ResponsePreference` and
`resolve_response_policy`; `services/memory*.py`, `services/actions.py` and
`services/commands.py` use the memory and action models;
`infrastructure/database.py` imports `SCOPE_GLOBAL`; the voice worker
(`services/voice-agent/main.py`, `generation.py`, `snapshot_request.py`) uses
`ModelRequest` and its parts. `contract_components` feeds
`scripts/export_contracts.py` and therefore `packages/contracts/openapi.json`.

**Walkthrough.** A response policy starts at `resolve_response_policy`: an
explicit tier goes straight through `ResponsePolicy.for_tier`, whose
`cap_matches_tier` validator insists the cap equals `TIER_CAPS[tier - 1]`; a
classified tier is first validated then bounded by `PREFERENCE_MAX_TIER`.
An untrusted browser or worker payload reaches a handler through
`parse_action`, which runs the discriminated `ACTION_ADAPTER`; settings changes
then pass through `apply_settings_action`, which uses `model_copy` and increments
`revision` only when a value actually changed. Tool parameter dictionaries pass
through `_freeze_json` on input and `_thaw_json` on serialization, so nested
containers are immutable and key-sorted in memory and plain JSON on the wire.
The contract exporter calls `contract_components`, which merges each model's
`$defs` and adds `Action` as a `oneOf` of every action model.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `_freeze_json` | Recursively copies JSON data into immutable, key-sorted containers | `Any -> Any` | Rejects non-string keys, non-finite floats and non-JSON values with `TOOL_PARAMETERS_NOT_JSON` |
| `_thaw_json` | Reverses `_freeze_json` | `Any -> Any` | Plain dicts and lists; never raises |
| `_on_speed_step` | Shared speed-step validator | `float -> float` | Rejects values not on a 0.1 step with `SPEAKING_SPEED_STEP` |
| `Contract` | Base model for every contract | fields -> frozen model | `frozen=True`, `extra="forbid"` |
| `Intent` | Routing outcome enum | member -> wire string | Values are `conversation`, `ui_control`, `voice_setting`, `memory_search`, `memory_modification`, `conversation_navigation`, `tool_request`, `ambiguous` |
| `Complexity` | Complexity enum | member -> wire string | `simple` or `complex` |
| `ResponsePreference` | Saved response preference | member -> wire string | `automatic`, `brief`, `balanced`, `detailed` |
| `DecisionSource` | Where a routing decision came from | member -> wire string | `local_exact`, `jev`, `bypass` |
| `ResponsePolicy` | One validated tier and its cap | `tier`, `max_output_tokens`, `preference` | `tier` 1–5; cap 64–1024; `cap_matches_tier` raises `TIER_CAP_MISMATCH`; `for_tier` clamps only the cap lookup, so the field still rejects an out-of-range tier |
| `resolve_response_policy` | Resolve a preference, explicit tier or classified tier | `(preference, explicit_tier, classified_tier) -> ResponsePolicy` | Explicit tier wins; a classified tier is validated then bounded by `PREFERENCE_MAX_TIER`; default is tier 2 bounded by the preference |
| `Decision` | Validated routing output | fields -> frozen model | Probability map must contain every `Intent`, each in [0,1], sum 1 ± 1e-6, selected intent at the maximum ± 1e-9; `confidence` must be finite; `probabilities` becomes a `MappingProxyType`; properties `selected_probability`, `runner_up`, `lead`; `permits_automatic_action` uses the distribution and thresholds, never vendor confidence |
| `Decision.probabilities_are_consistent` | Post-validation of the distribution | `Decision -> Decision` | Raises `PROBABILITY_OUTCOMES_MISMATCH`, `PROBABILITY_RANGE`, `PROBABILITY_SUM` or `SELECTED_INTENT_NOT_MAXIMUM` |
| `Decision.permits_automatic_action` | Whether the distribution clears the action threshold | `threshold`, `lead` -> `bool` | Rejects `AMBIGUOUS`; uses `selected_probability` and `lead` |
| `UserSettings` | Durable presentation preferences | fields -> frozen model | Speed 0.8–1.2 on 0.1 steps; voice id `^[A-Za-z0-9_-]{1,100}$`; `memory_mode` defaults `auto`; `revision >= 0` |
| `MemorySource` | Provenance of a memory | fields -> frozen model | Turn id optional; conversation id and creation instant required |
| `MemoryRecord` | One memory handed to the model | fields -> frozen model | Content 1–4000 characters; status `active`, `superseded` or `excluded`; an embedding, when present, must have 1536 numbers |
| `ContextEntry` | One context item | fields -> frozen model | `role` is one of the five literals; text 1–16000 characters (one entry; the whole context's budget is `DEFAULT_MAX_CHARS`, 32,000) |
| `ContextSelection` | A revision and its included items | fields -> frozen model | `excluded_ids` must be disjoint from included ids (`EXCLUDED_RECORD_INCLUDED`) |
| `ToolSpec` | Frozen tool schema | fields -> frozen model | Name `^[a-z][a-z0-9_]{0,63}$`; `parameters_are_immutable` freezes the mapping; `serialize_parameters` thaws it |
| `ModelMessage` | One provider message | fields -> frozen model | Role is `system`, `user` or `assistant` |
| `ModelToolItem` | One tool call or result | fields -> frozen model | `kind` is `call` or `result`; call id and name required |
| `AssistantContinuation` | An interrupted assistant turn | fields -> frozen model | `kind` is always `assistant`; `interrupted` defaults false |
| `ModelRequest` | The whole provider request | fields -> frozen model | `memories_are_permitted` rejects an excluded memory (`EXCLUDED_MEMORY_IN_REQUEST`), a settings-revision mismatch (`SETTINGS_REVISION_MISMATCH`), a first message that is not the instructions (`MODEL_INSTRUCTIONS_MISMATCH`), an unknown tool continuation (`UNSUPPORTED_TOOL_CONTINUATION`), a duplicate call (`DUPLICATE_TOOL_CALL`) and an out-of-order result (`INVALID_TOOL_RESULT`) |
| `ModelRequest.memories_are_permitted` | Checks exclusions, settings revision and tool history | `ModelRequest -> ModelRequest` | Pure; raises the errors above |
| `AdjustSpeakingSpeed` | Relative speed action | `delta` -> action | `delta` is non-zero and on a 0.1 step (`SPEAKING_SPEED_STEP`) |
| `SetSpeakingSpeed` | Absolute speed action | `speed` -> action | Speed 0.8–1.2 on a 0.1 step |
| `SelectApprovedVoice` | Voice selection action | `voice_id` -> action | `None` is the explicit clear; otherwise the same id pattern |
| `ShowConversationHistory` | Opens history | — -> action | No fields |
| `OpenMemoryExplorer` | Opens the memory panel | — -> action | No fields |
| `EndCall` | Ends the call | — -> action | No fields |
| `MuteMicrophone` | Mutes the microphone | — -> action | No fields |
| `NewConversation` | Starts a chat | — -> action | No fields |
| `ShowHelp` | Requests help | `topic` -> action | Topic is `general` or `memory` |
| `SetCaptionsVisible` | Captions toggle | `visible` -> action | No extra validation |
| `SetMemoryMode` | Account or chat memory mode | `mode`, `scope` -> action | Clearing (`mode=None`) is valid only with `scope="chat"` (`MEMORY_MODE_CLEAR_REQUIRES_CHAT`) |
| `SetTheme` | Browser-local theme | `theme` -> action | Intentionally absent from `UserSettings`; the server records nothing |
| `SearchMemory` | Memory search action | `query`, `limit` -> action | Query 1–200 characters; limit 1–20 |
| `ProposeContextExclusion` | Exclusion proposal | `query`, `keep`, `exclude` -> action | Query 1–200 characters |
| `RestoreContextOperation` | Undo an operation | `operation_id` -> action | Id 1–100 characters |
| `parse_action` | Validate an untrusted action payload | `Mapping -> Action` | Copies to a dict and runs `ACTION_ADAPTER`; unknown kinds fail |
| `apply_settings_action` | Pure settings transform | `(UserSettings, Action) -> UserSettings` | Returns the same object when nothing changed; otherwise a copy with `revision + 1`; speed is rounded to 0.1 and clamped; non-account `SetMemoryMode` and every `SetTheme` are ignored |
| `contract_components` | JSON Schema fragments for OpenAPI | — -> `dict[str, dict]` | Pops each model's `$defs` into the component map; adds `Action` as a `oneOf` of all action models |

**Constants.** `EMBEDDING_DIMENSIONS` is 1536 and `EMBEDDING_MODEL` is
`text-embedding-3-small`; `SPEAKING_SPEED_MIN`/`MAX`/`STEP` are 0.8/1.2/0.1;
`TIER_CAPS` is `(64, 128, 256, 512, 1024)`; `CONFIDENCE_THRESHOLD` is 0.90 and
`CONFIDENCE_LEAD` is 0.20; `DEFAULT_TIER` is 2; `PROBABILITY_TOLERANCE` is 1e-6
and `PROBABILITY_MAX_TOLERANCE` is 1e-9; `SCOPE_GLOBAL` is `"global"` and
`SCOPE_CONVERSATION` is `"conversation"`; `PREFERENCE_MAX_TIER` maps automatic
to 5, brief to 2, balanced to 3 and detailed to 5; `MemoryMode` is
`Literal["off", "ask", "auto"]`; `ThemeName` is `Literal["light", "dark", "system"]`.
The module also builds `ACTION_TYPES` with `get_args`, and `Action` as a
discriminated union backed by `ACTION_ADAPTER`; `CONTRACT_MODELS` fixes the
export order.

**Invariants and gotchas.** Every model is frozen and forbids extra fields.
`Decision.confidence` is vendor-reported and informational; tests assert that
routing uses the distribution instead. `MemoryRecord.embedding` is a tuple so
equality works. `ModelRequest.settings` has no default even though its value is
optional. `contract_components` is the only bridge from the app to the checked-in
OpenAPI document.

**Tests.** `tests/test_contracts.py`, `tests/test_contracts_drift.py`,
`tests/test_architecture.py` (`test_domain_has_no_io_or_framework_imports`) and
`tests/test_properties.py`.

## secrets.py — constant-time shared-secret comparison

**Purpose.** Provides one constant-time comparison for every configured shared
secret. It compares UTF-8 bytes so a malformed non-ASCII credential is denied
instead of raising `TypeError` from `hmac.compare_digest` on two strings.

**Walkthrough.** `secret_matches` is called by the web access check in
`main.py`, the worker and Wordle guards, the account source check and the proposal
signature check in `domain/context_operations.py`. It rejects non-strings, an
empty configured secret and unencodable text before calling
`hmac.compare_digest`.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `secret_matches` | Compare a supplied secret with the configured one | `(object, object) -> bool` | `False` for non-strings, an empty expected value or unencodable text; never raises; an unset secret cannot authorize a caller |

**Tests.** `tests/test_secret_comparison.py`.

## sessions.py — call admission policy

**Purpose.** Pure admission policy for starting and keeping a voice call. The
database transaction supplies the inputs; this module only looks at status,
expiry and the active-owner list.

**Walkthrough.** `routes/voice.py` loads the active calls and calls
`admission_error` before it creates a session; the same route and
`routes/worker.py` call `call_is_live` when they need to know whether a session
may still write. `services/conversation_delete.py` uses `call_is_live` to refuse
deleting a conversation with a live call.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `call_is_live` | Whether a voice session may still write | `(status, expires_at, now, statuses=...) -> bool` | Status must be in `ACTIVE_CALL_STATUSES` and `expires_at > now`; both timestamps are ISO-8601 strings compared lexicographically |
| `admission_error` | Rejection for a new call | `(active_owner_ids, owner_id, *, max_calls=0) -> str \| None` | Returns `CALL_LIMIT_REACHED` when the owner already has a call or `max_calls` calls exist (0 = unlimited), else `None` |

**Constants.** `ACTIVE_CALL_STATUSES` is `("starting", "active")`.

**Tests.** `tests/test_properties.py`
(`test_full_call_capacity_always_rejects`,
`test_admission_allows_a_new_owner_when_capacity_is_free`,
`test_admission_rejects_an_owner_who_already_has_a_call`) plus the voice-route
tests.

## voices.py — approved-voice identifiers

**Purpose.** Parses and validates the operator's comma-separated list of
approved voice ids, and exposes the shared identifier pattern.

**Walkthrough.** `config.py` calls `parse_voice_ids` while validating settings;
`services/voices.py` uses the result for catalogue gating; `routes/voice.py`
uses `VOICE_ID_PATTERN` for asset paths.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `parse_voice_ids` | Parse an approval list | `str -> tuple[str, ...]` | Drops empty entries, removes duplicates while preserving order; any malformed id raises `ValueError("VOICE_IDS_INVALID")` |

**Constants.** `VOICE_ID_PATTERN` is `^[A-Za-z0-9_-]{1,100}$`.

**Tests.** `tests/test_voices.py`
(`test_parse_voice_ids_round_trips_valid_identifiers`,
`test_parse_voice_ids_rejects_malformed_identifiers`,
`test_settings_reject_a_malformed_approved_voice_list`).

## onboarding.py — first-run checklist rules

File: [`domain/onboarding.py`](../../../../apps/api/app/domain/onboarding.py). Pure; no I/O.

| Symbol | Behaviour |
|---|---|
| `Step` | `Literal["weather", "command", "memory", "inspector"]`. |
| `STEPS` | The four steps in checklist order. |
| `ticked` | The steps after ticking one, in checklist order. Unknown, non-string or repeated values change nothing. |
| `complete` | True when every step in `STEPS` is present. |

Used by `services/onboarding.py` and `routes/onboarding.py`. Tests: `tests/test_onboarding.py`.

## domain/__init__.py

An empty package marker. Every `domain/*.py` file is still scanned by
`tests/test_architecture.py`, so the package obeys the same purity rules.

## Tests for this file

`tests/test_accounts.py`, `tests/test_contracts.py`,
`tests/test_contracts_drift.py`, `tests/test_secret_comparison.py`,
`tests/test_properties.py`, `tests/test_voices.py`,
`tests/test_architecture.py`.
