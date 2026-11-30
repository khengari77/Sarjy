# Ownership, fenced leases, room cleanup and the introduction mark

Four small services that share one theme: they decide whether a durable object
may be touched at all. [`authorization.py`](../../../../apps/api/app/services/authorization.py)
is the only definition of "this conversation (or memory) belongs to this owner";
[`leases.py`](../../../../apps/api/app/services/leases.py) supplies the fenced
lease timestamps that let a worker keep or lose that right over time;
[`session_cleanup.py`](../../../../apps/api/app/services/session_cleanup.py)
deletes the LiveKit room of a terminal voice session retryably;
[`intro.py`](../../../../apps/api/app/services/intro.py) records the one-time
introduction acknowledgement shared by the worker and the browser.

---

## `apps/api/app/services/authorization.py` — owner-scoped reads

### Purpose

Provides the single owner-scoped read boundary for conversations and memories, so
no caller writes its own ownership query. A match requires both the identifier
and the owner; anything else is a 404 that does not distinguish "missing" from
"someone else's".

### Where it sits

Imported by `dependencies._owned_dependency` (the `owned` FastAPI dependency),
by `routes/memory.py` and `routes/system.py`, and by the services
`context_blocks`, `context_operations`, `conversation_delete`, `memory`,
`memory_capture`, `temporary_memory`, `turn_context_receipt` and
`voice_exclusions`. Tables: `conversations`, `memories`. HOT: turn-context
assembly and every memory path call it.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `owned_conversation` | Selects a conversation by id **and** owner, optionally locking the row. | session, owner id, conversation id, keyword `lock=False`, `include_deleted=False`, `key_share=False` -> `Conversation` | Excludes `deleted_at IS NOT NULL` unless `include_deleted`. Missing → `HTTPException(404, {"code": "CONVERSATION_NOT_FOUND"})`. With `lock`, uses `with_for_update(key_share=key_share)`; the code comment explains `key_share` is `FOR NO KEY UPDATE`, which "excludes other writers of the row but not foreign-key checks, so a holder cannot deadlock with a session that inserts a child row (a memory) while holding the owner lock". |
| `owned_memory` | Selects a memory by id and owner. | session, owner id, memory id -> `Memory` | Missing → 404 `MEMORY_NOT_FOUND`. No lock and no status filter: the memory services apply their own visibility rules to `Memory.status` (including `deleted`). |

### Invariants and gotchas

- There is no admin override and no soft-deleted read unless the caller passes
  `include_deleted`, which only the delete path does.
- `tests/test_architecture.py` (`test_conversation_ownership_has_a_single_definition`)
  fails if any other module defines an `owned_conversation`/
  `_owned_conversation` function, so a second ownership rule cannot appear
  unnoticed.
- The 404 is deliberate: a 403 would confirm that a conversation with that id
  exists for another owner.

### Tests

`tests/test_architecture.py`, `tests/test_day2_boundaries.py`,
`tests/test_select_tests.py`, and the conversation-scoped route suites
(`tests/test_context_workflow.py`, `tests/test_memory_routes.py`,
`tests/test_conversation_delete.py`) which assert 404 on foreign ids.

---

## `apps/api/app/services/leases.py` — fenced lease timestamps

### Purpose

Supplies the short, renewable claim on one durable operation used by the action
dispatcher and memory-capture claims. A worker may apply effects only while it
still owns the lease; a takeover replaces the lease id so the previous holder's
fenced writes and receipts fail closed.

### Where it sits

Used by `services/actions.py` (which defines its own
`PREPARATION_LEASE_SECONDS` and passes it as `seconds=`) and by
`services/memory_capture.py`. It has no tables of its own; callers store the
returned strings in `context_operations.lease_expires_at` and
`memory_capture_decisions.lease_expires_at`. Imported on the action and memory
paths, so HOT for those requests, but it does no I/O.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `lease_expiry` | `now(UTC) + seconds`, as an ISO string. | keyword `seconds=LEASE_SECONDS` -> `str` | No database access; the caller writes the value in its own transaction. |
| `lease_expired` | True for a missing value, an unparsable value, or a timestamp at or before now. | `str \| None` -> `bool` | Parses with `datetime.fromisoformat` and compares datetimes, never strings — the module comment says expiry "is decided by parsing the ISO timestamp, never by string comparison". Fails closed: unreadable means expired. |

Constant: `LEASE_SECONDS = 120`. The comment explains why: the lease is longer
than the longest fenced effect (the 20 s embedding timeout plus a short database
write), so a live worker is never taken over mid-write, and there is no poll loop
in memory capture, so takeover happens only after the lease expires.

### Invariants and gotchas

- Both functions use the wall clock; there is no injectable clock, so tests
  advance real time or construct timestamps directly.
- A lease is advisory until a fenced write checks it: `lease_expired` alone does
  not stop a write, the owning service's `UPDATE … WHERE lease_id = ?` does.
- Because expiry is parse-based, a stored value with a different offset still
  compares correctly; a garbage value counts as expired instead of raising.

### Tests

`tests/test_action_leases.py`, `tests/test_action_leases_postgres.py`,
`tests/test_memory_capture.py`, `tests/test_memory_claims.py`,
`tests/test_memory_claims_postgres.py`.

---

## `apps/api/app/services/session_cleanup.py` — retryable room deletion

### Purpose

Deletes the LiveKit room that belongs to a terminal voice session, and
reconciles sessions that still need it. The module's rule is that provider
absence ("not found") is evidence only at the moment it is observed: a room that
is gone now may still materialize if a dispatch timed out, which is why a
"failed" session whose expiry is still in the future stays `pending`.

### Where it sits

