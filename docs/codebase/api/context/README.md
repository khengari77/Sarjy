# API context area

The context services decide what a turn is allowed to remember. They read the
stored conversation, apply conversation-scoped exclusions and memory lineage,
and hand the compiler a permission-filtered set of history turns, memories,
tool results and retraction reminders. They also implement the consent-first
paths that create those exclusions (UI preview/confirm/undo and spoken
hide/restore), plus two read-only projections: an inventory of every block the
compiler considered and a receipt for one stored turn.

## Hot-path verdict

| Module | On the path to the first audio of a voice turn? | Why |
|---|---|---|
| [`context_assembly.py`](../../../../apps/api/app/services/context_assembly.py) | Yes, hot | `routes/worker.py::turn_start` calls `read_context_inputs(..., combined_read=True)` and then `compile_turn_context` before the provider request. Every turn start, including a call's first turn, passes through it. |
| [`voice_exclusions.py`](../../../../apps/api/app/services/voice_exclusions.py) | Partly | `services/commands.py::handle_finalized_utterance` calls `discard_pending` for every finalized utterance that is not itself a memory confirmation or mutation, so the disarm runs on the reply path of an ordinary turn. `discard_pending` issues one `SELECT` and commits only when a proposal was armed. The state-changing functions run only for a memory command. |
| [`turn_context_receipt.py`](../../../../apps/api/app/services/turn_context_receipt.py) | No, cold | Only `GET /v1/conversations/{id}/turns/{turn_id}/context`. |
| [`context_blocks.py`](../../../../apps/api/app/services/context_blocks.py) | No, cold | Only `GET /v1/conversations/{id}/context/blocks`. |
| [`context_operations.py`](../../../../apps/api/app/services/context_operations.py) | No, cold | Proposal/confirm/undo routes, the exact-id exclusion route and the UI action handlers. |
| [`context_actions.py`](../../../../apps/api/app/services/context_actions.py) | No, cold | Adapters registered into `app.state.action_handlers` for `SearchMemory`, `ProposeContextExclusion` and `RestoreContextOperation`. |

`apps/api/app/routes/worker.py`, `domain/context.py` and the HTTP surface are
documented in their own areas; this area explains how the services drive them.
The route models are in [`../routes/context-routes.md`](../routes/context-routes.md)
and the turn-start route is in [`../routes/worker-routes.md`](../routes/worker-routes.md).

## Files in this area

| Source | Documented in | Role |
|---|---|---|
| [`apps/api/app/services/context_assembly.py`](../../../../apps/api/app/services/context_assembly.py) | [`context-assembly.md`](context-assembly.md) | Authoritative reader: history window, permission-split memories, tool results, dependency closure, blocking fixpoint. Hot. |
| [`apps/api/app/domain/app_state.py`](../../../../apps/api/app/domain/app_state.py), [`apps/api/app/services/app_state.py`](../../../../apps/api/app/services/app_state.py) | [`app-state.md`](app-state.md) | The app-state block: validated server and browser state rendered as one trusted message right before the latest user message, mirrored by the worker's prediction. Hot. |
| [`apps/api/app/services/context_operations.py`](../../../../apps/api/app/services/context_operations.py) | [`context-operations.md`](context-operations.md) | Transactional preview/confirm/undo for conversation exclusions, keyword search, operation journal. |
| [`apps/api/app/services/context_actions.py`](../../../../apps/api/app/services/context_actions.py) | [`context-operations.md`](context-operations.md) | Dispatcher adapters for the UI and transcript actions. |
| [`apps/api/app/services/context_blocks.py`](../../../../apps/api/app/services/context_blocks.py) | [`context-blocks-and-receipts.md`](context-blocks-and-receipts.md) | Read-only block inventory with states, paging and token estimates. |
| [`apps/api/app/services/turn_context_receipt.py`](../../../../apps/api/app/services/turn_context_receipt.py) | [`context-blocks-and-receipts.md`](context-blocks-and-receipts.md) | Read-only, redacted projection of one turn's stored snapshot. |
| [`apps/api/app/services/voice_exclusions.py`](../../../../apps/api/app/services/voice_exclusions.py) | [`voice-exclusions.md`](voice-exclusions.md) | Spoken and tool-driven hide/restore with signed proposals, pending rows and one-shot consent. |

Cross-referenced only: [`apps/api/app/domain/context.py`](../../../../apps/api/app/domain/context.py)
(the pure compiler), [`apps/api/app/domain/context_operations.py`](../../../../apps/api/app/domain/context_operations.py)
(tokens, selection and diffs), [`apps/api/app/routes/context.py`](../../../../apps/api/app/routes/context.py),
[`apps/api/app/routes/worker.py`](../../../../apps/api/app/routes/worker.py) and
[`apps/api/app/routes/actions.py`](../../../../apps/api/app/routes/actions.py).

## How a turn's context is compiled

```mermaid
flowchart TD
    W[voice worker] -->|POST /internal/agent/turn/start| R[worker.turn_start]
    R -->|lock conversation, read session and existing turn| DB[(SQLite / PostgreSQL)]
    R -->|read_context_inputs, combined_read=True| A[context_assembly]
    A -->|one UNION ALL: blocked memories, active memories, tool results, turn window| DB
    A --> P{exclusion or blocked source?}
    P -- no --> H[no snapshot load and no traversal: independent history kept]
    P -- yes --> S[load tool parents and turn snapshots]
    S --> C[dependency_closure within the shared budget]
    C --> B[block source turns, restatements, derived replies and tools to a fixpoint]
    H --> I[ContextInputs]
    B --> I
    I --> D[domain.compile_turn_context]
    D -->|CONTEXT_BUDGET_EXCEEDED| E[HTTP 413]
    D --> T[turn.snapshot: compiled snapshot + weather_policy + model_request]
    T --> DB
    T --> PR[provider request, then first audio]
    DB -.->|stored snapshot, re-evaluated against live policy| RC[turn_context_receipt]
```

The combined read is used only by the worker and the receipt; the block
inventory uses the four individual reads. The receipt does not call the
compiler: it reads the snapshot that was stored at turn start and then
re-checks the included records against the exclusion policy of the read.

## Shared vocabulary

Terms such as compiled context, turn snapshot, candidate window, dependency
closure, fail closed/open, restating turn, retraction block, proposal token,
pending proposal, one-shot consent and operation journal are used across these
files. Definitions are collected in [`../../glossary.md`](../../glossary.md).

## Tests

The service tests are
[`tests/test_context_assembly.py`](../../../../tests/test_context_assembly.py),
[`tests/test_context_blocks.py`](../../../../tests/test_context_blocks.py),
[`tests/test_context_bounded_retrieval.py`](../../../../tests/test_context_bounded_retrieval.py),
[`tests/test_context_exclusion_policy.py`](../../../../tests/test_context_exclusion_policy.py),
[`tests/test_context_provider_budget.py`](../../../../tests/test_context_provider_budget.py),
[`tests/test_context_provider_trust.py`](../../../../tests/test_context_provider_trust.py),
[`tests/test_context_retrieval_policy.py`](../../../../tests/test_context_retrieval_policy.py),
[`tests/test_context_workflow.py`](../../../../tests/test_context_workflow.py),
[`tests/test_turn_context_receipt.py`](../../../../tests/test_turn_context_receipt.py) and
[`tests/test_turn_start_statements.py`](../../../../tests/test_turn_start_statements.py).
