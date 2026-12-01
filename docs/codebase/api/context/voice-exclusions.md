# Voice memory exclusions

`voice_exclusions` implements consent-first hiding and restoring of memories for
spoken commands and model tools. A request searches for candidates, describes
exactly what would change, signs a proposal, and records one pending
`ContextOperation` row; nothing is hidden until an explicit confirmation with a
valid token. A successful bulk hide can be undone in one step.

## Where it sits

Partly on the reply path. `services/commands.py::handle_finalized_utterance`
calls `discard_pending` for every finalized utterance that is not itself a memory
confirmation or mutation, so a pending proposal is disarmed while the turn is
resolved. `discard_pending` issues one `SELECT` and commits only when a proposal
was armed. The state-changing functions run only for a memory command:

- `services/commands.py` — `discard_pending` on every non-memory utterance,
  `resolve_confirmation` for a yes/no phrase, `propose_restore` for a restore
  request, and `undo_last_hide` for an undo request.
- `services/memory_tools.py` — `hide_target` for the `forget` model tool with
  `scope="topic"` or `scope="chat"`, plus `discard_pending` and
  `GLOBAL_RETRACTION_SPOKEN` for `scope="everything"`.
- `services/context_operations.py` supplies `confirm_proposal`,
  `create_exclusion_proposal`, `undo_operation`, `keyword_search`,
  `has_content_words`, `MemorySearcher`, `budget_removal_authorized`, `EXCLUDE`
  and `ContextOperationError`. The dependency points from this module to the
  operations service, never the reverse.

Callees: `domain.commands` (`CommandKind`, `CommandResult`),
`domain.context_operations` (`sign_proposal`, `verify_proposal`),
`services.authorization.owned_conversation`,
`services.memory_erasure_lock.lock_owner_memories`,
`services.memory_scope.visible_in`, `services.memory_terms.search_all_memories`
and its conversation-scoped read, `services.memory_visibility` (`unhide_memory`
and the status/command constants), and the `ContextExclusion`,
`ContextOperation` and `Memory` models.

Tables read: `conversations` (ownership and revision), `memories` (status and
content), `context_operations` (pending rows and replays), `context_exclusions`
(the latest active exclusion). Tables written: `context_operations` (pending,
applied, declined, superseded and undone outcomes, plus `payload.response` for
replay) and `memories.status` (`active` and `hidden`).

## Constants

| Constant | Value | Meaning |
|---|---|---|
| `EXCLUDE_PROPOSAL` | `"exclude_proposal"` | Pending single-fact exclusion. |
| `RESTORE_PROPOSAL` | `"restore_proposal"` | Pending restore of the latest exclusion. |
| `HIDE_PROPOSAL` | `HIDE_OPERATION` (`"memory_hide"`) | Pending topic or chat hide; shares the hide journal command type. |
| `PROPOSAL_TYPES` | the three above | Memory rows that can be pending and that `resolve_confirmation` answers. |
| `ONE_SHOT_TYPES` | `PROPOSAL_TYPES` plus `CALL_CONTROL_PROPOSAL` | Everything `_supersede_pending` retires: a later turn retires a memory proposal and an ask-first call-control question in the same statement, so only one pending kind exists. |
| `PENDING` | `"proposed"` | Armed proposal. |
| `APPLIED`, `DECLINED`, `SUPERSEDED`, `EXPIRED` | `"applied"`, `"declined"`, `"superseded"`, `"expired"` | Outcomes. `EXPIRED` is declared and counted in `RESOLVED`, but an expired token is recorded as `superseded`. |
| `RESOLVED` | `(APPLIED, DECLINED, EXPIRED)` | Outcomes `_resolved_replay` scans. |
| `TTL_SECONDS` | 300 | Proposal lifetime. |
| `MATCH_LIMIT` | 25 | Maximum candidates a search adapter returns for a proposal. |
| `HIDE_CHUNK_SIZE` | 500 | Bind-safe chunk for bulk status updates and reads. |
| `UNDO_SCAN_LIMIT`, `UNDO_SCAN_PAGES` | 10, 5 | `undo_last_hide` scans up to 50 owner-wide hide operations, one page at a time and only as far as it needs (`_hide_operations`). |
| `STALE_CODES` | set of context refusals | Refusals that can never become valid again; the pending row is superseded and the answer says nothing changed. |
| `GLOBAL_RETRACTION_SPOKEN` | fixed sentence | Points a global "forget everything" request at Settings, Memory; used by the `forget` tool. |
| `GLOBAL_RETRACTION_OPENED_SPOKEN` | fixed sentence | Says nothing was changed and that the memories window is open; used by `global_retraction_refusal`. |

