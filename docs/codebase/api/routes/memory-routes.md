# Memory routes

Twelve HTTP routes let the browser and the account owner read, write, correct,
hide, erase and consent to memories, plus the undo endpoint for changes saved
without asking. They are the UI/HTTP counterpart of the worker's memory tools and
of the confirmation routes in [`worker-routes.md`](worker-routes.md); the memory
model itself is described in [`../memory/README.md`](../memory/README.md).

Source: [`apps/api/app/routes/memory.py`](../../../../apps/api/app/routes/memory.py).
Unlike the other route files this one exports `APIRouter` factories —
`memory_router`, `memory_proposal_router`, `memory_proposal_card_router` and
`changes_router` — included without a prefix by `create_app`.

## Where it sits

All routes use the shared `identity` and `database` dependencies and are behind
the `/v1/` middleware gates when those are enabled. Every conversation-scoped
call re-checks ownership (`owned_conversation`, 404 `CONVERSATION_NOT_FOUND`).
Writes go through `MemoryService`; visibility transitions through
`services.memory_visibility`; proposal decisions through
`services.memory_capture`; undo through `services.memory_auto`.

Tables touched overall: `memories`, `memory_terms`, `memory_write_requests`,
`memory_capture_decisions`, `context_exclusions`, `context_operations`,
`development_budgets`, `turns`, `conversations`.

## Explorer

### `GET /v1/memories` — `list_memories` (response `MemoryList`)

Query parameters: `conversation_id` (1–100, optional), `limit` 1–100 default 50,
`offset` ≥0, `status` `active|hidden|superseded`, `scope`
`global|conversation`.

`MemoryService.list_memories` is owner-scoped and never returns
`status="deleted"`. It orders by `updated_at DESC, id DESC` and fetches
`limit + 1` rows to fill `has_more`/`next_offset`. With a `conversation_id` it
first verifies ownership (404 `CONVERSATION_NOT_FOUND`) and then annotates each
row with three different facts, which the model documents deliberately:

- `excluded_in_conversation` — an active exclusion in that chat;
- `candidate_eligible` — active and not blocked by exclusion lineage;
- `included_in_conversation` — membership in the compiler's bounded candidate
  set. This is still **not** a promise of prompt inclusion (history and tool
  budgets can trim it), so the UI treats it as candidacy.

Each item is a `MemoryListItem`:
`id, content, kind, version, status, scope, source_conversation_id,
source_turn_id, supersedes_id, created_at, updated_at` plus the three optional
booleans above. The page is `items, total, next_offset` (`MemoryList`).

Invalid query bounds or an unknown `status`/`scope` value is rejected by
FastAPI's `Query`/`Literal` validation with the standard 422 body before the
handler runs. The service's own `INVALID_MEMORY_QUERY` guard in
`MemoryService.list_memories` is meant for non-HTTP callers; the route's
validation rejects the same values first, so it is not reachable from this
path. Cold (UI).

### `POST /v1/memories/search` — `search` (response `tuple[MemoryResult, ...]`)

Request `MemoryQuery`: `conversation_id`, `query` 1–4000, `limit` 1–20 default 5.

`MemoryService.search_memories` checks ownership, embeds the query (reserving
budget) and ranks active, visible, non-blocked memories that have embeddings.
PostgreSQL orders by `pgvector` distance; SQLite ranks a bounded candidate set
in Python. Errors: 404 conversation, 422 `INVALID_MEMORY_QUERY`, 429, and the
embedding 503 codes. **Not idempotent and can spend budget.**

## Visibility

### `POST /v1/memories/{memory_id}/hide` and `/unhide` — `hide`, `unhide`

Response model `MemoryVisibility`: `{"id","status","changed"}`. Both go through
the local `_visibility` helper, which runs the service call and **commits**.
`hide_memory`/`unhide_memory` ([`apps/api/app/services/memory_visibility.py`](../../../../apps/api/app/services/memory_visibility.py))
perform a conditional `active ↔ hidden` update: the same target state returns
`changed=false`, a deleted row is 409 `MEMORY_DELETED`, any other state 409
`MEMORY_NOT_AVAILABLE`, and an unknown/foreign id 404 `MEMORY_NOT_FOUND`.

### `DELETE /v1/memories/{memory_id}` — `delete` (response `MemoryVisibility`)

`delete_memory` takes the per-owner lock, tombstones the row (`status="deleted"`,
blank content/subject/embedding) and scrubs every stored copy: `memory_terms`,
`memory_write_requests`, proposals/decisions, `turns`, `context_snapshots`,
`tool_calls` and `context_operations`. An already-deleted row returns
`changed=false` rather than an error, so a retry is safe; the 409 codes belong to
the hide/unhide transition, not this route.

## Proposals

