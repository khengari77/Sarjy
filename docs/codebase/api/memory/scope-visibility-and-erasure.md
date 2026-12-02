# Scope, visibility, temporary facts and erasure

This file covers which memories a reader may see (`services/memory_scope.py`),
the hide / unhide / permanent-delete lifecycle and the scrubbing of every stored
copy (`services/memory_visibility.py`), the per-owner lock that serialises writes
against erases (`services/memory_erasure_lock.py`), the temporary (per-chat)
write path and in-place promotion (`services/temporary_memory.py`), and chat
deletion (`services/conversation_delete.py`).

The central rule: a memory is either `global` (permanent, visible everywhere) or
`conversation` (temporary, visible only in its source chat). Readers apply that
rule in SQL *before* ordering, limiting or counting. Deletion is a tombstone that
keeps the row id (foreign keys stay valid) and wipes the content everywhere the
subsystem stores it.

## `services/memory_scope.py` — the one visibility predicate

> `apps/api/app/services/memory_scope.py`

| Symbol | Behaviour |
|---|---|
| `visible_in` (`:15`) | `visible_in(conversation_id: str \| None) -> ColumnElement[bool]`. `None` → `Memory.scope == SCOPE_GLOBAL`. Otherwise `scope == global OR (scope == conversation AND source_conversation_id == conversation_id)`. |
| `is_visible` (`:29`) | `is_visible(scope: str, source_conversation_id: str, conversation_id: str \| None) -> bool`. The same rule in Python for an already-loaded row (tests and defensive re-checks; never a substitute for the SQL). |

`SCOPE_GLOBAL = "global"` and `SCOPE_CONVERSATION = "conversation"`
(`domain/contracts.py:207-208`).

Invariants (module docstring):

- Every reader that selects, counts, walks or compares memory rows applies
  `visible_in` **in SQL**, before `ORDER BY` / `LIMIT` / `COUNT`, so a window is
  never filled with rows the reader may not see.
- It fails closed: with no conversation only global memories are visible. A
  caller that really means "everything this owner has" (the management panel)
  must say so by **not calling it**, never by passing `None`.

Tests: `tests/test_memory_scope.py` (SQL and Python agree; global everywhere,
temporary only in its own chat).

## `services/memory_erasure_lock.py` — the erasure lock

> `apps/api/app/services/memory_erasure_lock.py`

`lock_owner_memories(db, owner_id) -> None` (`:15`) takes one per-owner
PostgreSQL advisory transaction lock:

- On a non-PostgreSQL dialect it returns immediately (SQLite serialises
  writers already).
- Key: the first 8 bytes of `sha256(f"memory-erasure:{owner_id}")` read as a
  signed big-endian integer; executes `SELECT pg_advisory_xact_lock(:key)`.
- The lock is held until the surrounding transaction ends, so a crash rolls
  back instead of leaking a session-level lock.

Invariant from the module docstring: **every erase and every committing write
takes this lock first**, in its own transaction, so on PostgreSQL they run one
after the other and each sees the other's committed state. Interleaved, a write
could commit erased text after the delete returned.

### Lock order

```mermaid
flowchart LR
    A["take the conversation row<br/>FOR NO KEY UPDATE<br/>(owned_conversation lock=True, key_share=True)"] --> B["lock_owner_memories<br/>(pg_advisory_xact_lock)"]
    B --> C["read / write memory rows"]
    C --> D["commit (releases both)"]
```

- The conversation row always comes first when a conversation is involved:
  `MemoryService._finalize`, `promote_temporary_memory`,
  `_reconcile_promotion_conflict`, `delete_conversation`,
  `delete_memory`'s callers and the capture write path all follow it.
- `key_share=True` is `FOR NO KEY UPDATE`: it excludes writers of the row but
  not foreign-key checks, which avoids a deadlock with a session inserting a
  child memory row.
- `delete_memory` itself takes the owner lock first and then a row lock, because
  it is not doing a conversation-scoped insert.

Tests: `tests/test_memory_capture.py::test_delete_and_every_committing_write_take_the_per_owner_lock_first`,
`tests/test_conversation_delete.py::test_delete_takes_the_conversation_row_lock_then_the_owner_lock`,
`tests/test_conversation_delete_postgres.py`.