`STALE_CODES` contains `NO_CONTEXT_CHANGE`, `MEMORY_NOT_FOUND`,
`PROPOSAL_EXPIRED`, `PROPOSAL_INVALID`, `REVISION_CONFLICT`,
`OPERATION_ALREADY_RESTORED`, `OPERATION_NOT_FOUND` and
`OPERATION_NOT_RESTORABLE`.

## Walkthrough: propose, confirm, apply

```mermaid
flowchart TD
  A[forget request] --> T{topic or this chat?}
  T -- topic --> T0{names something?}
  T0 -- no --> T1[unchanged MEMORY_TARGET_UNSPECIFIED]
  T0 -- yes --> T2[disarm pending, gather candidates]
  T2 --> T3{any candidates?}
  T3 -- none --> N1[unchanged MEMORY_TARGET_NOT_FOUND]
  T3 -- some --> TG{hideable after the budget guard?}
  TG -- none --> N1
  TG -- some --> S{secret configured?}
  T -- chat --> C2[disarm pending, read this chat's conversation-scoped memories]
  C2 --> C3{any conversation-scoped memories?}
  C3 -- none --> N1
  C3 -- some --> CG{hideable after the budget guard?}
  CG -- none --> N1
  CG -- some --> S
  S -- no --> U[UNSUPPORTED CONTEXT_PROPOSALS_NOT_CONFIGURED]
  S -- yes --> E[sign token, record pending row]
  E --> F[needs confirmation]
  F --> G{yes or no}
  G -- no --> H[declined, nothing changed]
  G -- yes --> I[conversation lock, then owner memory lock]
  I --> J[re-read pending row FOR UPDATE]
  J --> K[hide exact ids in chunks]
  K --> L[compare-and-set the row to applied]
  L --> M[executed MEMORY_HIDDEN]
```

The topic path applies the `has_content_words` guard before any database use.
The chat path does not: it returns `MEMORY_TARGET_NOT_FOUND` when this chat has
no active conversation-scoped memories.

1. `hide_target` checks that a topic names something (`has_content_words`) before
   any database use, replays a previous request id, disarms any pending
   proposal, then gathers candidates: the conversation-scoped read for
   `scope="chat"`, the injected adapter or uncapped `search_all_memories` for a
   topic. Budget-classified candidates are kept unless the topic is exact
   authority for them.
2. It signs `{v, kind: "hide_topic", owner_id, conversation_id, operation_id,
   revision, count, exp}` and records one pending proposal whose payload holds
   the exact memory ids, the token and the response.
3. `resolve_confirmation` replays a resolved confirmation first, then loads the
   single pending proposal. "No" marks it `declined`; "yes" runs
   `_apply_pending`, which verifies the token, owner, conversation and expiry and
   dispatches on the payload `kind`.
4. `_apply_hide_topic` takes the conversation lock with `key_share=True`, then
   the per-owner memory lock, re-reads the pending row `FOR UPDATE` with
   `populate_existing`, hides the exact ids in chunks, and marks the row through
   a compare-and-set `UPDATE ... WHERE outcome='proposed'`.
5. `_apply_exclusion` delegates to `confirm_proposal`; `_apply_restore` delegates
   to `undo_operation`. Both map a stale refusal to `superseded` and mark the
   pending row applied with the stored response.
6. `undo_last_hide` replays by request id, disarms a pending proposal, pages
   owner-wide applied hide rows newest first, restores the ids still hidden and
   visible in this conversation, and records an unhide operation.

## Symbol table

