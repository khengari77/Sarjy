# Context assembly (hot path)

`context_assembly` is the authoritative reader for one conversation revision.
It reads completed turns, active memories, active exclusions and completed tool
results, applies visibility and lineage rules, and returns a frozen
`ContextInputs` for the pure compiler. It writes nothing, renders no messages,
and keeps persistence behind a narrow `MemoryReader` seam so tests and alternate
memory services can supply the same shapes.

## Where it sits

Callers:

- [`routes/worker.py::turn_start`](../../../../apps/api/app/routes/worker.py) —
  `read_context_inputs(db, owner_id=..., conversation_id=..., combined_read=True)`
  runs on every turn start before `compile_turn_context` and therefore before
  the provider request and the first audio. Hot.
- [`turn_context_receipt.py::get_turn_context_receipt`](../../../../apps/api/app/services/turn_context_receipt.py) —
  `combined_read=True`, to re-evaluate a stored snapshot against live policy.
- [`context_blocks.py::list_context_blocks`](../../../../apps/api/app/services/context_blocks.py) —
  the default four-read path.
- [`services/memory.py`](../../../../apps/api/app/services/memory.py) calls
  `orm_memory_candidates` directly so the memory explorer cannot drift from the
  compiler.

Callees: `domain.context.ContextCandidate` and `canonical_json`,
`domain.restatement.restating_turn_ids`, `domain.weather_permissions.LocationEvidence`,
the `Memory`/`ToolCall`/`Turn` ORM models, `memory_eligibility.blocked_memory_ids_select`
and `blocked_memory_rows`, and `memory_scope.visible_in`.

Tables read: `turns`, `memories`, `tool_calls`, `context_exclusions` (through
the recursive blocked-memory select). No table is written.

## Turn-start sequence

```mermaid
sequenceDiagram
    participant W as voice worker
    participant R as routes/worker.turn_start
    participant A as context_assembly
    participant DB as SQLite/Postgres
    participant C as domain.compile_turn_context
    W->>R: POST /internal/agent/turn/start
    R->>DB: lock conversation, session and existing turn
    R->>A: read_context_inputs(combined_read=True)
    A->>DB: one UNION ALL (blocked memories, active memories, tool results, window)
    alt an exclusion or blocked source exists
        A->>DB: tool parents, then turn snapshots (one select)
        A->>DB: dependency closure in id chunks
    end
    A-->>R: ContextInputs
    R->>C: compile_turn_context(...)
    R->>DB: re-read memory rows the candidate window did not supply
    R->>DB: insert turn with snapshot and model request
    R-->>W: turn id, context, memory proposal
```

The route also renders the app-state block (`render_app_state`, see [`app-state.md`](app-state.md)) and passes it
to `compile_turn_context(..., app_state=...)`, which puts it immediately before the current user message.

With no exclusion and no blocked source the route performs three statements:
lock, combined read, insert (pinned by
`tests/test_turn_start_statements.py`). The route's own statement and locking
budget is documented in [`../routes/worker-routes.md`](../routes/worker-routes.md).

## Walkthrough of `read_context_inputs`

Signature: `read_context_inputs(db, *, owner_id, conversation_id, memory_reader=None, history_limit=HISTORY_LIMIT, combined_read=False)`.
`combined_read=True` is ignored when a `memory_reader` is injected.

1. **Read the four input groups.** With `combined_read=True` and no reader,
   `_combined_context_read` runs `_combined_read_statement`, hydrates through
   `_combined_context_rows`, and splits the memories with
   `_memory_candidates_from_rows`. Otherwise the reader — `memory_reader` or
   `_OrmMemoryReader` — calls `orm_memory_candidates` (blocked rows plus the
   newest 200 active rows), then the tool join runs inline and `_recent_turns`
   reads the window.
2. **Decide whether a policy is active.** `policy_active` is true when
   `memories.excluded_ids` or `memories.blocked_sources` is non-empty.
