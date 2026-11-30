# Context blocks and turn receipts

`context_blocks` lists every block the assembler considered for the next turn,
with its state, a truncated text and a token estimate. `turn_context_receipt`
projects one stored turn snapshot back to the user, re-evaluated against live
policy so text that the live policy blocks is withheld. Both are read-only and neither
applies a policy of its own: blocks reuse the reader and the compiler, and the
receipt reuses the reader's exclusion view.

## Where they sit

Cold. `routes/context.py::get_context_blocks` serves
`GET /v1/conversations/{id}/context/blocks`; `get_turn_context` serves
`GET /v1/conversations/{id}/turns/{turn_id}/context`. Both endpoints are
registered by `register_exclusion_routes`; the wire models are in
[`../routes/context-routes.md`](../routes/context-routes.md).

Callees: `context_assembly.read_context_inputs`, `_recent_turns` and
`_memory_rows_for_ids`; `domain.context.compile_turn_context`,
`canonical_json`, `untrusted_data_kind` and `untrusted_data_prefix`;
`services.authorization.owned_conversation`; `domain.restatement.restating_turn_ids`.

Tables read: `conversations`, `memories`, `turns` (receipts include
`snapshot`), `tool_calls` and `context_exclusions`. No table is written.

# `context_blocks`

## Walkthrough of `list_context_blocks`

1. `owned_conversation` checks ownership (404). The service clamps `limit` to
   1-`MAX_LIMIT` and `offset` to non-negative; the route already validates the
   same bounds.
2. `read_context_inputs` runs the four individual reads (not the combined read).
3. `compile_turn_context` runs with `_INSTRUCTIONS_PLACEHOLDER`, the history,
   `memories=(*inputs.memories.included, *inputs.retractions)`, the tool results
   and `excluded_ids`. Its `included_ids` becomes the `sent` set.
4. `_recent_turns` reads the same `HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER`
   window the assembler uses.
5. Blocks are built in this order: retraction, memory, turn, tool, blocked tool.
   `blocked_tool_ids` is `blocked_ids` minus the listed turn ids, memory ids and
   tool ids, which isolates blocked tool calls no other block represents.
6. States are counted, included token estimates summed, the page sliced, and
   `has_more` is `offset + limit < total`.

## Constants

| Constant | Value | Meaning |
|---|---|---|
| `BLOCK_TEXT_LIMIT` | 400 | Characters of block text returned; the flag `truncated` marks longer text. |
| `DEFAULT_LIMIT` | 50 | Default page size. |
| `MAX_LIMIT` | 100 | Maximum page size. |
| `TOKEN_ESTIMATE_METHOD` | `"estimate: characters / 4"` | Label returned with the estimate. |
| `_INSTRUCTIONS_PLACEHOLDER` | `"-"` | Stand-in for private instructions; only its presence affects the budget. |

