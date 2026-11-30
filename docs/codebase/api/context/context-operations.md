# Context operations and action adapters

`context_operations` is the transactional shell for preview, confirm and undo of
conversation-scoped memory exclusions. It owns revision compare-and-set, signed
proposal verification, idempotency, the operation journal and the deterministic
keyword/recent memory reads used by previews and the recall tool. The pure token
and keep/budget rules live in `domain.context_operations`; this service performs
authorization and persistence.

`context_actions` adapts the same service to the UI/transcript action dispatcher
and never commits on its own.

## Where they sit

Cold. `routes/context.py` maps the proposal/confirm/undo/state/history routes to
`context_operations`; `main.py` registers `build_context_action_handlers` into
`app.state.action_handlers` for `SearchMemory`, `ProposeContextExclusion` and
`RestoreContextOperation`. `voice_exclusions` imports `confirm_proposal`,
`create_exclusion_proposal`, `undo_operation`, `keyword_search`,
`has_content_words`, `budget_removal_authorized`, `EXCLUDE` and
`ContextOperationError`; the dependency points from voice to operations, not the
reverse.

Callees: `domain.context_operations` (`MemoryCandidate`, `classify`,
`select_candidates`, `sign_proposal`, `verify_proposal`,
`budget_removal_authorized`, `keep_authorized`, `exclusion_diff`,
`restore_diff`), `services.authorization.owned_conversation`,
`services.memory_eligibility.blocked_memory_ids`, `services.memory_scope.visible_in`,
`services.memory_terms.STOPWORDS`/`REFERENTIAL`, and the `ContextExclusion`,
`ContextOperation`, `ContextRevision`, `Memory` and `SessionGate` models.

Tables read: `conversations`, `memories`, `context_exclusions`,
`context_operations`. Tables written: `session_gate` (the serializing marker
row), `conversations.revision` (incremented on the locked row),
`context_operations`, `context_revisions` and `context_exclusions`. A semantic
preview may reserve one embedding request through its injected adapter; that
touches provider budget, never context state.

## Walkthrough: preview, confirm, undo

**Preview (`create_proposal`).** Require a signing secret, load the owned
conversation, run `search` (default `keyword_search`), re-read the returned ids
from `memories` with owner/active/visibility filters, drop foreign rows, then
`select_candidates(candidates, keep, exclude)`. Sign a token containing
`{v, owner_id, conversation_id, revision, query, keep, exclude, excluded_ids,
kept_ids}` and return matches, preserved records, ambiguous records,
`requires_clarification` and a diff against the current revision. It writes no
context state.

**Exact-id preview (`create_exclusion_proposal`).** The same response shape
without a search: validate 1-20 non-empty string ids, load them by exact id
(active, owner, visible), require all of them, then
`select_candidates(candidates, keep=(), exclude=ids)`. Exact ids are the user's
exclusion authority, including for budget-classified rows. An optional
`expires_at` is signed as `exp`.

**Confirm (`confirm_proposal`).** Update the `session_gate` row first, lock the
conversation, verify the token signature/owner/conversation in
`_verified_payload`, normalise id sets with `_exclusion_ids`, derive
`request_hash = sha256("exclude", token, expected_revision)` and
`key = sha256("context-operation", owner, conversation, "exclude", idempotency_key)`,
and replay a stored response with `_replay`. Then `_validate_exclusion` checks
version, signed keep/exclude lists, revision, expiry, empty change and keep/exclude
overlap; `_authorize_exclusion_rows` re-authorizes every row from the database;
`_already_excluded_operation` replays an operation that excluded every requested
id. Otherwise the revision is bumped and one operation row, flush, one revision
row and one exclusion row per id are added. `_finish` flushes and commits, or
turns a unique conflict into a replay.

**Undo (`_undo_operation`).** Update the gate, lock the conversation, load the
original operation by id/owner/conversation (404 when absent), derive the
restore request hash and key, replay, require `command_type == EXCLUDE` and a
matching current revision with `revision_after` present, deactivate the active
exclusions (409 `OPERATION_ALREADY_RESTORED` when none), bump the revision,
recompute lineage with `blocked_memory_ids`, build `restore_diff`, insert the
restore operation and revision row, and flush/commit with the same replay on
conflict.

`undo_operation` is the transaction-owning wrapper; `undo_operation_in_transaction`
passes `commit=False` for the dispatcher.

## Constants