3. **Admit tool parents and snapshots (policy only).** Every window tool's
   parent turn is inserted into the evaluated map with `by_id.setdefault`, then
   one select (`_provenance_snapshots`) reads, for every turn in `by_id`, only the two snapshot keys propagation
   uses (`included_record_ids` and `derivation`), never the stored prompt. No policy means no snapshot read.
4. **Close dependencies (policy only).** `_dependency_closure` walks the
   snapshot references, loading referenced turns and tool provenance through
   `_discover_closure_candidates` and `_admit_closure_candidates` inside
   `_closure_page`, within `DEPENDENCY_CLOSURE_LIMIT`. The instruction id and the memory ids the default reads
   already loaded are passed as `resolved` and cost no lookup; an injected reader's ids are looked up as before.
5. **Compute direct blocks.** `blocked` starts as the denied memory ids plus
   `memories.blocked_sources`; `restating_turn_ids` adds every loaded turn whose
   text shares enough distinctive words with a denied memory.
6. **Reach a joint fixpoint.** Assistant replies and tool results are added to
   `blocked`/`blocked_tools` in one loop until neither set grows. An assistant
   turn is blocked when the closure failed closed, when its dependencies
   intersect the active set, or when its provenance is unknown while a policy is
   active. A tool result is blocked by the same fail-closed switch, an
   unevaluated or blocked parent, an intersecting dependency set, or unknown
   parent provenance.
7. **Project the outputs.** `history` keeps the newest `history_limit` window
   turns that are not blocked; `tool_results` keeps unblocked window tools with
   `canonical_json(call.result)` as text and the parent turn's timestamp;
   `retractions` come from the reader, or from `retraction_candidates` for an
   alternate reader; `blocked_ids` is `blocked | blocked_tools`; `restating_ids`
   is the restatement subset.

## Constants and limits

| Constant | Value | Meaning |
|---|---|---|
| `HISTORY_LIMIT` | 50 | Model-visible history turns. |
| `HISTORY_WINDOW_MULTIPLIER` | 2 | Retrieval reads 100 recent turns; older turns load only through the closure. |
| `DEPENDENCY_CLOSURE_LIMIT` | 200 | Shared cost budget for closure turns and tools. |
| `MEMORY_CANDIDATE_LIMIT` | 200 | Newest active, visible memories considered for inclusion. |
| `TOOL_RESULT_LIMIT` | 50 | Completed tool results admitted to consideration. |
| `_ID_CHUNK` | 400 | Bind-safe chunk size for exact-id reads and closure pages. |
| `RETRACTION_LIMIT` | 5 | Maximum retraction blocks per revision. |
| `RETRACTION_PREFIX` | `"retraction:"` | Synthetic id namespace; never a memory row id and never propagated as a dependency, but the compiler puts `retraction:<id>` in `included_ids` and `CompiledContext.to_snapshot` persists it in `included_record_ids`. |
| `RETRACTION_TEMPLATE` | fixed sentence | Reminder that never quotes the hidden fact. |
| `_TURN_READ_COLUMNS`, `_MEMORY_READ_COLUMNS`, `_TOOL_READ_COLUMNS` | column tuples | One projected shape for the combined union. |
| `_TURN_LABELS`, `_MEMORY_LABELS`, `_TOOL_LABELS` | label tuples | Labels for each union column. |

## Database reads