## Symbol table

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_Block` | Frozen listed block with `id`, `kind`, `role`, `text`, `state`, `reason`. | built per kind | Kinds are `memory`, `turn`, `tool_result`, `retraction`. |
| `_Block.as_dict` | Renders one block. | -> dict | Text truncated to `BLOCK_TEXT_LIMIT`; `estimated_tokens` is 0 for empty text else `max(1, len(full text) // 4)`; includes state and reason. |
| `_active_exclusion_ids` | Active exclusion memory ids for the conversation. | db, owner, conversation -> `set[str]` | Shared with the receipt. |
| `_blocked_tool_blocks` | Blocks for blocked tool results not otherwise listed. | db, conversation, ids -> list | Empty ids returns `[]`; joins `turns` so a foreign conversation's tool is never shown; state `blocked`, reason `derived_from_blocked_record`. |
| `_memory_blocks` | Included and denied memory blocks. | db, owner, conversation, inputs, sent -> list | Included is `included` or `not_sent`/`budget`; a denied row with status `hidden`/`deleted` is `blocked` with that reason; otherwise an active exclusion is `excluded`/`conversation_exclusion`, else `blocked`/`lineage`. |
| `_turn_blocks` | Every turn in the retrieval window. | window, inputs, sent -> list | A blocked turn's reason is `source_of_blocked_memory`, `restates_forgotten_fact` or `derived_from_blocked_record`; a history turn is `included` or `not_sent`/`budget`; anything else is `outside_window`/`older_than_history_limit`. |
| `_tool_blocks` | Window tool results. | inputs, sent -> list | `included`, else `not_sent` with `budget_or_tool_policy`. |
| `list_context_blocks` | Builds and pages the inventory. | db, owner, conversation, limit, offset -> dict | Response carries the estimate method, included token estimate, five counts plus total, paging and blocks. |

## Invariants and gotchas

**No second policy.** The module docstring: "The inputs come from the same
`read_context_inputs` the worker uses and inclusion is decided by the same
`compile_turn_context`; nothing here applies a second policy and nothing is
written." The docstring also states: "System instructions are never part of the
listing."

**Retractions come first.** A `retraction` block is `included` or
`not_sent`/`budget`; the hidden memory's own content never appears
(`tests/test_context_blocks.py::test_hidden_memory_with_restating_turns_adds_retraction_block`).

**Mixed blocked ids are split back.** The reader's `blocked_ids` mixes memory,
turn and tool ids; the subtraction in `list_context_blocks` restores the tool
subset. A page can include `outside_window` turns older than the model's history
limit.

**Read-only.** `test_blocks_endpoint_states_counts_and_no_writes` counts all
relevant tables before and after a call.

**Paging, truncation and isolation.** Covered by
`test_blocks_bounded_paginated_truncated_and_owner_isolated`; the route rejects
`limit=101` with 422.

## Tests

`tests/test_context_blocks.py` covers the file: states and counts, retraction
listing, cross-conversation isolation, truncation and paging.

# `turn_context_receipt`

## Walkthrough of `get_turn_context_receipt`

1. `owned_conversation` then load the turn by id and conversation; absent is 404
   `TURN_NOT_FOUND`.
2. Choose the snapshot source: the turn's own snapshot when `_context_snapshot`
   accepts it (a dict with `messages` and `included_record_ids` lists), else
   `_user_snapshot_before` finds the nearest preceding user turn with a compiled
   snapshot. No source is 404 `TURN_HAS_NO_CONTEXT`. This lets an assistant turn
   fall back to the user prompt it answered.
3. `_user_snapshot_before` again finds the previous user snapshot for the diff.
4. Re-evaluate live policy: `_active_exclusion_ids`, the snapshot's
   `_included_record_ids`, `read_context_inputs(combined_read=True)`,
   `_redacted_memory_ids`, `_turn_texts`, then a restatement scan over the
   snapshot's own turn texts plus `_quoted_records`, and `_derived_ids` for
   replies and tool results derived from blocked records. Their union is
   `blanked_ids`.
5. Project with `_included_entries` and `_excluded_entries`; read the snapshot's
   revision; compute `history_count`, `budget`, `previous_turn_id`, `diff` and
   `_projection_sha256` over the receipt's own content.

## Constants

| Constant | Value | Meaning |
|---|---|---|
| `SNAPSHOT_LOOKBACK` | 25 | Preceding user turns scanned for a compiled snapshot. |
| `_CLOSURE_LIMIT` | 200 | Bound on the receipt's own derivation walk beyond the snapshot. |

## Symbol table

### Snapshot selection

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_SnapshotTurn` | Frozen `(id, created_at, snapshot)` holder. | — | Snapshot is already validated. |
| `_context_snapshot` | Accepts a dict carrying a message list and an included-id list. | object -> dict or `None` | Legacy or derivation-only snapshots return `None` and trigger the fallback. |
| `_snapshot_turn` | Wraps a turn's snapshot. | `Turn` -> `_SnapshotTurn` or `None` | — |
| `_user_snapshot_before` | Nearest preceding user snapshot. | db, conversation, created_at, turn_id -> `_SnapshotTurn` or `None` | `role == "user"`, snapshot not null, ordered `(created_at, id)` descending, at most 25 rows scanned; first valid compiled snapshot wins. |

### Live policy helpers

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_included_text` | Recovers the original record text from an envelope. | record id, content, kind -> str | No kind returns content; otherwise strips the untrusted-data prefix, parses JSON and returns `payload["text"]`, or the original content on any failure. |
| `_redacted_memory_ids` | Included memories that are hidden, deleted or excluded. | db, owner, conversation, ids, exclusions -> set | Status from `_memory_rows_for_ids`; always adds active exclusions. |
| `_turn_texts` | Included ids that are real turns of this conversation. | db, conversation, ids -> `{id: text}` | Turns only, whatever the text says. |
| `_record_ids` | A snapshot's id list, or `None` when unusable. | snapshot, key -> set or `None` | Non-list or non-string entries mean unknown provenance; drops retraction ids. |
| `_reply_dependencies` | What an assistant reply inherited. | turn, parent -> set or `None` | When `derivation` is a dict, its `record_ids` plus the parent id when the parent is loaded; a missing parent does not make this branch `None`, only unusable `record_ids` does. Otherwise (no derivation) a missing parent or unusable parent `included_record_ids` returns `None`, else that list plus the parent id. |
| `_derived_ids` | Included replies/tools that inherit a blocked record, however old. | db, conversation, included_ids, blocked -> set | Nothing blocked returns an empty set with no queries. Loads turns and tools and their parents; every queried id is remembered. Unknown references count as blocked; past `_CLOSURE_LIMIT` every evaluated included id is returned (fail closed). Result is intersected with `included_ids`. |

### Projection

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_included_entries` | Projects the included records. | snapshot, blanked ids, turn ids -> list | Zips ids with messages; skips the system role/id, the current turn (`manifest.turn_id`), retraction ids and non-string content; kind is `history` for real turns, else the envelope kind; text truncated to 400; a blanked record keeps its id with empty text; trust is `data` for envelope kinds else `conversation`. |
| `_quoted_records` | `(id, full text)` of included non-turn records. | snapshot, turn ids -> list | Used as extra restatement candidates because a tool result can quote a forgotten fact. |
| `_current_turn_id` | The question id from `manifest.turn_id`. | snapshot -> str or `None` | Non-string or absent returns `None`. |
| `_excluded_entries` | Reasons for the snapshot's excluded ids. | db, owner, conversation, snapshot, exclusions, inputs -> list | Priority: `hidden`, `deleted`, `excluded_in_conversation`, `source_of_blocked_memory`, `restates_forgotten_fact`, else `derived`. Each entry is `{id, reason}`. |
| `_included_record_ids` | Set of snapshot included ids. | snapshot -> set | Filters non-strings. |
| `_diff` | Added/removed ids against the previous user snapshot. | current, previous -> dict | Compares raw included ids, so the synthetic `system` id appears in `added`; no previous snapshot makes every current id added. |
| `_projection_sha256` | 12-hex digest of the receipt's own content. | revision, included, excluded -> str | Sorted-key compact JSON. Deliberately not the prompt hash. |
| `_used_chars` | Characters of shown records. | included -> int | Sums already truncated text; instructions are not counted or revealed. |
| `get_turn_context_receipt` | Projects the snapshot behind one turn. | db, owner, conversation, turn_id -> receipt dict | 404 `TURN_NOT_FOUND` and `TURN_HAS_NO_CONTEXT`; returned revision is the snapshot's, or 0 when not an integer. |

## Invariants and gotchas

**Nothing hidden is leaked.** Excluded, hidden and deleted text never appears;
instructions and provider configuration never appear; the digest is not the
prompt hash. The docstring on `_projection_sha256` explains why: "A digest of the
compiled prompt would let a caller confirm guesses of the system instructions and
of redacted memory text, so the prompt's own hash is deliberately not exposed."
Pinned by `test_included_excluded_split_never_leaks_excluded_text`,
`test_receipt_never_contains_instructions_or_provider_configuration` and
`test_the_receipt_carries_no_digest_or_length_of_the_hidden_prompt`.

**Live re-evaluation.** Hiding a memory after the turn blanks its old snapshot
text and its restating turns; restoring it stops the restating reason
(`test_a_memory_hidden_after_the_turn_is_blanked_and_its_restating_turn_too`,
`test_a_restored_forgotten_fact_stops_being_reported_as_restating`).

**The receipt repeats the lens beyond its window.** The comment above the
restatement scan explains that an old turn outside the lens window is tested
against every forgotten fact, and that non-turn records are tested the same way
because "a weather result can quote a forgotten city". `_derived_ids` carries a
parallel comment: a derived reply "can paraphrase a forgotten fact without
sharing enough words to be caught as a restatement". Pinned by
`test_a_restating_turn_beyond_the_lens_window_is_still_blanked`,
`test_a_reply_derived_from_a_hidden_memory_is_blanked_beyond_the_lens_window`
and `test_a_closure_larger_than_its_bound_fails_closed`.

**Unknown provenance and bounds fail closed.** `_derived_ids` treats a `None`
dependency set as blocked and returns every evaluated included id when the walk
exceeds its bound.

**Projection is positional.** `_included_entries` and `_quoted_records` zip the
id list with the message list using `strict=False`, so a snapshot whose two
lists differ in length projects only the shorter prefix.

**Assistant fallback and honest diff.** Covered by
`test_assistant_turn_falls_back_to_the_preceding_user_snapshot` and
`test_diff_against_previous_user_turn_after_save_and_hide`.

**Isolation and errors.** `test_receipt_is_owner_and_conversation_isolated`,
`test_an_unknown_turn_is_404_and_a_signed_out_caller_is_401` and
`test_receipt_omits_another_conversations_temporary_memory`.

## Tests

`tests/test_turn_context_receipt.py` covers the receipt end to end;
`tests/test_context_blocks.py` shares the retraction and restatement
expectations.