### Response helpers

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_request_key` | Namespaced request key. | owner, conversation, command_type, request_id -> `voice:<type>:<hash>` | Truncated to 100 characters for the column. |
| `_token_key` | Idempotency key for a signed token. | token -> sha256 hex | Used as the context service's idempotency key. |
| `_snippet` | One-line quote for speech. | text, limit=100 -> str | Collapses whitespace; appends an ellipsis when truncated. |
| `_expires_at` | Expiry timestamp. | -> int | `_now_timestamp()` plus `TTL_SECONDS`. |
| `_now_timestamp` | Current epoch seconds. | -> int | Compared with a signed `exp`. |
| `_unchanged` | `UNCHANGED` result. | request_id, detail, spoken -> `CommandResult` | `changed=False`. |
| `_needs_confirmation` | `NEEDS_CONFIRMATION` result. | same -> `CommandResult` | — |
| `_unsupported` | `UNSUPPORTED` result. | same -> `CommandResult` | Used when no signing secret is configured. |
| `_applied` | `EXECUTED` result. | request_id, detail, spoken, operation_id -> `CommandResult` | `changed=True`. |
| `_failed` | `FAILED` result. | request_id, detail -> `CommandResult` | Fixed spoken text: "I couldn't apply that. Nothing was changed." |
| `_response` | Stored response from a row. | `ContextOperation` -> `CommandResult` or `None` | Non-dict payload response returns `None`. |
| `_number_word` | 1-3 as words, else digits. | int -> str | Speech helper. |
| `_ambiguity_spoken` | Lists up to three ambiguous matches. | candidates -> str | Asks which one. |

### Pending-proposal store

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_supersede_pending` | Retires every pending proposal and call-control question (`ONE_SHOT_TYPES`) for the conversation, except the row whose idempotency key is `keep_key`. | db, owner, conversation, `keep_key=None` -> `(bool, dict \| None)` | One `SELECT` of the pending rows' keys and payloads, then (only when a row other than `keep_key`'s is pending) one bulk `UPDATE` to `superseded`; no commit. Returns whether a row was superseded and the payload of the still-pending `keep_key` row. Recording a memory proposal therefore also retires an open call question. |
| `discard_pending` | Public disarm. | db, owner, conversation, `keep_key=None` -> `dict \| None` (the kept row's payload) | The comment: "Every utterance checks this: only write and commit when a proposal is armed." Commits only when a row was superseded. `services/commands.py` passes `call_question_key(...)` for the turn so a replayed ask turn keeps its own question and repeats it before Jev runs. |
| `_record_pending` | Stores one pending proposal. | db, owner, conversation, command_type, payload, request_id, revision, operation_id -> `None` | Supersedes first; deletes a matching `deleted`/`superseded` row whose payload is scrubbed, freeing the unique key; inserts with `revision_after=None`; commits. |
| `_replay_proposal` | Replays a preview response by request key. | db, owner, conversation, command_type, request_id -> `CommandResult` or `None` | Lookup by `idempotency_key`. |
| `_pending` | Latest pending proposal. | db, owner, conversation -> `ContextOperation` or `None` | Ordered `created_at DESC, id DESC`, limit 1. |
| `_resolved_replay` | Replays a resolved confirmation by request id. | db, owner, conversation, request_id -> `CommandResult` or `None` | Scans the last 10 resolved proposals and matches `payload.confirmation_request_id`. |
| `_finish_pending` | Compare-and-set resolution. | db, row, outcome, response, request_id -> bool | Stores the confirmation request id and serialised response with `UPDATE ... WHERE outcome='proposed'`; commits; `rowcount == 1` means this caller won. |
| `_stale` | Retires a proposal that can never apply. | db, row, request_id, detail, spoken -> `CommandResult` | Marks it `superseded` with an unchanged response. |
| `_record_operation` | Journals an applied hide or unhide. | db, owner, conversation, command_type, request_id, payload, outcome -> `None` | Ownership-checked; `revision_before` is the conversation revision; no commit, the caller commits. |

### Preview paths

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `propose_exclusion` | Single-fact exclusion preview. | db, owner, conversation, target, request_id, secret, search -> `CommandResult` | No secret is `UNSUPPORTED`; replay; disarm; search `MATCH_LIMIT`; zero matches is unchanged `MEMORY_TARGET_NOT_FOUND`; more than one is `MEMORY_TARGET_AMBIGUOUS` with nothing armed; one match signs an expiring exact-id proposal. It has **no production caller**: the production forget grammar uses `hide_target`, and tests route a test-only sentence here to exercise the retained propose/confirm machinery. |
| `_preview_spoken` | Speech for a hide preview. | target, scope, count, hideable, budget_kept -> str | Chat scope says conversation-scoped memories; topic scope names the snippet; budget notes are announced as kept. |
| `_hidden_spoken` | Speech for a hide result. | target, scope, hidden, total -> str | Covers all hidden, partial and none. |
| `_payload_memory_ids` | Ids from a pending payload. | payload -> `list[str]` | Supports the bulk `memory_ids` list and the legacy single `memory_id`. |
| `_hide_memories_in_chunks` | Bulk active-to-hidden update. | db, owner, conversation, memory_ids -> int | `HIDE_CHUNK_SIZE` chunks; `WHERE status == active AND visible_in`; returns the rowcount sum, so rows already changed are skipped. |
| `hide_target` | Preview hiding every matching memory. | db, owner, conversation, target, request_id, secret, scope, search -> `CommandResult` | A topic with no content words returns `MEMORY_TARGET_UNSPECIFIED` before any database use. No candidates is unchanged `MEMORY_TARGET_NOT_FOUND`; budget rows need exact authority or are kept and announced; no secret is `UNSUPPORTED`; otherwise it signs `{kind: "hide_topic", ..., operation_id, revision, count, exp}`, records the exact ids and returns `MEMORY_HIDE_PROPOSED`. |
| `undo_last_hide` | Restores the most recent hide visible here. | db, owner, conversation, request_id -> `CommandResult` | Replays by the unhide key; disarms; pages owner-wide applied hide rows because visibility cannot be filtered in SQL (the ids live in the payload); a bulk row goes to `_undo_memory_list`, a legacy row is visibility-checked with `unhide_memory`; marks the row `undone` only when every id is accounted for; records an unhide operation and commits; nothing found is unchanged `NO_HIDDEN_MEMORY`. |

### Restore path

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_hide_operations_page` | One page of owner-wide applied hide operations. | db, owner, offset -> rows | `UNDO_SCAN_LIMIT` rows, newest first. |
| `_hide_operations` | Async generator over those pages, newest first. | db, owner -> operations | Reads the next page only when the caller keeps looking; a short page is the last. Nothing is written between pages. |
| `_restored_list_spoken` | Speech for a restore. | restored ids, total, deleted, already, unavailable, contents -> str | Explains a partial restore as deleted, already visible, unavailable or changed. |
| `_undo_memory_list` | Restores a bulk hide's ids. | db, operation, memory_ids, erased, owner, conversation, request_id -> `CommandResult` or `None` | Loads rows in chunks; if none are visible here returns `None` so the caller steps to an older hide ("Leave it untouched so the chat that owns them can still undo"). Counts deleted, already visible and unavailable; restores only `hidden` rows with a conditional update; keeps the invisible ids on the operation, or marks it `undone` when all are accounted for; records an unhide operation; commits. |
| `_latest_active_exclusion` | Latest exclusion with active visible rows. | db, owner, conversation -> `(operation, contents)` or `None` | Scans the last 20 exclude operations; ids restricted to memories visible here; returns memory contents for the question. |
| `_restore_question` | Speech for a restore proposal. | contents -> str | One versus several. |
| `propose_restore` | Preview restoring the latest exclusion. | db, owner, conversation, request_id, secret -> `CommandResult` | No secret is `UNSUPPORTED`; replay; disarm; no active exclusion is unchanged `NO_EXCLUDED_MEMORIES`; otherwise signs `{kind: "restore", ..., operation_id, exp}`, records the pending row and returns `MEMORY_RESTORE_PROPOSED`. |

### Apply paths

| `name` | Does | Inputs -> outputs | Invariants and errors |
|---|---|---|---|
| `_apply_exclusion` | Applies a single-fact exclusion. | db, pending, owner, conversation, token, request_id, secret -> `CommandResult` | Calls `confirm_proposal` with the fresh conversation revision and `_token_key(token)`; a `STALE_CODES` refusal marks the proposal superseded with an unchanged answer; another service error marks it superseded and failed; success speaks the fact from the pending payload and marks the row applied. |
| `_apply_restore` | Applies a restore token. | db, pending, owner, conversation, token, verified, request_id -> `CommandResult` | The signed revision must equal the conversation revision; a missing or non-string `operation_id` is stale; calls `undo_operation` with the token key; maps stale and failed the same way; speaks "Restored the memory..." or "Restored N memories..." and marks the row applied. |
| `_apply_hide_topic` | Applies a bulk hide. | db, pending, owner, conversation, request_id, verified -> `CommandResult` | The token `operation_id` must equal the pending row id. Locks the conversation (`key_share=True`) then the owner memories, re-reads the pending row `FOR UPDATE`, hides chunks, and compare-and-sets the row. A missing row rolls back; an already resolved row returns its stored response; exceptions roll back to `FAILED`; a lost compare-and-set returns the winner's response. |
| `_apply_pending` | Token verification and kind dispatch. | db, pending, owner, conversation, request_id, secret -> `CommandResult` | A non-string token or missing secret is stale; a `ValueError` from `verify_proposal` is stale; owner or conversation mismatch is stale; a signed `exp` in the past is stale `PROPOSAL_EXPIRED`; dispatches `exclude`, `restore` or `hide_topic`; anything else is stale. |
| `resolve_confirmation` | Public yes/no entry. | db, owner, conversation, confirmed, request_id, secret -> `CommandResult` or `None` | Resolved replay first; no pending row returns `None` ("not a command"); "no" is unchanged `MEMORY_CHANGE_DECLINED` and marks the row declined; "yes" runs `_apply_pending`. |
| `global_retraction_refusal` | Refuses a global "forget everything" and opens the memory window (#314). | request_id -> `CommandResult` | Unchanged `MEMORY_GLOBAL_RETRACTION_UNAVAILABLE` with `GLOBAL_RETRACTION_OPENED_SPOKEN` and `navigation="memory_explorer"`. Called by `services/commands.py` `_handle_memory_mutation`. |

## Invariants and gotchas

**Nothing is hidden on the first turn.** Proposals only sign and record. A
change needs `resolve_confirmation` with `confirmed=True` and a valid,
unexpired token
(`test_forget_my_name_proposes_signed_expiring_proposal_then_applies_once_and_undoes`,
`test_expired_proposal_is_refused_without_applying`).

**The token is the authority, and its contents differ by kind.** A client
cannot substitute what the token signs. The exclusion token
(`create_exclusion_proposal`) carries `v`, `owner_id`, `conversation_id`,
`revision`, `query`, `keep`, `exclude`, `excluded_ids`, `kept_ids` and an
optional `exp`; it has no operation id and no count. The hide token carries
`v`, `kind: "hide_topic"`, `owner_id`, `conversation_id`, `operation_id`,
`revision`, `count` and `exp`; it has no ids, because the pending
`ContextOperation` row owns them. The restore token carries `v`,
`kind: "restore"`, `owner_id`, `conversation_id`, `revision`, `operation_id` and
`exp`; it has an operation id but no count. All three tokens sign `owner_id`,
`conversation_id` and `revision`, so a later confirmation must still match them
(`test_another_owner_cannot_use_the_proposal_token`).

**One pending question at a time.** A new memory request and any unrelated
utterance both supersede the pending proposal
(`test_a_new_memory_request_disarms_the_previous_proposal`,
`test_an_unrelated_turn_disarms_the_pending_proposal_so_a_later_yes_changes_nothing`).
`commands.py` documents the rule: "Consent is one-shot: a pending proposal
answers only the very next turn, so a later 'yes' to some other question can
never apply it."

**Replays are idempotent.** The same request id returns the stored
`CommandResult` for preview and confirmation; `_finish_pending` is a conditional
update, so two concurrent confirmations keep the first response
(`test_replaying_the_same_yes_does_not_hide_twice`,
`test_double_yes_keeps_the_first_response`,
`test_finish_pending_never_overwrites_an_already_resolved_row`).

**Missing secret fails closed, but the guard order differs.** `propose_exclusion`
and `propose_restore` check the secret first and always return `UNSUPPORTED`
without it. `hide_target` instead runs the target guard, replay, candidate gather
and budget/candidate guard before it checks the secret, so it returns
`MEMORY_TARGET_UNSPECIFIED` or `MEMORY_TARGET_NOT_FOUND` before reaching
`UNSUPPORTED`; `UNSUPPORTED` is returned only once it has a hideable candidate.
`_apply_pending` treats a missing secret or an invalid token as stale; nothing is
written.

**Budget notes are protected.** A budget-classified memory is never swept up by
a topic or chat hide; it is kept and announced before the question and can only
be hidden by exact id or full-content authority
(`test_chat_scope_keeps_a_budget_note_out_of_the_clear`,
`test_currency_words_alone_do_not_forbid_exclusion`). The code comment:
"Budget records may be removed only by exact id or full content authority, never
by a topic substring or a chat sweep."

**Scope isolation is per memory scope.** Another conversation's
conversation-scoped memories are never hidden or restored from this
conversation: the topic search runs through `visible_in`, the chat scope reads
only this chat's conversation-scoped rows, `_undo_memory_list` loads and restores only
ids visible here, and undo pages past newer foreign hides rather than quoting
them. Global memories are visible everywhere, so a topic-scope hide can hide a
global memory through `search_all_memories`, and `_undo_memory_list` restores
any visible row including a global one. A global hide is therefore memory-level,
not conversation-level, and the memory stays hidden in every chat once it
applies (`tests/test_memory_hide_topic.py`,
`tests/test_voice_memory_exclusion.py`). The undo test names also cover other
owners, other chats, paging past more foreign hides than one scan page, and
restore speech.

**Lock order.** `_apply_hide_topic` takes the conversation lock before the
per-owner memory lock. The comment explains that this is the same order every
erase/write path uses, so a concurrent delete and this hide cannot interleave,
and that `key_share` keeps a child insert's foreign-key check from deadlocking
with the row lock. `test_confirm_takes_the_conversation_lock_before_the_owner_memory_lock`
asserts the order.

**Undo is conditional, not locked.** `_undo_memory_list` and `unhide_memory`
update only rows still `hidden`, so a concurrent delete is counted as deleted or
unavailable rather than resurrected. A partially restored bulk hide keeps the
remaining ids undoable and becomes `undone` only when every id is accounted for
(`test_cross_chat_undo_leaves_the_hiding_chats_list_operation_undoable`).

**Deleted facts are never quoted.** The deletion path scrubs a pending payload;
restore speech and stored responses exclude erased content. The erased-key rule
in `_record_pending` carries the comment: "A fully erased hide keeps its audit
row but frees this request key so the same request id can be previewed again
instead of colliding with the unique index."

**Bulk hides are bounded.** `HIDE_CHUNK_SIZE` keeps a large hide bind-safe and
predictable; the code comment says a fixed chunk keeps it "bounded and
predictable".

**One operation row per request.** The hide operation row is the pending
proposal itself; confirming does not add a second hide row
(`test_zero_matches_is_honest_and_many_matches_preview_one_count_then_hide`).

## Tests

- `tests/test_voice_memory_exclusion.py` — signed and expiring proposals, apply
  once, undo, decline, expiry, owner isolation, one-shot consent, restore
  targeting, cross-chat isolation and scan paging.
- `tests/test_memory_hide_topic.py` — topic and chat scope, other owners and
  chats, lock order, chunking, deletion scrub, cross-chat undo, compare-and-set
  finish, erased-key reuse and memory modes.
- `tests/test_memory_recall_cases.py` — recall plus hide/undo cases.
- `tests/test_memory_postgres.py` — the same hide/confirm path on PostgreSQL.
- `tests/test_command_phrasing.py` — the empty-target guard and phrasings.
- `tests/test_command_statements.py`, `tests/test_finalized_commands.py`,
  `tests/test_voice_ui_commands.py`, `tests/test_action_transactions.py` —
  dispatcher and consent interactions; `resolve_confirmation` returning `None`
  means "not a command".
- `tests/test_forget_leak.py` — restating history dropped by the compiler after a
  hide.
- `tests/test_memory_visibility.py`, `tests/test_memory_scope_api.py` — status
  transitions and visibility predicates this module relies on.