| Read | Tables and filter | Order and limit | When |
|---|---|---|---|
| `blocked_memory_rows` | `memories`: owner, id in `blocked_memory_ids_select`, `visible_in` | none | Non-combined memory read |
| Active candidates | `memories`: owner, `status == "active"`, `visible_in` | `updated_at DESC, id DESC`, limit 200 | Non-combined memory read |
| Tool results | `tool_calls JOIN turns`: conversation, completed turn and tool | parent `created_at DESC, tool.id`, limit 50 | Both paths |
| History window | `turns`: conversation, `status == "completed"` | `created_at DESC, id DESC`, limit `history_limit * 5`, reversed | Non-combined path |
| Snapshots | `turns.id` plus the `included_record_ids` and `derivation` keys of `turns.snapshot` for the loaded ids | none | Policy active |
| Closure discovery | `turns.id`; `tool_calls.id, turn_id JOIN turns`, both completed and conversation-scoped | turns `created_at, id`; tools `ToolCall.id` only; `LIMIT remaining` each | Policy active |
| Unresolved references | `memories.id`: owner, `visible_in` | none | Policy active, unresolved chunk ids |
| Admitted turns | `turns`: conversation, completed, exact ids | `created_at, id` | Policy active |
| Admitted tools | `tool_calls` by exact id | `id` | Policy active |
| Combined read | `UNION ALL` of blocked memories, active memories, tool results, window | each part keeps its own order and limit | `combined_read=True` |

The combined statement never projects `snapshot` or the deferred `embedding`
column. Each ordered/limited part is wrapped in a `FROM` subquery because
SQLite rejects parenthesised operands in a compound select, and Python restores
the four orders afterwards.

## Symbol table

### Result shapes and seam

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `MemoryCandidates` | Frozen permission-split memory view for one revision: `included`, `denied`, `inactive`, `blocked_sources`, `rows`, `retractions`. | built by the reader | Denied candidates carry `status="superseded"` so the compiler cannot admit them; `rows` holds only the active window. |
| `MemoryCandidates.excluded_ids` | Denied ids. | -> `frozenset[str]` | Property. |
| `MemoryCandidates.included_locations` / `MemoryCandidates.denied_locations` | Weather evidence from the split candidates. | -> tuple of `LocationEvidence` | Properties. |
| `MemoryReader` | Protocol seam for an alternate memory service. | `candidates(db, owner_id=, conversation_id=)` -> `MemoryCandidates` | No production implementation besides `_OrmMemoryReader`. |
| `ContextInputs` | Frozen reader result: `history`, `memories`, `tool_results`, `blocked_ids`, `restating_ids`, `retractions`. | — | `excluded_ids` is `memories.excluded_ids \| blocked_ids`. |
| `ContextInputs.excluded_ids` | Everything the compiler must not admit. | -> `frozenset[str]` | Property. |
| `ContextInputs.weather_policy` | Freezes location evidence for the turn snapshot. | -> dict with included/excluded memory ids and locations | `turn_start` stores it as `snapshot["weather_policy"]`; `location_evidence` rebuilds it. |

### Default memory reader

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `orm_memory_candidates` | Default reader: blocked rows by id plus the newest 200 active rows. | db, owner, conversation -> `MemoryCandidates` | Two statements; excluded rows are policy evidence, never a lifetime scan; inactive rows are not loaded. |
| `_memory_candidates_from_rows` | Splits loaded blocked and active rows into included/denied/sources/retractions. | blocked rows, active rows, conversation -> `MemoryCandidates` | Included sorted by id; denied status forced to `superseded`; `blocked_sources` holds non-null `source_turn_id` of blocked rows; `inactive=()`. |
| `_memory_rows_for_ids` | Exact owner- and visibility-scoped memory reads. | db, owner, conversation, ids -> `list[Memory]` | Chunks of `_ID_CHUNK`; ordered `updated_at DESC, id DESC`; used by blocks and receipts. |
| `_OrmMemoryReader` | Default adapter around `orm_memory_candidates`. | — | Two-line class used when no reader is injected. |

### Snapshot and dependency helpers

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `snapshot_of` | Reads a snapshot without triggering a deferred load. | turn, optional snapshot map -> dict | Returns `{}` while `snapshot` is still unloaded. |
| `_dependency_ids` | Record ids one turn inherits dependencies from. | turn, optional map -> `set[str]` | Adds the `reply:<id>` parent; uses `snapshot["derivation"]["record_ids"]` when `derivation` is a dict, otherwise `snapshot["included_record_ids"]`; drops `retraction:` ids. |
| `_known_tool_dependencies` | Whether a snapshot has a usable `included_record_ids` list. | turn, optional map -> bool | Distinguishes known-empty from unknown provenance. |