## `services/memory_visibility.py` — hide, unhide, delete, scrub

> `apps/api/app/services/memory_visibility.py`

Purpose (module docstring): owner-scoped hide (memory-level, every
conversation, reversible, no consent), unhide, and permanent delete (a tombstone
with `status="deleted"` and content, subject and embedding wiped so foreign keys
stay valid). Both use `Memory.status`, a plain string. Delete is reachable only
from the authenticated UI route, never from voice or a model tool.

### Constants

| Constant | Value | Line |
|---|---|---|
| `ACTIVE` | `"active"` | `:39` |
| `HIDDEN` | `"hidden"` | `:40` |
| `DELETED` | `"deleted"` | `:41` |
| `HIDE_OPERATION` | `"memory_hide"` | `:42` |
| `UNHIDE_OPERATION` | `"memory_unhide"` | `:43` |
| `RESTORE_PROPOSAL` | `"restore_proposal"` | `:44` |
| `EXCLUDE_PROPOSAL` | `"exclude_proposal"` | `:45` |
| `SCRUBBED_OPERATION_TYPES` | `(memory_hide, memory_unhide, memory_auto_save, restore_proposal, exclude_proposal)` | `:46-52` |
| `_WORD` | `r"\w\u0610-\u061a\u064b-\u065f"` — word characters plus Arabic combining marks, which Python's `\w` does not count | `:248` |

### Types

| Symbol | Behaviour |
|---|---|
| `Erased` (`:55`, frozen dataclass) | What the scrubs need from a row whose content is about to be wiped: `id: str`, `content: str`, `request_key: str \| None`, `source_turn_id: str \| None`. `Erased.of(row: Memory)` (`:64`, classmethod) reads them before the wipe (the update synchronises the identity-map row and blanks its content). |
| `VisibilityResult` (`:69`, frozen dataclass) | `id: str`, `status: str`, `changed: bool`. |

### Status transitions

```mermaid
stateDiagram-v2
    [*] --> active: MemoryService write
    active --> hidden: hide_memory
    hidden --> active: unhide_memory
    active --> superseded: correction / retraction
    active --> deleted: delete_memory (full or quiet)
    hidden --> deleted: delete_memory (full)
    superseded --> deleted: delete_memory (full lineage)
    deleted --> [*]
```

`superseded` rows are history: no reader selects them except explicit panel
listing, and `delete_memory` erases the whole lineage. `hidden` and `deleted`
are additionally blocked by `memory_eligibility` in every conversation.

| Symbol | Behaviour |
|---|---|
| `_owned` (`:76`) | Owner-scoped row; `lock=True` adds `with_for_update()` and `populate_existing=True` (the row may have changed while waiting for the lock); missing → 404 `MEMORY_NOT_FOUND`. |
| `_transition` (`:87`) | `_transition(db, owner_id, memory_id, *, source, target)`. Already at `target` → `VisibilityResult(..., changed=False)`. `deleted` → 409 `MEMORY_DELETED`. Any other status ≠ `source` → 409 `MEMORY_NOT_AVAILABLE`. Conditional update on `(id, owner, status=source)`; when `rowcount != 1` it refreshes and returns `changed=False` if the row is now at the target, else 409 `MEMORY_NOT_AVAILABLE` — it never fakes success. |
| `hide_memory` (`:109`) | `active → hidden`. |
| `unhide_memory` (`:113`) | `hidden → active`. |

Both transitions are memory-level, not conversation-level: a hide applies in
every conversation (unlike a `ContextExclusion`). Tests:
`test_hide_is_idempotent_reversible_and_visible_in_the_list`,
`test_hide_applies_in_every_conversation`, plus panel hide/unhide/delete against
another chat's temporary memory.

### Lineage and tombstone helpers