Two generations of the proposal API coexist. Both read the same pending row with
`pending_proposal`, which looks for the newest unexpired
`memory_write_requests.state="proposed"` row, verifies its signed token, and
skips invalid/expired tokens (returning "nothing pending" rather than an error).

### `GET /v1/conversations/{conversation_id}/memory/proposal` — `get_current_memory_proposal`

The card variant. Response `CurrentMemoryProposal`:
`{"proposal": MemoryProposalArm|null}` with `MemoryProposalArm` =
`{confirmation_id, text, kind: "save"|"replace", created_at}`. It never returns
the signed token or the request key; the browser only needs the id to decide.

### `POST /v1/conversations/{conversation_id}/memory/proposal/decision` — `decide_current_memory_proposal`

Request `MemoryProposalChoice`: `confirmation_id` 1–100, `decision`
`confirm|decline`. Calls `decide_pending_proposal`: a decline returns
`{"decided":"declined"}`, a confirm saves or replaces and returns the status,
memory and flags. An already-saved confirmation replays its stored outcome; any
other id that is no longer pending is 409 `MEMORY_PROPOSAL_NOT_FOUND` (this
route re-reads the pending set, so it uses 409 where the id-based route uses
404 for an unknown id). Response `MemoryProposalOutcome` is serialized with
`response_model_exclude_none=True`, so only the fields that apply are sent.

## Undo

### `POST /v1/changes/{change_id}/undo` — `undo` (response `ChangeUndone`)

Undo one auto-saved change by id. Response
`{"id","kind","label","undoable","memory_id","changed"}`. `undo_change`
([`apps/api/app/services/memory_auto.py`](../../../../apps/api/app/services/memory_auto.py))
replays the recorded outcome for a repeated undo; if the memory has changed since
the auto-save it raises `ChangeConflict` → 409 `CHANGE_SUPERSEDED`; an unknown
change is 404 `CHANGE_NOT_FOUND`. Tables: the auto journal in
`context_operations`, `memories`.

## Invariants and gotchas

- **Two proposal APIs, one state.** The id-based routes and the card routes read
  and resolve the same `memory_write_requests` row; both refuse when capture is
  not configured.
- **No signed token crosses to the browser.** The id-based GET returns only
  `{id, fact, expires_at, replaces}`; the decision route reloads the signed
  token from the `memory_write_requests` row. The card response is likewise
  token-free.
- **Visibility is a committed transition**, so `_visibility` commits even when
  `changed=false`.
- **Delete is an idempotent tombstone plus a scrub**, not a row removal; every
  surface that might have copied the text is rewritten.
- **Create and correct are idempotent writes.** Both require an
  `idempotency_key`, claim it in `memory_write_requests` and replay the stored
  result; a reused key with a different body is 409 `IDEMPOTENCY_CONFLICT`.
  **Only search has no key and is not idempotent.** All three can spend
  embedding budget.
- **List is careful about wording.** `candidate_eligible` and
  `included_in_conversation` are different stages; neither means "sent to the
  model".

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `memory_router` | explorer/visibility routes | database, identity, embedder → `APIRouter` with list/create/correct/search/hide/unhide/delete |
| `memory_proposal_router` | id-based proposal routes | database, identity, embedder, secret → `APIRouter` with the two proposal paths; the GET returns no token |
| `memory_proposal_card_router` | card proposal routes | same → `APIRouter` with the card paths, which (like every browser touchpoint) carry no token |
| `changes_router` | undo route | database, identity → `APIRouter` with `POST /v1/changes/{id}/undo` |
| `MemoryWrite`, `MemoryCorrection`, `MemoryQuery` | write/search bodies | content/idempotency/version fields → validated models |
| `MemoryListItem`, `MemoryList` | explorer rows and page | row fields + three visibility flags → response models |
| `MemoryVisibility` | hide/unhide/delete result | id, status, changed |
| `ChangeUndone` | undo result | id, kind, label, undoable, memory id, changed |
| `PendingMemoryProposal`, `MemoryProposalPending`, `MemoryProposalReplacement` | id-based pending response | proposal id/fact/expiry/replacement |
| `MemoryProposalDecision`, `MemoryProposalDecisionResult` | id-based decision | decision + targets → status/memory/flags |
| `MemoryProposalArm`, `CurrentMemoryProposal`, `MemoryProposalChoice`, `MemoryProposalOutcome` | card response and decision | confirmation id, text, kind → confirm/decline outcome |

## Tests

`tests/test_memory_routes.py`, `tests/test_memory_visibility.py`,
`tests/test_memory_scope_api.py`, `tests/test_memory_proposal_api.py`,
`tests/test_memory_auto.py`, `tests/test_memory_capture.py`,
`tests/test_forget_leak.py`, `tests/test_memory_changes.py`.