### Retractions

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_retraction_candidates_from_rows` | Bounded retractions from already-loaded blocked rows. | blocked rows, conversation -> tuple | Only `status == "hidden"` and `source_conversation_id` equal to this conversation; newest by `(updated_at, id)` then limit 5; output sorted by id; skips empty content; id `retraction:<memory id>`. |
| `retraction_candidates` | The same selection in SQL for an alternate reader. | db, owner, conversation -> tuple | Live status, so unhiding removes the block; deleted text is wiped and never quoted. |

### Dependency closure

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_discover_closure_candidates` | Scalar-only discovery of referenced turns and tools. | db, conversation, chunk, remaining -> `(turn_ids, tool_pairs)` | No ORM instances; only completed turns; the join keeps a foreign-conversation tool out; `LIMIT remaining` each. |
| `_admit_closure_candidates` | Charges the shared budget deterministically. | discovered ids, loaded maps, remaining -> `(turns, tools, parents, cost, exceeded)` | A new turn or tool costs 1; a tool's parent costs 1 only when neither loaded nor admitted earlier in the page. Stops before overspending. |
| `_closure_page` | Resolves one id chunk of turns, tools and memory references. | db, ids, loaded maps, frontier, budget, fetched -> `(exceeded, fetched)` | Unresolved ids are allowed only when they are visible memory ids or `"system"`; a short row set or missing tool parent returns `exceeded`; cost is charged before full rows load. |
| `_provenance_columns` | The two provenance keys of `Turn.snapshot` as labelled JSON-path columns (`snapshot_<key>`), so a select reads only those. | -> tuple of columns | |
| `_provenance` | Builds the snapshot dict exclusion propagation uses from those column values, in `_PROVENANCE_KEYS` order. | values -> `{key: value}` | A key the stored snapshot lacks stays absent (a null value is dropped). |
| `_provenance_snapshots` | Reads the two provenance keys of the given turns' snapshots. | db, turn ids -> `{turn id: {key: value}}` | A key the stored snapshot lacks stays absent, so unknown provenance still reads as unknown. |
| `_admitted_turns` | Loads the closure's admitted turns, oldest first. | db, conversation, ids, snapshots -> `list[Turn]` | With a snapshot map: turn columns plus the two provenance keys (recorded in the map). Without one: whole rows. |
| `_dependency_closure` | Loops closure pages until the frontier is exhausted. | db, conversation, loaded, budget, snapshots, resolved -> `(exceeded, tools)` | Returns `True` on any failure; the caller fails closed for derived content while a policy exists. |
| `_recent_turns` | Deterministic recent window in chronological order. | db, conversation, limit -> `list[Turn]` | `load_only` excludes `snapshot`; newest-first query reversed. |