| Symbol | Behaviour |
|---|---|
| `_lineage` (`:117`) | The row plus every earlier version it corrected, walking `supersedes_id` backwards; stops on a missing row or a cycle (a `seen` set). Used by delete and by `conversation_delete`. |
| `_tombstoned_request` (`:134`) | Keeps only the lookup keys a replay reads: `{"scrubbed": True, "proposal": {"confirmation_id"?, "confirmation_revision"?, "scrubbed": True}, "decision"?}`. Drops the proposal text and the signed token. |
| `_tombstoned_snapshot` (`:149`) | `{confirmation_id, confirmation_revision, scrubbed: True}` for a turn snapshot's stored proposal. |
| `_request_memory_id` (`:157`) | `result["response"]["memory"]["id"]`, or `None`. |
| `_norm` (`:163`) | Collapse whitespace + casefold; `""` for a non-string. |
| `_text_variants` (`:251`) | For each non-blank text: the plain form, both JSON-escaped forms (`ensure_ascii` true and false) and the `"text":<json>` forms. This is how a fact can be found inside a stored prompt. |
| `_without` (`:262`) | Recursively removes each needle as a whole run, longest first, using `_WORD` boundaries — never inside a longer word ("male" leaves "female"). Handles strings, lists and dict values. |
| `_rehashed` (`:275`) | When a snapshot has a `messages` list, recomputes `prompt_sha256(messages)` and updates `canonical_prompt_sha256` and the same key inside `manifest` when present; `KeyError`/`TypeError` leaves it unchanged. |
| `_without_deleted_envelopes` (`:292`) | Recursively blanks the `text` of any dict whose `id` is in the deleted set (an id match, never a text match). |
| `_journaled_previous_texts` (`:304`) | The earlier text of a promoted or replaced row, from `ContextOperation.payload.previous_content` where `memory_id` is deleted, and from `MemoryCaptureDecision.result.previous_content` where `result.memory.id` is deleted. |
| `_has_deleted_id` (`:325`) | Recursive: a dict key `id`/`memory_id` (or a list element) equal to a deleted id. |
| `_contains_needle` (`:338`) | Recursive substring test over strings, lists and dict values. |
| `_scrubbed_operation_response` (`:391`) | A `CommandResult(kind=UNCHANGED, spoken="Some of those memories were deleted. Nothing was changed.", detail="MEMORY_SCRUBBED")`, preserving `request_id` when it is a string else `"scrubbed"`. |

### Scrub passes

| Symbol | Behaviour |
|---|---|
| `_scrub_proposals` (`:167`) | Scans **all** the owner's `MemoryWriteRequest` rows. A row belongs when its bound memory id (`response.memory.id`) is deleted, or (only with `include_text_matches`) it is unbound (`bound is None`) and its `proposal.text` normalises to a deleted text. Adds the proposal's `confirmation_id` and the row's `request_key` to the returned keys; replaces `result` with the tombstone; clears `embedding`; sets `state in {"proposed","claimed"} → "discarded"` so a confirm that finishes later cannot write the fact back. |
| `_scrub_decisions` (`:207`) | Every decision whose `confirmation_id` is in the proposal keys **or** whose `result.memory.id` is deleted → `result = {"status": "discarded", "memory": None, "scrubbed": True}`, `outcome="discarded"`, `lease_id=None`, `lease_expires_at=None`. The result is tested after the ownership test because an `applying` decision has `result = NULL`. |
| `_scrub_turns` (`:227`) | For the erased rows' source turns (owner-scoped through `Conversation.owner_id`), a stored `snapshot["memory_proposal"]` whose `confirmation_id` is in the keys is replaced with `_tombstoned_snapshot`. |
| `_scrub_tool_calls` (`:348`) | Completed tool calls of the owner (joined through `Turn`/`Conversation`); `result` becomes `{"scrubbed": True}` when it carries a deleted id, or (full erasure only) a text variant. |
| `_scrub_snapshots` (`:369`) | No ids → return. Needles = text variants of the texts plus `_journaled_previous_texts`. Loads the owner's turns whose stored snapshot text **contains any deleted id** (SQL `LIKE`), blanks matching envelopes by id, removes needles, and rehashes **only when changed**. |

### `scrub_copies`

`scrub_copies(db, owner_id, erased: list[Erased], *, include_text_matches: bool = True) -> None`
(`:402`) wipes every stored copy of the facts being tombstoned; `delete_memory`
and `undo_change` both call it. Order:

1. `delete_terms` for the ids (terms are derived copies and leave in the same
   transaction).
2. `MemoryWriteRequest` rows with any erased `request_key` → `embedding=None,
   result=None`.
