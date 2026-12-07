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

Cold. The proposal/confirm/undo/state/history routes were removed on 3 Dec; `main.py` registers `build_context_action_handlers` into
`app.state.action_handlers` for `SearchMemory`, `ProposeContextExclusion` and
`RestoreContextOperation`. `voice_exclusions` imports `undo_operation`,
`keyword_search`, `has_content_words`, `EXCLUDE` and `ContextOperationError`; the dependency points from voice to operations, not the
reverse.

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
| `keyword_search` | `memories`, `context_exclusions` (lineage subquery) | Newest 500 active, visible rows, then overlap scoring. |
| `recent_memories` | `memories`, `context_exclusions` | Newest 500, all scores zero. |
| `_undo_operation` | `session_gate`, `conversations`, `context_operations`, `context_exclusions`, `memories`, `context_revisions` | Deactivates rows; never deletes them. `memories` is read through `blocked_memory_ids` for the lineage-aware diff. |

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
| `_operation_key` | Namespaced operation idempotency key. | owner, conversation, kind, key -> hex | Scope is inside the digest, so keys cannot collide across owners or conversations. |
| `_replay` | Replays a stored outcome. | db, key, owner, conversation, request_hash -> dict or `None` | Cross-scope key raises 404 `OPERATION_NOT_FOUND`; a different request hash raises 409 `IDEMPOTENCY_KEY_REUSED`; marks the response `idempotent=True`. |

### Proposals

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `create_proposal` | Search-driven preview. | db, owner, conversation, query, keep, exclude, limit, secret, search -> proposal dict | 503 without a secret; re-applies owner/active/visible filters; writes no context state. |

### Confirm and its helpers

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|

### Undo and history

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_undo_operation` | Restores one exclude operation. | db, owner, conversation, operation_id, expected_revision, idempotency_key, commit -> dict | 404 `OPERATION_NOT_FOUND`; 409 `OPERATION_NOT_RESTORABLE`, `REVISION_CONFLICT`, `OPERATION_ALREADY_RESTORED`, `IDEMPOTENCY_KEY_REUSED`. The diff uses lineage-aware blocked ids. |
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

**Idempotency is derived and namespaced.** The key is stored uniquely on
`ContextOperation.idempotency_key`; the request hash covers the token and the
expected revision, so reusing a key for a different request is a typed 409.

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