| Constant | Value | Meaning |
|---|---|---|
| `SCOPE` | `"conversation"` | Scope stored on each exclusion row. |
| `EXCLUDE` | `"exclude"` | Operation command type and request-hash namespace. |
| `RESTORE` | `"restore"` | Undo operation command type and request-hash namespace. |
| `PREVIEW_SEARCH_ROW_LIMIT` | 500 | Maximum rows the keyword and recent reads load before scoring. |
| `TOKEN` | regex | Decimal tokens, then alphanumerics including Arabic letters. |
| `_CONTRACTION_SUFFIX` | regex | Removes `'s`, `'t`, `'d`, `'m`, `'re`, `'ve`, `'ll`. |

## Database reads and writes

| Operation | Tables | Notes |
|---|---|---|
| `create_proposal` | `conversations`, `memories` | Owner/active/visible re-read rejects rows a search adapter should not return. |
| `create_exclusion_proposal` | `conversations`, `memories` | Exact ids only. |
| `keyword_search` | `memories`, `context_exclusions` (lineage subquery) | Newest 500 active, visible rows, then overlap scoring. |
| `recent_memories` | `memories`, `context_exclusions` | Newest 500, all scores zero. |
| `confirm_proposal` | `session_gate`, `conversations`, `memories`, `context_exclusions`, `context_operations`, `context_revisions` | One transaction; no provider call. |
| `_undo_operation` | `session_gate`, `conversations`, `context_operations`, `context_exclusions`, `memories`, `context_revisions` | Deactivates rows; never deletes them. `memories` is read through `blocked_memory_ids` for the lineage-aware diff. |
| `context_state` | `conversations`, `context_exclusions` | Active ids only, sorted. |
| `list_operations` | `conversations`, `context_operations` | Only `exclude` and `restore`; other command types are omitted. |

## Symbol table

### Errors and seam

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `ContextOperationError` | Typed service failure mapped to an API error code. | `(code, status=409)` -> exception | Carries `code` and `status`; routes map it with `_context_error`. |
| `MemorySearcher` | Protocol for an async search callable. | `(db, owner_id=, conversation_id=, query=, limit=)` -> sequence of `MemoryCandidate` | Default `keyword_search`; production injects the semantic adapter. |
| `MemorySearcher.__call__` | Protocol method. | as above | Structural typing only. |

### Tokens and search

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_tokens` | One tokenizer for the guard and the search. | text -> `set[str]` | Removes contraction suffixes, casefolds, drops `STOPWORDS`; keeps `3.5` as one token. |
| `query_tokens` | Content tokens a keyword search may match. | query -> `set[str]` | Removes `REFERENTIAL`; one-character tokens count only when the whole query is that character. |
| `has_content_words` | Whether a target names anything searchable. | text -> bool | Used by the hide path to refuse an empty topic before any search. |
| `keyword_search` | Deterministic lexical fallback. | db, owner, conversation, query, limit -> tuple of `MemoryCandidate` | No tokens returns `()`; reads at most 500 rows, scores overlap, sorts `(-score, id)`, drops blocked ids, truncates to `limit`. |
| `recent_memories` | Bounded "what do you remember" listing. | db, owner, conversation, limit -> tuple | Newest active visible rows, blocked ids dropped, scores zero; read-only by design. |

### Idempotency

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_digest` | SHA-256 of parts joined by `\x1f`. | parts -> hex | Used for hashes and keys. |
| `_already_excluded_operation` | Finds a prior operation that excluded every requested id. | db, owner, conversation, ids -> `ContextOperation \| None` | `None` for an empty set, a partial overlap or ids spread over several operations. |
| `_operation_key` | Namespaced operation idempotency key. | owner, conversation, kind, key -> hex | Scope is inside the digest, so keys cannot collide across owners or conversations. |
| `_replay` | Replays a stored outcome. | db, key, owner, conversation, request_hash -> dict or `None` | Cross-scope key raises 404 `OPERATION_NOT_FOUND`; a different request hash raises 409 `IDEMPOTENCY_KEY_REUSED`; marks the response `idempotent=True`. |

### Proposals

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `create_exclusion_proposal` | Exact-id preview with no search. | db, owner, conversation, memory_ids, secret, expires_at -> proposal dict | 503 without a secret; 422 for empty, over-20 or non-string ids; 404 when any id is not an active, owner-visible memory; signs ids plus revision, and `exp` when supplied. |
| `create_proposal` | Search-driven preview. | db, owner, conversation, query, keep, exclude, limit, secret, search -> proposal dict | 503 without a secret; re-applies owner/active/visible filters; writes no context state. |