3. `_scrub_proposals` → `proposal_keys`.
4. `_scrub_decisions`.
5. `_scrub_turns`.
6. `_scrub_snapshots`.
7. `_scrub_tool_calls`.
8. `ContextOperation` rows of the owner whose `command_type` is in
   `SCRUBBED_OPERATION_TYPES`:
   - a payload `memory_ids` list: skip when none match; remove the ids; drop
     `query`, `previous_content` and `previous_subject`; `count = max(remaining,
     old count)`; `erased_count += erased_in_list`; `scrubbed = True`; a generic
     response when some remain, else the response is removed and the outcome
     becomes `"deleted"` when it was `applied`/`proposed` and the type is
     `memory_hide` or `memory_auto_save`.
   - a payload `memory_id` in the erased ids: the payload becomes
     `{memory_id, scrubbed: True}` (keeps the id for audit, drops the text);
     `applied` plus `memory_hide`/`memory_auto_save` → `outcome="deleted"`.
   - `restore_proposal`: when the spoken line contains the fact (or its first
     80 characters) the response is replaced with the generic one.

The quiet path (`include_text_matches=False`, used by cap eviction, duplicate
retirement and a promotion undo after its chat vanished) may only touch rows
bound to this memory id: never another chat's unbound proposal and never the
proposal being resolved at the same time.

### `delete_memory`

`delete_memory(db, owner_id, memory_id, *, scrub_proposals=True, conversation_id=None, expected_version=None) -> VisibilityResult`
(`:473`).

1. `lock_owner_memories(db, owner_id)` **first**: a write committing for this
   owner finishes before the delete reads anything, and a write that starts
   after waits and then sees the discarded proposal (its commit guard refuses
   it).
2. `_owned(..., lock=True)`; an already `deleted` row returns
   `changed=False`.
3. **Quiet path** (`scrub_proposals=False`): conditions are `id`, owner,
   `status=active`; plus `scope=conversation AND source_conversation_id =
   conversation_id` when a conversation is given; plus `version =
   expected_version` when pinned. `Erased.of(row)` is captured before the
   `UPDATE`; the update sets `deleted`, `content=""`, `subject=None`,
   `embedding=None`, `updated_at`. `rowcount != 1` returns
   `VisibilityResult(memory_id, row.status, False)` — a concurrent promotion may
   have made the row permanent, and the quiet path must not wipe it. Otherwise
   `scrub_copies(include_text_matches=False)` and `changed=True`.
4. **Full path**: `chain = _lineage(row)`; every row in the chain is erased
   (status/content/subject/embedding) by id and owner; `scrub_copies` with text
   matching; `changed=True`. The full path walks the entire lineage, so a
   130-version correction chain is erased in full (tested).

Tests: `tests/test_memory_visibility.py` (idempotent tombstone,
content+embedding+terms+ledger wiped, hidden/deleted surfacing nowhere, a chain
over 130 versions, another chat's temporary row, scrub of a pending restore, no
model tool can delete), `tests/test_forget_leak.py`,
`tests/test_memory_capture.py` (proposal copies, stored compiled prompts,
decision leases, prompt digests, whole-word and Arabic-mark matching, a proposal
left claimed by a crash), `tests/test_temporary_memory.py` (quiet vs bound
proposals, quiet tombstone against a promotion race).

<a id="temporary-facts"></a>

## `services/temporary_memory.py` — conversation-scoped facts

> `apps/api/app/services/temporary_memory.py`

Purpose (module docstring): the key facts of one conversation, saved
automatically with no consent step. Always on regardless of the permanent-memory
mode, never embedded (lexical index only), and a row dies with its conversation.
This is the write path only; it never writes a `ContextOperation`. Safety floor
before any write: a credential, an ID/card/phone number, an email or referential
text is refused; a permanent fact with the same subject or content wins.

### Constants and outcome vocabulary

| Constant | Value | Line |
|---|---|---|
| `MAX_TEMPORARY_CHARS` | `200` | `:32` |
| `MAX_TEMPORARY_SUBJECT_CHARS` | `120` | `:33` |
| `MAX_TEMPORARY_PER_CHAT` | `30` | `:34` |
| `_EMAIL` | `[\w.+-]+@[\w-]+(?:\.[\w-]+)+`, Unicode | `:38` |

