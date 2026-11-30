# Context routes

Eight routes expose what the conversation compiler would send: the current
exclusion state, two exclusion previews (the search-driven
`/context/proposals` and the exact-id `/context/exclusions`), the commit of a
signed proposal, the operation history, an undo, and two read-only views (one
turn's actual receipt and the full block inventory). They are UI-facing (cold)
except for the semantic search they trigger, which can spend embedding budget.

Source: [`apps/api/app/routes/context.py`](../../../../apps/api/app/routes/context.py),
registered by `register_context_routes` and `register_exclusion_routes` (split to
keep each registration function small). All handlers use `identity` and
`database`, and every service call re-checks conversation ownership (404
`CONVERSATION_NOT_FOUND`). `_context_error` maps a `ContextOperationError` to
`HTTPException(exc.status, detail={"code": exc.code})`.

## Where it sits

The routes are thin wrappers over
[`apps/api/app/services/context_operations.py`](../../../../apps/api/app/services/context_operations.py)
for read/propose/confirm/undo,
[`apps/api/app/services/turn_context_receipt.py`](../../../../apps/api/app/services/turn_context_receipt.py)
for one turn, and
[`apps/api/app/services/context_blocks.py`](../../../../apps/api/app/services/context_blocks.py)
for the block inventory. The same exclusion rows and revision counter govern the
prompt that `/internal/agent/turn/start` freezes (see
[`worker-routes.md`](worker-routes.md)).

Tables: `conversations`, `context_exclusions`, `context_revisions`,
`context_operations`, `session_gate`, plus `memories` and `development_budgets`
when a proposal runs semantic search, and `turns`/`tool_calls` when a receipt or
block list re-reads the context inputs.

## Models

Input models (all `extra="forbid"`):

| Model | Fields |
|---|---|
| `ContextProposalInput` | `query` 1–200, `keep` tuple, `exclude` tuple, `limit` 1–20 default 20 |
| `ContextExclusionProposalInput` | `memory_ids` 1–20 |
| `ContextConfirmInput` | `proposal` 1–20000, `expected_revision` ≥0, `idempotency_key` 1–100 |
| `ContextUndoInput` | `operation_id` 1–36, `expected_revision` ≥0, `idempotency_key` 1–100 |

Response helpers:

| Model | Fields |
|---|---|
| `ContextDiff` | `added`, `removed`, `kept`, `revision_before`, `revision_after` |
| `ContextMatch` | `id`, `content`, `source_turn_id`, `score`, `kind` |
| `ContextPreserved` | `id`, `content`, `reason` |
| `ContextAmbiguity` | `id`, `content`, `reason` |
| `ContextProposal` | `conversation_id`, `query`, `revision`, signed `proposal`, `matches`, `preserved`, `ambiguous`, `requires_clarification`, `diff` |
| `ContextConfirmation` | `operation_id`, `status`, `idempotent`, `excluded_ids`, `kept_ids`, `revision_before`, `revision_after`, `diff` |
| `ContextUndoResult` | `operation_id`, `restored_operation_id`, `status`, `idempotent`, `restored_ids`, revisions, `diff` |
| `ContextOperationItem` | `id`, `command_type`, `outcome`, optional revisions, `idempotency_key`, `created_at`, `diff` |
| `ContextOperationList` | `conversation_id`, `revision`, `operations` |
| `ContextState` | `conversation_id`, `revision`, `excluded_ids` |
| `ContextBlock` | `id`, `kind`, `role`, `text`, `truncated`, `estimated_tokens`, `state`, `reason` |
| `ContextBlockCounts` | `included`, `excluded`, `blocked`, `outside_window`, `not_sent`, `total` |
| `ContextBlocks` | conversation, revision, `token_estimate_method`, `included_tokens_estimate`, counts, paging, `blocks` |
| `TurnContextIncluded` | `id`, `kind` (`memory`/`tool`/`history`), `text`, `trust` (`data`/`conversation`), `withheld` |
| `TurnContextExcluded` | `id`, `reason` (`hidden`, `excluded_in_conversation`, `deleted`, `derived`, `source_of_blocked_memory`, `restates_forgotten_fact`) |
| `TurnContextBudget` | `used_chars`, `limit_chars` |
| `TurnContextDiff` | `added`, `removed` |
| `TurnContextReceipt` | `turn_id`, `revision`, `prompt_sha256`, `history_count`, `included`, `excluded`, `budget`, `previous_turn_id`, `diff` |

`TurnContextReceipt.prompt_sha256` is documented on the model itself as the
digest of the receipt's own content, **not** of the compiled prompt.

## Inspection

### `GET /v1/conversations/{conversation_id}/context` — `get_context`

`context_state` returns `{"conversation_id","revision","excluded_ids"}` with the
ids sorted. Tables: `conversations`, `context_exclusions`. Cold.

### `GET /v1/conversations/{conversation_id}/context/operations` — `get_context_operations`

`list_operations` returns only `command_type in ("exclude","restore")`, newest
first, each as a `ContextOperationItem` with its recorded `diff`. Cold.

## Proposing and committing

### `POST /v1/conversations/{conversation_id}/context/proposals` — `propose_context`

Search-driven preview. The route passes the app's `semantic_search` adapter
(built in `main.py` over `MemoryService.search_memories`, mapping
`DAILY_BUDGET_EXHAUSTED` to 429 and other `ValueError`s to 422).
`create_proposal` verifies ownership, retrieves candidate memories (which may
reserve one embedding request), classifies them into `matches`, `preserved` and
`ambiguous`, and signs a proposal token with the owner, conversation and
revision. The token carries no expiry: `create_proposal` has no expiry input and
the route passes none. **It writes no context state** — the preview cannot hide
anything. A missing signing secret is 503 `CONTEXT_PROPOSALS_NOT_CONFIGURED`.

Every call can spend an embedding request, so the preview has no idempotency and
may return 429. Cold (UI).

### `POST /v1/conversations/{conversation_id}/context/confirm` — `confirm_context`

`confirm_proposal` applies a signed proposal:

1. `session_gate` serializes the write; the conversation row is locked.
2. The token's signature, owner and conversation are verified.
3. The derived idempotency key is looked up; a committed operation with the same
   request hash replays its stored response.
4. Revision, expiry (checked only when the token carries `exp`) and the signed
   exclusion authority are validated and re-authorized.
5. A proposal whose ids are already excluded replays its operation marked
   `idempotent=true`.
6. Otherwise the conversation `revision` is bumped, and one
   `context_operations`, one `context_revisions` and one `context_exclusions`
   row per excluded id are written.

Expiry is optional: neither HTTP preview route signs an `exp`, so it is only
enforced for a token that carries one (the voice path's exact-id proposal);
otherwise the revision compare-and-set is the staleness guard.

Idempotency: the key is derived from `(owner, conversation, "exclude",
idempotency_key)` and stored uniquely in `context_operations.idempotency_key`.
The same request hash replays; a different hash is 409 `IDEMPOTENCY_KEY_REUSED`.
Other errors: 400 `PROPOSAL_INVALID`, 409 `REVISION_CONFLICT`,
`NO_CONTEXT_CHANGE`, 422 body, 503 missing secret, 404 unknown conversation.

### `POST /v1/conversations/{conversation_id}/context/undo` — `undo_context`

`undo_operation` restores a restorable exclude operation: it deactivates the
operation's exclusions, writes a matching restore operation and revision, and
returns the restored ids plus the diff. Errors: 404 `OPERATION_NOT_FOUND`, 409
`OPERATION_NOT_RESTORABLE`, `REVISION_CONFLICT`, `OPERATION_ALREADY_RESTORED`,
and the idempotency conflict. The restore key is derived the same way with the
kind `"restore"`, so a repeated undo returns the recorded outcome.

### `POST /v1/conversations/{conversation_id}/context/exclusions` — `propose_exclusion`

Exact-id preview for the memory explorer. `create_exclusion_proposal` requires
every id to be an active, owner-visible memory (404 `MEMORY_NOT_FOUND`
otherwise), performs **no search and no write**, and signs the ids plus the
current revision. This route passes no `expires_at`, so its token has no
deadline; the voice path calls the same service with one. The body is a
`ContextProposal` with `query=""` and score-0 matches; 422
`INVALID_MEMORY_SELECTION` for a bad selection, 503 when the secret is missing.
Registered by `register_exclusion_routes`.

## Receipts and blocks

### `GET /v1/conversations/{conversation_id}/turns/{turn_id}/context` — `get_turn_context`

`get_turn_context_receipt` verifies ownership, finds the turn (404
`TURN_NOT_FOUND`), uses its own snapshot or the preceding user snapshot (404
`TURN_HAS_NO_CONTEXT`), then re-evaluates the **live** policy and redacts
forgotten, deleted or derived records: a withheld record keeps its id and
`withheld=true` but loses its text, and an excluded record carries one of the
reasons above. The response is a `TurnContextReceipt`. This route has no
`ContextOperationError` wrapper in the handler; the service raises the coded
`HTTPException` directly (404 `TURN_NOT_FOUND` or `TURN_HAS_NO_CONTEXT`).

### `GET /v1/conversations/{conversation_id}/context/blocks` — `get_context_blocks`

Query `limit` 1–100 (default 50, from `context_blocks.DEFAULT_LIMIT`) and
`offset` ≥0. `list_context_blocks` re-reads the context inputs, compiles a
placeholder turn, classifies every block as
`included|excluded|blocked|outside_window|not_sent`, estimates tokens as
`characters / 4` (reported as `token_estimate_method`) and pages the list. The
response is `ContextBlocks` with per-state counts and `has_more`.

## Invariants and gotchas

- **Preview and commit are separate.** Both proposal routes sign a token and
  write nothing; only `/confirm` mutates.
- **Revision is the compare-and-set.** A stale `expected_revision` is 409
  `REVISION_CONFLICT`; the compiler freezes the revision it used, so a receipt
  can explain what a turn saw.
- **Idempotency keys are derived, not stored verbatim**, and shared with the
  spoken command path, so a UI confirm and a voice command cannot both apply the
  same exclusion.
- **Receipts are re-evaluated at read time.** A memory hidden or deleted after
  the turn is withheld in the receipt even though the prompt contained it.
- **The block list is an estimate**, not a tokenizer reading; the method string
  says so.
- **Proposals may spend budget** through the semantic search adapter; the
  exclusion-only preview never searches.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_context_routes` | inspection/proposal/confirm/undo | app, config, db, identity, semantic search → registers five handlers |
| `register_exclusion_routes` | exact-id preview, receipt, blocks | app, config, db, identity → registers three handlers |
| `_context_error` | service error adapter | `ContextOperationError` → `HTTPException` |
| `ContextProposalInput`, `ContextExclusionProposalInput`, `ContextConfirmInput`, `ContextUndoInput` | request bodies | user input → validated models |
| `ContextDiff`, `ContextMatch`, `ContextPreserved`, `ContextAmbiguity`, `ContextProposal` | preview response | classification + signed token → proposal payload |
| `ContextConfirmation`, `ContextUndoResult` | commit response | operation outcome + diff |
| `ContextOperationItem`, `ContextOperationList` | history response | stored operations |
| `ContextState` | current exclusion state | conversation, revision, ids |
| `ContextBlock`, `ContextBlockCounts`, `ContextBlocks` | block inventory | classified blocks + counts + paging |
| `TurnContextIncluded`, `TurnContextExcluded`, `TurnContextBudget`, `TurnContextDiff`, `TurnContextReceipt` | one-turn receipt | snapshot + live policy → redacted receipt |

## Tests

`tests/test_context_workflow.py`, `tests/test_context_blocks.py`,
`tests/test_turn_context_receipt.py`, `tests/test_context_transaction_fixes.py`,
`tests/test_context_exclusion_policy.py`,
`tests/test_voice_memory_exclusion.py`, `tests/test_forget_leak.py`,
`tests/test_turn_start_statements.py` (seeded revision parity).