### Combined read

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_labeled_columns` | Labels each column for the union shape. | columns, labels -> tuple | `zip(..., strict=True)` catches a mismatch. |
| `_null_columns` | Typed NULLs for union parts that do not carry a table. | columns, labels -> tuple | Fresh typed NULLs per part because sharing cast expressions aliases them on SQLite. |
| `_combined_read_statement` | Builds the one `UNION ALL`. | owner, conversation, history_limit -> select | Parts: blocked memories, active memories (200), tool results (50), window (limit times 5). Each ordered part is a `FROM` subquery. No snapshot, no embedding. |
| `_turn_from_combined_row` | Hydrates a transient `Turn`. | row -> `Turn` | Positional columns 0-6. |
| `_memory_from_combined_row` | Hydrates a transient `Memory`. | row -> `Memory` | Positional columns 8-20; column 7 is the part discriminator. |
| `_tool_from_combined_row` | Hydrates a transient `ToolCall`. | row -> `ToolCall` | Positional columns 21-28. |
| `_combined_context_rows` | Runs the union and partitions rows by part. | db, owner, conversation, history_limit -> `(blocked, active, tools, window)` | Objects are transient, not in the identity map, so callers must not mutate or flush them. Restores active desc, tool parent date desc then tool id, window ascending. |
| `_combined_context_read` | Union read plus memory split. | db, owner, conversation, history_limit -> `(memories, tool_rows, window)` | Thin composition. |

### Entry point and weather

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `read_context_inputs` | Reads everything the compiler may consider for the next turn. | db, owner, conversation, reader, history_limit, combined_read -> `ContextInputs` | No writes; see the walkthrough. |
| `location_evidence` | Rebuilds weather evidence from a stored snapshot. | sequence of dicts -> tuple of `LocationEvidence` | Skips entries missing `memory_id` or `content`; never reads live data. |

## Invariants and gotchas

**Which turns are history.** The window reads `HISTORY_STATUSES` (`completed`, `interrupted`): user turns, completed
replies and the spoken part of an interrupted reply, which `_history_text` renders through `interrupted_reply`
(`INTERRUPTED_PREFIX`, `"[interrupted] "`, in `domain/context.py`) so the model sees its own question even when the
user cut it off; an interrupted reply with nothing spoken is empty and dropped. The stored text is LiveKit's
synchronized transcript (what was actually played), and the reply is blocked by the same derivation and restatement
rules as a completed one. A failed reply is never history. A user turn the worker superseded is never history
either: when it retires an early turn opened on a transcript fragment ("What about"), it finalizes it with
`superseded: true`, and `turn/finalize` (`_supersede_fragment`) marks the user turn `superseded` in the same
transaction; the full utterance is its own turn. The dependency closure reads `PROVENANCE_STATUSES` (those plus
`superseded`), so a snapshot that named a fragment before it was superseded still resolves instead of failing closed.

**Tool results sit with their turn.** Each tool candidate carries `anchor` (the user turn it ran in). The compiler
places it right after that user message and before the reply that used it, the order the tool ran in; one whose
turn has left the window leads the history. A result therefore never moves as later turns are added, which keeps the
cached prefix and the worker's prediction stable (previously every result sat after all history, so a weather
result ended up between "Shall I check Kuwait City?" and "Yes.").

**Determinism.** Ordered reads use a timestamp then id, and ties break by id;
the closure's tool discovery and admitted-tool load are the exception and order
by `ToolCall.id` alone. `test_equal_timestamp_ties_are_deterministic` and
`test_large_history_and_memory_sets_materialize_bounded_candidates` compare two
reads.

**Bounded materialization.** The candidate and tool limits bound inclusion; the
closure budget bounds traversal. The `_closure_page` docstring says: "Cost is
charged before any full row is loaded, so unadmitted provenance is never
materialized; if the required references cannot fit, the page reports
`exceeded` and the caller fails closed."

**Fail closed on unknown provenance.** `fail_closed = closure_exceeded and
policy_active` blocks every assistant reply and every tool result for that
revision. A snapshot whose `included_record_ids` is not a list of strings also
blocks derived content while a policy is active. Pinned by
`test_unknown_provenance_fails_closed_while_exclusions_exist`,
`test_exhausted_dependency_closure_fails_closed`,
`test_distinct_unloaded_tool_parents_fail_closed_within_the_closure_budget` and
`test_old_tool_parent_with_unknown_provenance_is_blocked`.

**Fail open when nothing is forgotten.** No blocked memory and no blocked
source means no snapshot load, no closure and no dependency traversal;
independent history stays. The comment at the closure call says "no traversal
happens with no active policy".

**Only generated content inherits dependencies.** User history is kept unless
it is the tracked source turn or it restates a forgotten fact. The code comment
records: "A corrected (superseded) fact is not forgotten, so its history is
kept." `tests/test_context_review_fixes.py` covers this.

**The fixpoint is joint.** The comment before the loop explains why: "blocking a
tool result after the assistant loop has finished lets a reply derived from
that tool result escape". Assistant replies and tools iterate together.

**Restatement blocking is pure and bounded.** `restating_turn_ids` runs over
the already-loaded turn texts against the denied memory texts, so an exclusion
covers paraphrasing history rather than only the source turn.

**Retractions are inert.** The id namespace is synthetic, never a memory row id,
and the text is fixed and never quotes the fact. `_dependency_ids` drops
`retraction:` ids so they never propagate as a dependency, but the compiler
still puts `retraction:<id>` in `included_ids` and `CompiledContext.to_snapshot`
persists it in the snapshot's `included_record_ids`
(`tests/test_context_blocks.py` asserts the id in both the snapshot and the
manifest). `_retraction_candidates_from_rows` carries a long docstring
warning that it depends on blocked rows being loaded unbounded; its last line
names the pin: "`test_retractions_from_blocked_rows_match_the_query` pins that
dependency."

**Shared tool parents cost once.** `_admit_closure_candidates` charges a parent
only when it is neither loaded nor admitted earlier in the page. Pinned by
`test_shared_tool_parent_is_charged_once_and_exact_budget_succeeds`,
`test_mixed_turn_and_tool_references_share_one_exact_budget` and
`test_old_tool_parent_outside_window_is_admitted_without_exclusions`.

**Deferred columns stay deferred.** `_recent_turns` and the combined statement
omit `snapshot`, so a snapshot is read only when the policy needs provenance;
`snapshot_of` avoids an implicit query mid-compile.

**Visibility precedes the window.** `visible_in` is inside the SQL before
`ORDER BY`/`LIMIT`, so another conversation's conversation-scoped memory cannot
fill a candidate slot (`test_exact_id_and_closure_reads_hide_another_conversations_temporary_memory`,
`test_scope_predicate_precedes_the_preview_window`).

**`blocked_ids` mixes kinds.** It contains memory, turn and tool ids.
`context_blocks` subtracts memory and tool ids before treating the remainder as
blocked tool results; do not read it as a set of turn ids.

**Combined-read parity.** `test_combined_read_matches_the_four_individual_reads`
compares the union with the four reads; `tests/test_turn_start_statements.py`
asserts the union omits `snapshot` and the embedding column.

**Readers that return no rows.** `routes/worker.py::_model_request_memories`
re-reads included memory ids the reader did not supply, so a reader with
`rows={}` still produces the model request records
(`test_a_reader_that_supplies_no_rows_still_gets_its_memory_records`).

**`history_limit` is a caller/test parameter.** `read_context_inputs` accepts it
and scales the retrieval window to `history_limit * HISTORY_WINDOW_MULTIPLIER`,
but `context_blocks.list_context_blocks` does not lower it: it calls
`read_context_inputs` with the default and reads `_recent_turns` with
`HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER`. No production caller overrides it;
tests use it to shrink the window.

## Tests

- `tests/test_context_assembly.py` — exclusion/superseded filtering, snapshot and
  hash validation, order invariance, retraction ordering, budget rejection and
  the 413 mapping.
- `tests/test_context_bounded_retrieval.py` — bounds, closure accounting,
  fail-closed paths, cross-conversation isolation, SQL row caps, PostgreSQL
  plan and index assertions, reply-derived-from-tool blocking.
- `tests/test_context_exclusion_policy.py`, `tests/test_context_retrieval_policy.py` —
  end-to-end exclusion lineage and retrieval visibility.
- `tests/test_context_review_fixes.py` — reader behaviour on sources,
  derivatives, unknown tools, restatements and superseded facts.
- `tests/test_turn_start_statements.py`, `tests/test_worker_authoritative_context.py` —
  statement budget, combined-read shape and the worker sending the compiled
  messages.
- `tests/test_forget_leak.py` — restating history and assistant echo dropped,
  restored on unhide.
- `tests/test_context_blocks.py`, `tests/test_turn_context_receipt.py` — the
  read-only consumers.
- `tests/test_prefix_stability.py`, `tests/test_context_provider_trust.py` —
  canonical prompt order and trust projection.