`TemporaryFactOutcome` (`:41`, `StrEnum`): `WRITTEN = "written"`,
`REPLACED = "replaced"`, `DUPLICATE = "duplicate"`,
`SKIPPED_PERMANENT = "skipped_permanent"`, `SKIPPED_HIDDEN = "skipped_hidden"`,
`REJECTED = "rejected"`, `CHAT_GONE = "chat_gone"`, `CONFLICT = "conflict"`.

`TemporaryFactResult` (`:52`, frozen dataclass): `outcome:
TemporaryFactOutcome`, `memory: MemoryResult | None = None`.

### Types

| Symbol | Behaviour |
|---|---|
| `_NoEmbedding` (`:58`) | The embedder passed to `MemoryService` for temporary rows; `embed` raises `RuntimeError("temporary memories are lexical only")`. A call here is a bug, not a fallback. |
| `PromotionConflict` (`:65`) | An `HTTPException` with status 409 and detail `{"code": "MEMORY_PROMOTION_CONFLICT"}`: the temporary row changed before it could be promoted. |

### Functions

| Symbol | Behaviour |
|---|---|
| `_clean_text` (`:72`) | Must be a `str`; strips; rejects empty, longer than `MAX_TEMPORARY_CHARS`, or not `isprintable()` (so embedded newlines and tabs are refused). |
| `_rejected` (`:81`) | The safety floor: `classify_sensitivity(text) is CREDENTIAL`, or `has_long_number`/`looks_like_phone`, or an email match, or `is_referential`. |
| `_request_key` (`:92`) | `f"memtemp:{turn_id}:{sha256(text)[:16]}"`, truncated to 100 characters. |
| `_active_temporary` (`:97`) | Newest active temporary row of this chat (optionally narrowed to one `subject`). |
| `_normalized` (`:109`) | Collapse whitespace + casefold. |
| `_hidden_collision` (`:113`) | True when the owner has a `hidden` or `deleted` row (global, or temporary from this chat) whose stored subject equals the subject, whose normalised content equals the content, or whose stored subject is NULL and whose `resolve_subject(stored_content)` equals the subject. A hidden fact must never come back. |
| `_enforce_cap` (`:142`) | Loop while the active temporary count exceeds `MAX_TEMPORARY_PER_CHAT`: take the oldest row other than `keep_id` and `delete_memory(..., scrub_proposals=False, conversation_id=…)`, then commit. Any failure is logged and **swallowed** — the fact is already committed, a cap overrun is preferable to failing the producer, and the next write retries. |
| `_embed_promoted` (`:188`) | Best effort after the promotion commits: embed the content and conditionally update where `id`, owner, `version`, `active`, `global` and `embedding IS NULL` still match. Failures are logged, never raised. |
| `promote_temporary_memory` (`:215`) | Promote one active temporary row to a permanent row **in place**; see below. |
| `_precheck` (`:278`) | Returns an outcome when no write is needed: a replayed completed `MemoryWriteRequest` with a result → `WRITTEN` (idempotent retry); `_hidden_collision` → `SKIPPED_HIDDEN`; an active global row with the same subject or the same lowercased content → `SKIPPED_PERMANENT`; an active temporary row of this chat with the same content → `DUPLICATE` with that memory; else `None` ("may write"). |
| `write_temporary_fact` (`:336`) | `write_temporary_fact(db, *, owner_id, conversation_id, turn_id, text, subject) -> TemporaryFactResult`; see below. |

### `write_temporary_fact`

1. `_clean_text` fails or `_rejected` → `REJECTED`. A provided subject must be
   a `str`; a stripped subject longer than `MAX_TEMPORARY_SUBJECT_CHARS` or
   rejected → `REJECTED`.
2. `resolved_subject = provided or resolve_subject(cleaned)`.
3. `key = _request_key(turn_id, cleaned)`; `MemoryService(db, _NoEmbedding())`
   (so `db` may be a session, factory or engine).