### Confirm and its helpers

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `confirm_proposal` | Applies a signed proposal in one transaction. | db, owner, conversation, proposal, expected_revision, idempotency_key, secret, commit -> dict | 400 `PROPOSAL_INVALID`; 409 `REVISION_CONFLICT`, `NO_CONTEXT_CHANGE`, `PROPOSAL_EXPIRED`, `IDEMPOTENCY_KEY_REUSED`; 404 `OPERATION_NOT_FOUND`. A double click replays the prior operation. |
| `_verified_payload` | Verifies the HMAC token and its scope. | proposal, secret, owner, conversation -> payload | `ValueError` becomes 400 `PROPOSAL_INVALID`; wrong owner or conversation becomes 404 `PROPOSAL_INVALID`. |
| `_exclusion_ids` | Normalises signed id sets. | payload -> `(excluded_ids, kept_ids)` | Coerces to `str`, returns frozensets. |
| `_validate_exclusion` | Revision, expiry and authority-shape checks. | payload, expected_revision, conversation, ids -> `(keep_values, exclude_values)` | Version must be 1; keep and exclude must be string lists; revision must match both the token and the locked row; a numeric past `exp` is 409 `PROPOSAL_EXPIRED`; empty exclusion is 409 `NO_CONTEXT_CHANGE`; an id in both sets is 400. |
| `_authorize_exclusion_rows` | Re-authorizes every id from the database. | db, owner, conversation, excluded_ids, kept_ids, keep, exclude -> `None` | Kept rows must all exist (400); excluded rows must all exist, be active and be visible (409); a kept or keep-authorized row is 400; a budget row needs exact id or exact normalised content. |
| `_finish` | Flushes/commits and replays on a unique conflict. | db, commit, key, owner, conversation, request_hash, response -> dict | With `commit=False` it re-raises `IntegrityError`; with commit it rolls back and replays. |

