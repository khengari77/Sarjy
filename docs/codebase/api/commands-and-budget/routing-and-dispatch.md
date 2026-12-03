# Routing and dispatch

This file covers two things that are easy to confuse. `services/actions.py` is the
live authorized dispatcher that owns every effect reached from a command. `services/jev.py`
and `domain/routing.py` are the older Jev intent/tier/complexity routing stack; only shared
primitives from them are used at runtime.

## Where it sits

- `services/actions.py` is imported by `services/commands.py` (`dispatch_action`,
  `dispatch_setting`), `routes/actions.py` (`dispatch_setting`, `settings_value`)
  and `routes/voice.py` (`clear_saved_voice`). It is on the `/command` request but
  makes no provider call.
- `services/jev.py` is imported at runtime only by `services/jev_ui.py`, which takes
  `JEV_ENDPOINT`, `JevCircuitBreaker` and `ReservationCallback`.
- Dispatcher writes: `user_settings`, `setting_revisions`, `setting_write_requests`,
  `context_operations`, `conversations`, and `session_gate`.

Source: [`services/actions.py`](../../../../apps/api/app/services/actions.py),
[`services/jev.py`](../../../../apps/api/app/services/jev.py),
[`domain/routing.py`](../../../../apps/api/app/domain/routing.py).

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

## `services/jev.py` — the Jev endpoint and circuit breaker

What is left of the first routing client (removed 3 Dec with its tests): the endpoint, the breaker and the reservation
callback type that `services/jev_ui.py` (`JevUiClient`, the only live Jev client) imports.

### Symbols

| Symbol | Purpose | In → out |
|---|---|---|
| `JEV_ENDPOINT` | The Jev System One URL. | — |
| `JevCircuitBreaker` | Three consecutive operational failures open a five-minute bypass window; local conditions do not count. | `record_failure`, `record_success`, `open` |
| `ReservationCallback` | The spending owner's approval before each call. | `ReservationRequest` → `Awaitable[bool]` |

Constants: `DEFAULT_FAILURE_THRESHOLD = 3`, `DEFAULT_BYPASS_SECONDS = 300.0`.

### Tests

`tests/test_jev_circuit_breaker.py` and `tests/test_jev_ui_commands.py`.

## `domain/routing.py` — the Jev model id and the reservation request

`JEV_MODEL` (`"jev-1.14.0"`) and `ReservationRequest`, the request a spending owner approves before each Jev call.
Imported by `domain/ui_routing.py`, `services/jev_ui.py`, `domain/memory_observer.py` and `services/jev.py`. The
older classification payload, validation and decision helpers were removed on 3 Dec with `JevClient`.