4. `owned_conversation`: a 404 → `CHAT_GONE`; other errors raise.
5. `_precheck`; return its outcome when it is not `None`.
6. Find the active temporary row of the resolved subject.
7. Found → `correct_memory(target.id, target.version, cleaned, key,
   source_turn_id=turn_id, conversation_id=…, scope=CONVERSATION,
   subject=resolved_subject, embed=False)` → `REPLACED`. Not found →
   `create_memory(..., scope=CONVERSATION, subject=resolved_subject,
   embed=False)` → `WRITTEN`.
8. `HTTPException` 404 → `CHAT_GONE`; 400/403/409/422 → `CONFLICT` (a
   concurrent replace or delete is an expected outcome, not a producer crash);
   anything else raises.
9. `WRITTEN` only → `_enforce_cap`.

The explicit `scope=CONVERSATION, embed=False` matters: `correct_memory` would
otherwise embed a global row, and a plain correction would create a new row
instead of keeping the scope.

### `promote_temporary_memory`

`promote_temporary_memory(db, *, owner_id, conversation_id, memory_id, expected_version, content=None, subject=None, embedder=None, guard=None) -> MemoryResult`
(`:215`) is the only in-place scope change: same id, `version + 1`, no
superseded row.

- Builds `MemoryService(db, embedder or _NoEmbedding())`; the promotion runs in
  its **own** transaction derived from `db`'s engine. The caller's session is
  not used for the promotion `UPDATE` (relevant to `_replace_or_promote`, which
  still uses `db` afterwards to retire rows).
- One transaction: `owned_conversation(lock=True, key_share=True)` **then**
  `lock_owner_memories`; optional `guard`.
- Values: `scope="global"`, `version = Memory.version + 1`, `updated_at`,
  and `embedding=null()` (never inherit a stale embedding from different text).
  With `content`, also `content` and `subject = subject or resolve_subject(content)`;
  with only `subject`, set it.
- The conditional `UPDATE` requires id, owner, `active`, `conversation` scope,
  source chat and `expected_version`; `rowcount != 1` → `PromotionConflict`.
- With `content`: `delete_terms` then `write_terms` re-index the corrected text.
- Re-reads with `populate_existing` and returns the result; after the
  transaction `_embed_promoted` runs.

Tests: `tests/test_temporary_memory.py` (the whole file),
`tests/test_memory_postgres.py` (temporary fact written and erased with its
chat, promotion happy path/stale version, two concurrent promotions),
`tests/test_memory_scope_api.py` (a legacy correct keeps a temporary fact
temporary).

**Gotchas**

- The temporary writer calls `MemoryService.correct_memory`, whose default
  embed rule would embed a global row, so it passes `embed=False` and
  `scope=CONVERSATION` explicitly.
- `promote_temporary_memory` is the only in-place scope change; `correct_memory`
  alone creates a new permanent row.
- The cap is enforced after the fact is committed, and its failure never fails
  the write.

## `services/conversation_delete.py` — erasing one chat

> `apps/api/app/services/conversation_delete.py`

Purpose (module docstring): foreign keys to `conversations.id` are NOT
NULL/NO ACTION, so rows stay; the conversation is marked deleted and its text is
blanked. Temporary memories are tombstoned like `delete_memory`; global facts
that merely came from this chat survive.

`DELETED_TITLE = "Deleted conversation"` (`:34`).

| Symbol | Behaviour |
|---|---|
| `_temporary_memories` (`:37`) | Temporary rows of this chat with `status != deleted`, plus each row's `_lineage` members that are owner-scoped, temporary and not deleted; deduplicated by id. A global fact in the same chain is deliberately left alone. |
| `_refuse_active_call` (`:60`) | Any `VoiceSession` for the chat and owner with a live call (`call_is_live(status, expires_at, now)`) → 409 `CONVERSATION_ACTIVE`. |
| `_surviving` (`:73`) | Which of the given memory ids still exist (not tombstoned) for the owner. |
| `_blank_conversation_text` (`:84`) | Deletes the `ContextSnapshot` rows whose `turn_id` is one of the chat's turns; deletes the owner+conversation `ContextExclusion` rows; sets `Turn.text = ""` and `Turn.snapshot = None` for the chat; sets `ToolCall.result = None` for those turns; then, per `ContextOperation` of the chat, an `AUTO_SAVE` row whose `memory_id` still survives keeps its payload but drops `previous_content`/`previous_subject` (the journal entry of a fact that outlives the chat stays undoable; text from this chat leaves), and every other payload becomes `{"kind": <old kind>, "scrubbed": True}`. |
| `delete_conversation` (`:114`) | `delete_conversation(db, *, owner_id, conversation_id) -> None`: `owned_conversation(lock=True, include_deleted=True, key_share=True)`, then `lock_owner_memories` (conversation row, then owner lock). An already deleted conversation returns immediately (idempotent). `_refuse_active_call`; `_temporary_memories` tombstoned in bulk (`deleted`, content `""`, subject `None`, embedding `None`, `updated_at`) followed by `scrub_copies`; `_blank_conversation_text`; delete the conversation's `MemoryWriteRequest` and `MemoryCaptureDecision` rows; set `title=DELETED_TITLE`, `deleted_at`, `revision + 1`; commit. Any `BaseException` rolls back and re-raises. |