### Undo and history

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_undo_operation` | Restores one exclude operation. | db, owner, conversation, operation_id, expected_revision, idempotency_key, commit -> dict | 404 `OPERATION_NOT_FOUND`; 409 `OPERATION_NOT_RESTORABLE`, `REVISION_CONFLICT`, `OPERATION_ALREADY_RESTORED`, `IDEMPOTENCY_KEY_REUSED`. The diff uses lineage-aware blocked ids. |
| `list_operations` | Public operation history. | db, owner, conversation -> `{conversation_id, revision, operations[]}` | Filters `command_type IN (exclude, restore)`, newest first; every other command type (`DispatchAction` dispatcher bookkeeping, voice `memory_hide`/`memory_unhide`, `memory_auto_save`) is omitted. |
| `context_state` | Current exclusion state. | db, owner, conversation -> `{conversation_id, revision, excluded_ids}` | Active exclusions only, sorted set. |
| `undo_operation` | Public transaction-owning undo. | db, owner, conversation, operation_id, expected_revision, idempotency_key -> dict | Delegates with `commit=True`. |
| `undo_operation_in_transaction` | Dispatcher core. | same inputs -> dict | Delegates with `commit=False`; the caller owns commit and rollback. |

## Action adapters

`build_context_action_handlers(*, secret, search=keyword_search)` closes over the
signing secret and search adapter and returns three handlers. The dispatcher
calls a handler's optional `.prepare` first, persists the prepared payload on its
own `ContextOperation` row with a lease, then calls the handler with
`db=EffectSession`; the dispatcher commits exactly once.

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `build_context_action_handlers` | Builds the handler map bound to the secret and search adapter. | `secret`, `search` -> `{"SearchMemory": ..., "ProposeContextExclusion": ..., "RestoreContextOperation": ...}` | Search and propose share `search_memory`; restore uses the non-committing undo. |
| `prepare_search` (nested) | Read-only preview hook. | db, owner, conversation, request_id, expected_revision, action -> prepared dict | Calls `create_proposal` with the action's query, keep, exclude and limit; does not commit. |
| `search_memory` (nested) | Confirms the prepared result still matches the revision. | ..., prepared -> prepared | Missing or deleted conversation is 404 `CONVERSATION_NOT_FOUND`; a revision differing from either the prepared revision or `expected_revision` is 409 `REVISION_CONFLICT`; attaches `.prepare = prepare_search`. |
| `restore_operation` (nested) | Undo through the dispatcher. | ..., action -> undo result | Calls `undo_operation_in_transaction` with `idempotency_key=request_id`; the comment says undo is revision-guarded and the request id supplies durable idempotency. |

## Invariants and gotchas

**Preview never mutates context.** The module docstring: "Preview writes no
memory, exclusion, operation or revision rows: it signs an opaque proposal token
containing the exact candidate ids and the conversation revision." A
semantic preview can reserve one embedding request, which is a provider-cost
boundary, not context state.

**The signed token is the only authority.** The docstring: "Confirmation trusts
only the signed token. Ids supplied by a client are never read, and every id is
re-authorized against the owner's active memories before the single transaction
commits."

**Revision is the compare-and-set.** Confirm checks the token revision against
`expected_revision` and the locked conversation row. Undo compares only the
locked conversation revision with `expected_revision`, and requires the
original operation to have a `revision_after` value (a non-`exclude` row is
`OPERATION_NOT_RESTORABLE` first). It never compares `expected_revision` with
`revision_after`; a revision mismatch or a missing `revision_after` is 409
`REVISION_CONFLICT`. Concurrent confirms with the same key replay; different
keys let one win and one conflict (`tests/test_context_transaction_fixes.py`).

**Idempotency is derived and namespaced.** The key is stored uniquely on
`ContextOperation.idempotency_key`; the request hash covers the token and the
expected revision, so reusing a key for a different request is a typed 409.

**A repeated confirm must not duplicate rows.** The code comment before
`_already_excluded_operation`: "the table has no unique constraint (undo
reactivates rather than deletes), so a double click would otherwise leave an
active duplicate that a single Undo cannot clear." The second call replays the
operation that actually exists.

**Authorization is re-derived, not trusted from the token.** Keep authority uses
`keep_authorized`; budget removal uses `budget_removal_authorized`, which accepts
only an exact id or exact normalised full content. The comment in
`_authorize_exclusion_rows`: "a signed token cannot remove a budget record
without exact id/full-content authority." Pinned by
`test_confirmation_reauthorizes_signed_budget_authority`,
`test_confirmation_rejects_a_keep_term_on_a_uuid_record`,
`test_signed_proposals_reject_tampering_and_smuggling` and
`test_budget_topic_substring_never_authorizes_endpoint_exclusion`.

**Losing the keep list fails closed.** `_validate_exclusion` rejects a payload
whose `keep` or `exclude` is not a string list. The inline comments explain that
a signed proposal must carry the keep authority used at preview time, and that
losing explicit budget authority fails closed.

**Ordering matters for PostgreSQL.** The code flushes the operation before
adding the revision and exclusion rows, with the comment "Flush the operation
first so PostgreSQL satisfies the exclusion FK order." Undo inserts its
operation and revision rows after deactivating exclusions.

**The undo diff is lineage-aware.** The comment before `blocked_memory_ids`:
"raw exclusion rows miss correction lineage, so a superseded descendant of a
still-excluded fact would be reported as restored while the next compiled
request keeps omitting it."
`test_undo_does_not_claim_a_lineage_excluded_descendant_is_eligible` pins it.

**No secret, no change.** Both preview builders and confirm return 503
`CONTEXT_PROPOSALS_NOT_CONFIGURED` without a secret and write nothing
(`test_no_signing_key_fails_closed_without_mutating`).

**Errors are typed.** `ContextOperationError` is the service's only error type;
`routes/context.py` maps it, and the dispatcher and voice paths catch it.

**Search is capped before scoring.** `keyword_search` loads at most
`PREVIEW_SEARCH_ROW_LIMIT` rows; the uncapped index used by the hide preview is
`search_all_memories` in the memory area, so an older match beyond the row
window can still be hidden
(`test_keyword_search_applies_sql_row_cap_before_scoring`,
`test_oldest_match_beyond_the_old_500_row_window_is_found_and_hidden`).

**The dispatcher owns the commit.** `context_actions` passes `commit=False` for
undo. `EffectSession.commit` raises 503 `ACTION_TRANSACTION_OWNED` if a handler
tries to commit.

## Tests

- `tests/test_context_workflow.py`, `tests/test_context_transaction_fixes.py` —
  preview/confirm/undo, concurrent confirmations, replay and revision
  conflicts.
- `tests/test_context_exclusion_policy.py`, `tests/test_context_retrieval_policy.py` —
  end-to-end exclusion and visibility behaviour.
- `tests/test_context_provider_budget.py` — preview embedding reservation.
- `tests/test_operation_history.py` — the operation list omits dispatcher claims.
- `tests/test_context_bounded_retrieval.py` — keyword row caps.
- `tests/test_memory_scope_api.py`, `tests/test_memory_visibility.py` — scope and
  status filters.
- `tests/test_secret_comparison.py` — token comparison.
- `tests/test_action_transactions.py`, `tests/test_action_leases.py`,
  `tests/test_action_leases_postgres.py`, `tests/test_action_extraction.py` —
  dispatcher leases, the single commit and handler extraction.
- `tests/test_context.py` and the other `tests/test_context_*.py` route tests
  pin the HTTP mapping; [`../routes/context-routes.md`](../routes/context-routes.md)
  lists the wire models.