Called by `routes/voice.py` on the end-session path and after a failed dispatch,
and by `scripts/reconcile_voice_sessions.py` through `reconcile`. It calls the
LiveKit control-plane API (`livekit.api`) and reads/updates `voice_sessions`. Not
on the turn path.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `cleanup_room` | Requires a terminal session, returns early if already marked, ends the read transaction, deletes the room under a 10 s total timeout, treats `not_found` as success, then marks the row completed once. | session, `VoiceSession`, `Settings`, keyword `now` -> `"already_complete" \| "complete" \| "pending"` | Non-terminal → `ValueError("SESSION_NOT_TERMINAL")`; missing LiveKit configuration → `ValueError("ROOM_CLEANUP_NOT_CONFIGURED")`; any provider/transport failure → logs a warning with the session id and `ROOM_CLEANUP_FAILED` and raises `ValueError("ROOM_CLEANUP_FAILED")`. A `failed` session whose `expires_at` is still in the future returns `pending` without marking. Marks with `UPDATE … WHERE room_cleanup_completed_at IS NULL`, so concurrent endings cannot overwrite the first timestamp. |
| `reconcile` | Selects terminal, un-cleaned sessions ordered by `expires_at, id`, commits, then either counts them as pending (dry run) or cleans each. | session, `Settings`, keyword `apply=False`, `limit=20` -> `{"selected", "completed", "pending", "errors", "dry_run"}` | `limit` outside 1..100 → `ValueError("INVALID_BATCH_LIMIT")`. Dry run is the default. Only `ended`/`failed` rows are selected, so active calls are never touched. A per-item `ValueError` rolls back and increments `errors`; a row that vanished or is no longer terminal is skipped after a commit. |

Constant: `CLEANUP_TIMEOUT_SECONDS = 10`, applied both as the `asyncio.timeout`
around the call and as the `ClientTimeout(total=…)` on the LiveKit API client.
Configuration read: `livekit_url`, `livekit_api_key`, `livekit_api_secret` (all
three or the call refuses).

### Invariants and gotchas

- The read transaction is committed *before* the network wait ("End read
  transactions before any network wait"), so the session row is not locked while
  the provider is slow.
- `TwirpError(code="not_found")` is treated as success; any other Twirp error and
  any other exception is `ROOM_CLEANUP_FAILED`, so a retry later is still
  possible. An authentication failure is therefore *not* mistaken for absence.
- The 10 s timeout is armed twice (Python-side and provider-side) so a hung
  provider is cancelled rather than parked.
- `cleanup_room` parses the stored `expires_at` with `datetime.fromisoformat`, so
  the column must hold a valid ISO timestamp.
- `reconcile` is safe to run repeatedly: already-marked sessions are not
  selected, and marking is conditional.

### Tests

`tests/test_session_lifecycle.py` (ending twice, provider failure retry,
`not_found` is success, auth failure is not absence, uncertain dispatch keeps
reconciling, dry-run/bounded batches skip active sessions, restart and expiry,
concurrent endings, transport errors, hung provider cancelled, missing
configuration, reconcile errors).

---

## `apps/api/app/services/intro.py` — one-time introduction mark

### Purpose

Persists the "introduction played to the end" acknowledgement. The worker's
`/internal/agent/intro-played` and the browser's
`/v1/voice/sessions/{id}/intro-complete` both report the same fact, and the first
report wins.

### Where it sits

Called by `routes/voice.py` (browser delivery) and `routes/worker.py` (worker
delivery). Reads and writes `user_settings`. Not on the turn path.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `mark_intro_seen` | Insert-ignores a `UserSetting` row for the owner, then sets `intro_seen_at` only while it is still NULL, then commits. | session, owner id -> `None` | Repeated or overlapping calls change nothing. The insert-ignore prevents an `IntegrityError` race between worker and browser; the conditional update makes the first timestamp win. The docstring notes it is not a user setting and never bumps `revision`. |

### Invariants and gotchas

- The write is idempotent by construction, not by checking first: two
  confirmations arriving together both succeed and only one timestamp is stored.
- It never touches the settings payload, so a later settings read sees the
  introduction mark without a revision change.

### Tests

`tests/test_intro_delivery.py`
(`test_mark_intro_seen_is_race_safe_without_a_settings_row`, worker and browser
delivery, and the `intro-complete` guards).

## `apps/api/app/services/onboarding.py` — first-run checklist

### Purpose

Stores the "Get started" checklist on the owner's `user_settings` row: ticked steps,
completion time and skip time. Like the introduction mark, it is not a setting and never
bumps `revision`.

### Where it sits

Called by `routes/onboarding.py`. Uses the pure rules in `domain/onboarding.py`
(`ticked`, `complete`). Reads `intro_seen_at` written by `services/intro.py`. Not on the
turn path.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `Onboarding` | Frozen state: `steps`, `done`, `skipped`, `intro_seen`. | — | — |
| `Onboarding.show` | True after the introduction, until every step is ticked or the user skips. | — | Derived, never stored. |
| `_state` | Builds `Onboarding` from a row; no row means nothing ticked and intro not seen. | row or `None` -> `Onboarding` | Steps are re-normalised through `ticked`, so stored junk is dropped. |
| `_row` | Insert-ignores the owner's row, then reads it `FOR UPDATE`. | session, owner id -> `UserSetting` | Same race-safe pattern as `mark_intro_seen`. |
| `read` | Reads the state without creating a row. | session, owner id -> `Onboarding` | No write. |
| `tick` | Adds one step in checklist order; the last step sets `onboarding_done_at` once. | session, owner id, step -> `Onboarding` | Commits. Repeats and late ticks change nothing. |
| `skip` | Sets `onboarding_skipped_at` once. | session, owner id -> `Onboarding` | Commits. Idempotent. |

### Tests

`tests/test_onboarding.py`.