Ordering matters: the conversation row lock is taken before the owner lock, the
live-call check runs after both, and the temporary memories are scrubbed before
the turns, so no stored prompt keeps a fact whose row is already gone.

Tests: `tests/test_conversation_delete.py` (idempotent, owner-scoped, hidden
rows, every stored copy erased via a metadata-wide marker scan, global memory
survives and stays readable, a live call refused then allowed, late worker
writes and titles cannot repopulate, lock order, temporary lineage erased but
global not, temporary fact from the temporary service scrubbed, global still
correctable after its chat is deleted, a surviving global journal stays undoable
while a temporary one is scrubbed, finalize takes the shared conversation lock,
promotion text removed from snapshots, journal previous content blanked in a
real snapshot shape), `tests/test_conversation_delete_postgres.py` (delete waits
for a shared writer; no deadlock with a memory write holding the owner lock).

## `services/account_reset.py` — a full account reset

> `apps/api/app/services/account_reset.py`

Owner, 2 Dec: "a full reset button with a confirmation. The button resets your
account as if it's new." Unlike a conversation delete this is a real row
deletion: every row the owner has goes, except the login (`identities`,
`accounts`, `account_sessions`) and `usage_windows` (the spend and rate limit,
which a reset must not refill).

| Symbol | Behaviour |
|---|---|
| `_refuse_live_call` (`:42`) | Any of the owner's `VoiceSession` rows with a live call (`call_is_live`) → 409 `CALL_ACTIVE`, so the worker never writes into rows being deleted. |
| `reset_account` (`:49`) | `reset_account(db, *, owner_id) -> None`: `lock_owner_memories`, `_refuse_live_call`, then deletes children before parents (foreign keys are NO ACTION): context exclusions, memory terms, memories (their `supersedes_id` chain is cleared first), context operations, capture decisions, write requests, setting write requests and revisions, user settings, Wordle guesses and games, the tool calls, context snapshots and turn metrics of the owner's turns, context revisions, turns, voice sessions, conversations; commits. Any `BaseException` rolls back and re-raises. |

Missing settings fall back to defaults on read, and the next settings write
recreates the row, so the account behaves exactly like a new one.

Tests: `tests/test_account_reset.py` (every owned table emptied for the owner
only while another owner keeps everything; still signed in with an empty chat
list; 409 during a live call; 422 without the exact `{"confirm": "RESET"}`; 401
without a session) and `tests/test_account_reset_postgres.py` (a row in every
owned table, linked as in production including a correction chain, deleted on
PostgreSQL where foreign keys are enforced).

## Invariants and deliberate omissions

- **Delete is a tombstone, not a row deletion.** The id survives so foreign keys
  remain valid; the content, subject, embedding and every derived copy are
  wiped.
- **A hide is memory-level**, so it applies in every conversation and blocks the
  fact through the exclusion lineage; a context exclusion is conversation-level.
- **No voice or model path can delete.** A model may only propose a hide
  (previewed, reversible); see
  [search-and-tools.md](search-and-tools.md#model-facing-tools).
- **The quiet delete never text-matches unbound proposals**, so it cannot wipe
  another chat's pending fact or the proposal being resolved now.
- **Temporary memory is independent of the memory mode**: `off` does not stop
  the temporary writer or the producer.
- **The cap may be exceeded briefly.** Eviction failure is logged; the next
  write retries.
