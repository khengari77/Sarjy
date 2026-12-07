# Context routes

Two read-only routes expose what the conversation compiler sends: one turn's
actual receipt and the full block inventory. The exclusion preview, confirm,
undo, state and history routes were removed on 3 Dec (nothing called them);
stored exclusions still filter context and are restored by voice. They are UI-facing (cold)
except for the semantic search they trigger, which can spend embedding budget.

Source: [`apps/api/app/routes/context.py`](../../../../apps/api/app/routes/context.py),
registered by `register_context_routes` (split to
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
| `_context_error` | service error adapter | `ContextOperationError` → `HTTPException` |
| `ContextProposalInput`, `ContextExclusionProposalInput`, `ContextConfirmInput`, `ContextUndoInput` | request bodies | user input → validated models |
| `ContextDiff`, `ContextMatch`, `ContextPreserved`, `ContextAmbiguity`, `ContextProposal` | preview response | classification + signed token → proposal payload |
| `ContextConfirmation`, `ContextUndoResult` | commit response | operation outcome + diff |
| `ContextOperationItem`, `ContextOperationList` | history response | stored operations |
| `ContextState` | current exclusion state | conversation, revision, ids |
| `ContextBlock`, `ContextBlockCounts`, `ContextBlocks` | block inventory | classified blocks + counts + paging |
| `TurnContextIncluded`, `TurnContextExcluded`, `TurnContextBudget`, `TurnContextDiff`, `TurnContextReceipt` | one-turn receipt | snapshot + live policy → redacted receipt |

## Tests