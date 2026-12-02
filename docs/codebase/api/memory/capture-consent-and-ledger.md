# Consent, the decision ledger and the write paths

This file continues `services/memory_capture.py` from
[capture-and-proposals.md](capture-and-proposals.md): what a spoken "yes", a
browser Save or an `auto`-mode commit does. Consent is bound to the pair
`(confirmation_id, revision)`; one durable row per revision records the
decision and a fenced lease; the only code that touches a `memories` row is the
save/replace path, which writes through `MemoryService`
([direct-writes-and-embeddings.md](direct-writes-and-embeddings.md)) or promotes
a temporary row in place
([scope-visibility-and-erasure.md](scope-visibility-and-erasure.md#temporary-facts)).

> `apps/api/app/services/memory_capture.py`

## `confirm_memory` — the one consent entry point

`confirm_memory` (`:1256`) has the signature
`confirm_memory(db, memory_service, *, token, decision, owner_id, conversation_id, source_turn_id, secret) -> dict`
where `decision` is `save`, `replace` or `discard` (the browser `resolve_proposal`
maps `decline` to `discard`).

```mermaid
sequenceDiagram
    participant R as "route (worker or /v1)"
    participant C as confirm_memory
    participant MWR as memory_write_requests
    participant MCD as memory_capture_decisions
    participant MS as MemoryService
    R->>C: token, decision
    C->>C: _verified (signature, owner, chat, expiry)
    C->>C: is_referential? → MEMORY_REFERENTIAL_CAPTURE
    C->>MWR: _resolved_proposal_response (terminal replay?)
    C->>MCD: read decision revision
    alt terminal decision exists
        C->>MWR: _finish_proposal + commit
        C-->>R: replayed response (idempotent)
    else
        C->>MWR: _ensure_proposal (insert_ignore)
        C->>MWR: _claim_proposal (proposed → claimed)
        C->>C: _apply_consent_decision
        alt effect committed
            C->>MWR: _finish_proposal (saved / discarded) + commit
        else observed failure
            C->>MWR: _release_proposal (claimed → proposed)
            C-->>R: raise the original error
        end
    end
```

Step by step, in code order:

1. Empty secret → `MEMORY_CAPTURE_NOT_CONFIGURED` (503). `_verified` proves the
   token. `is_referential(capture.text)` → `MEMORY_REFERENTIAL_CAPTURE` (422): a
   confirmation or rejection may never itself be stored as a bare reference.
2. The signed `source_turn_id` must be a non-empty string, else
   `PROPOSAL_INVALID` (400).
3. `_resolved_proposal_response` replays a terminal proposal outcome.
4. An existing decision row at this revision: an `applying` row with a live
   lease → `MEMORY_DECISION_IN_PROGRESS` (409, echoing its decision); an
   `applying` row whose lease has expired matches neither branch and falls
   through to the re-claim. Any non-`applying` outcome other than
   `awaiting_confirmation` → `_finish_proposal` with the matching state and the
   replayed response, commit, return. This is how a decided proposal is never
   resurrected by replaying its token (docstring).
5. `_ensure_proposal` + `_claim_proposal`; a failed claim rolls back and raises
   `MEMORY_PROPOSAL_RESOLVED` (409).
6. `_apply_consent_decision`; **any** exception releases the proposal claim and
   re-raises. A crash is not an observed exception: it leaves the decision
   `applying`, and retries fail closed with 409.
7. `_finish_proposal` (`state = "discarded"` for a discard, else `"saved"`),
   commit, return the result.

## Consent dispatch

`_apply_consent_decision` (`:1344`) routes by decision:

| Branch | Behaviour |
|---|---|
| `discard` | `_discard`. |
| anything else | Must be `save` or `replace` (`INVALID_DECISION`, 422). |
| `replace` | Under `_advisory_subject_lock(db, owner_id, capture.subject)` → `_confirm_replace`. |
| `save` on a clarification revision (`_is_clarification`) | `_clarification_save`. **No advisory subject lock on this branch.** |
| `save` otherwise | Under the advisory subject lock → `_apply_consent` → `_write_consented`. |

`_apply_consent` (`:1530`) is a forwarder to `_write_consented`.

### Clarification revisions

`_clarification_save` (`:1413`) requires `target_id` as a `str` (a memory id)
and `target_version` as an `int` from the payload, else `PROPOSAL_INVALID`
(400), and delegates to `_recover_clarification`.

`_recover_clarification` (`:1441`) treats a clarification as consent for **one
replacement, not a fresh save**. It reports an already committed effect:

- an active row with exactly this content whose `supersedes_id` is the target →
  `{"status": "corrected", "memory": …}` and the decision is recorded;
- for a negated capture, the target `superseded` at `target_version + 1` →
  `{"status": "retracted", "memory": None}` and the decision is recorded.

Anything else is `MEMORY_FRESH_CONFIRMATION_REQUIRED` (409). Tests:
`test_missing_confirmation_state_cannot_save_a_rev2_token`,
`test_rev2_save_recovers_only_a_committed_effect`.

### Replace confirmation

`_confirm_replace` (`:1488`) requires the integer target from the payload, else
`CONFIRMATION_STALE` (409). When a decision row exists: a live `applying` lease
or a different decision → `MEMORY_DECISION_IN_PROGRESS` (409); a non-awaiting
outcome → `DECISION_ALREADY_FINAL` (409); an awaiting row with a different
target id or version → `CONFIRMATION_STALE` (409). It then calls
`_replace_target(..., recovery_only=existing is None)`.

## The proposal claim (`memory_write_requests`)

This short-lived claim is separate from the decision lease. Row states used
here: `proposed`, `claimed`, `saved`, `discarded`.

| Symbol | Behaviour |
|---|---|
| `_ensure_proposal` (`:613`) | Rebuilds `{token, text: payload["content"], confirmation_id, confirmation_revision, question}` and calls `record_proposal`. A token first seen at confirmation time is therefore persisted before the claim. |
| `_claim_proposal` (`:624`) | `_claim_proposal(db, *, owner_id, confirmation_id, decision) -> bool`. Only `proposed`/`claimed` rows are claimable. A row already claimed by the same decision may be retried; a different decision may take over only when the stored `claimed_at` is stale (`_claim_stale`). Performs an optimistic `UPDATE … WHERE state = <read state> AND updated_at = <read value>` to `state="claimed"` with merged `claimed_decision`/`claimed_at`; commits; returns `rowcount == 1`. |
| `_claim_stale` (`:661`) | True when `claimed_at` is more than **30 s** old; an unparseable timestamp is stale. |
| `_finish_proposal` (`:668`) | `UPDATE … WHERE state = "claimed"` → the terminal state, `updated_at`, and a result of the stored proposal result plus `decision` and `response`. Never overwrites a terminal row. |
| `_proposal_result` (`:690`) | The stored `result` dict of the proposal row, or `{}`. |
| `_release_proposal` (`:700`) | Conditional `claimed → proposed`, commit. |
| `_resolved_proposal_response` (`:713`) | `None` unless the row state is `saved`/`discarded`. A scrubbed result returns `{"status": "discarded", "memory": None, "idempotent": True}`; a matching stored `decision` with a dict `response` returns `{**response, "idempotent": True}`; otherwise `MEMORY_PROPOSAL_RESOLVED` (409). |

## The decision ledger (`memory_capture_decisions`)

One row per `(confirmation_id, revision)`. `decision` is one of `save`,
`discard`, `replace`, `clarify`; `outcome` is `awaiting_confirmation`,
`applying`, `saved`, `corrected`, `retracted` or `discarded`; `TERMINAL_OUTCOMES`
are the last four.

| Symbol | Behaviour |
|---|---|
| `_decision` (`:735`) | Reads one revision, owner-scoped, `populate_existing=True` (so a refresh always hits the database); `lock=True` adds `with_for_update()`. |
| `_decision_values` (`:751`) | Builds the row values: `confirmation_id`, `revision`, `owner_id`, `conversation_id`, `token_hash = sha256(token)`, `decision`, `outcome`, `target_id`/`target_version` (the live `target` row wins over the payload), `result`, `lease_id`, `lease_expires_at = lease_expiry()` when a lease is given, `created_at`, `expires_at = ISO(payload["exp"])`. |
| `_replay_response` (`:781`) | Returns `{**row.result, "idempotent": True}` only for the same decision (and, for `replace`, the same `target_id`); otherwise `DECISION_ALREADY_FINAL` (409, with `outcome`). |
| `_claim_decision` (`:791`) | `_claim_decision(db, *, payload, owner_id, conversation_id, token, decision, target=None) -> _Claim \| None`, up to **3** attempts; see below. |
| `_require_lease` (`:907`) | Refuses unless `lease_id` is non-`None`, the row exists, `outcome == "applying"`, the lease id matches and the lease has not expired (`MEMORY_LEASE_LOST`, 409). With `lock=True` it re-reads the proposal row and raises `MEMORY_LEASE_LOST` when it is `discarded` or scrubbed — a delete that ran first. Only the transaction that commits the effect may pass `lock=True`: locking the same row from the caller's long-lived session would wait on itself. |
| `_release_claim` (`:937`) | Fenced on `(outcome="applying", decision, lease_id)`. `awaiting=True` restores `awaiting_confirmation` with `decision="clarify"`, `result=None` and a null lease; otherwise it deletes the `applying` row. Commits. |
| `_apply_decision_row` (`:983`) | For an in-memory `applying` row: a different decision is `DECISION_ALREADY_FINAL` (409), the same decision copies `values` onto the row (`None` return, so the caller commits). A terminal row with the same decision replays its `result`; anything else is `DECISION_ALREADY_FINAL`. |
| `_fenced_receipt` (`:996`) | Turns `applying` into a receipt only for the lease owner: a different decision is `DECISION_ALREADY_FINAL`; a conditional `UPDATE … WHERE outcome="applying" AND lease_id = <lease>` that matches no row rolls back (when `commit`) and raises `MEMORY_LEASE_LOST`. |
| `_record_decision` (`:1030`) | Never overwrites a terminal receipt. Terminal outcomes clear `lease_id`/`lease_expires_at`. A missing row is inserted (with commit); an `IntegrityError` retries up to `attempt >= 2`, then re-raises. An `applying` row with a lease goes through `_fenced_receipt`; otherwise `_apply_decision_row` plus an optional commit. Returns `result` or `{"status": outcome}`. |

### `_claim_decision` in detail

1. No row: only `save`/`discard` may create one (`replace` returns `None`, and
   the caller handles recovery or refuses). Insert with `outcome="applying"` and
   a fresh uuid lease; commit; return `_Claim(lease_id=…)`. An `IntegrityError`
   means another request inserted first: roll back and retry.
2. Row `applying`: if the lease is live **or** the decision differs →
   `MEMORY_DECISION_IN_PROGRESS` (409, echoing the current decision). Otherwise
   an expired claim of the same decision is taken over by a conditional update
   keyed on the old `lease_id`; the new lease invalidates the previous holder's
   receipt.
3. Terminal outcome → `_Claim(replay=row)`.
4. Any other non-`awaiting_confirmation` outcome →
   `DECISION_ALREADY_FINAL` (409).
5. `awaiting_confirmation`: only `replace`/`discard` may proceed; a conditional
   update to `applying` with a lease.
6. Three failed attempts → `MEMORY_DECISION_IN_PROGRESS` (409).

```mermaid
stateDiagram-v2
    [*] --> awaiting_confirmation: _arm_clarification (decision "clarify")
    [*] --> applying: _claim_decision (save / discard)
    awaiting_confirmation --> applying: _claim_decision (replace / discard)
    applying --> awaiting_confirmation: _release_claim(awaiting=True)
    applying --> applying: takeover after lease expiry, same decision
    applying --> saved: fenced receipt
    applying --> corrected: fenced receipt
    applying --> retracted: fenced receipt
    applying --> discarded: fenced receipt / _discard
    saved --> [*]
    corrected --> [*]
    retracted --> [*]
    discarded --> [*]
```

The lease length is `LEASE_SECONDS = 120` (`services/leases.py:10`), longer
than the 20 s embedding timeout plus a short database write. Expiry is decided
by parsing the ISO timestamp (`lease_expired`), never by string comparison.
There is no poll loop: a takeover happens only when a retry observes the
expired lease.

## Contradiction detection

| Symbol | Behaviour |
|---|---|
| `_exact_content` (`:1110`) | Newest visible row whose `lower(content)` equals `capture.text.casefold()`; optional `status` and `source_turn_id` filters. |
| `_indexed_contradictions` (`:1131`) | `[]` when `capture.subject is None`; otherwise active, visible rows with the same `subject`, ordered `updated_at DESC, id`. Purely indexed. |
| `_contradictions` (`:1153`) | The indexed rows plus a deterministic paged scan of legacy `subject IS NULL` active visible rows (`id > last_id`, `LEGACY_SUBJECT_SCAN` = 500 per page). At `LEGACY_SUBJECT_SCAN_MAX` = 5000 without exhaustion it raises `MEMORY_CONTRADICTION_SCAN_INCOMPLETE` (409) — fail closed. Each candidate is re-parsed with `parse_capture` and kept only when its parsed subject equals the capture's. |
| `proposal_conflicts` (`:1200`) | Verifies the token and returns whether the proposal contradicts a saved fact. A contradiction changes what is stored, so every mode asks; a scan that cannot finish counts as a conflict (fail closed). A temporary row of this chat never counts: the producer kept it without asking, so the permanent save wins and `_write_consented` promotes it in place (same value) or the replace promotes it with the new text (different value; undo restores it). Caller: the worker's auto-save gate. |
| `_conflict_rows` (`:1770`) | The subset of rows whose parsed `value` differs **or** whose `negated` differs. A row that parses to the same value and negation is a duplicate, not a conflict. |
| `decided_proposal_token` | Re-signs a first proposal revision with Jev's contradiction verdict: `decided: True` plus `replace_id`/`replace_version` (both `None` to keep every saved fact). Refuses a clarification or a later revision, and a half-set target (`PROPOSAL_INVALID`). The background observer's only caller (owner, 2 Dec: Jev decides, not slots). |
| `_decided` | True when the signed payload carries `decided: True`. A clarification revision inherits it. |
| `_decided_conflicts` | Jev's target, still active, visible and at the signed version, as a one-row list; `[]` when Jev kept every fact; a changed or missing target raises `MEMORY_PROPOSAL_TARGET_CHANGED` (409) so nothing else is replaced. |
| `_same_fact_rows` | Active visible rows with the new fact's exact words, ignoring case and end punctuation (`rtrim(lower(content), '.!? ')`); a duplicate, so promoted or kept, never replaced. |
| `_previous_and_conflicting` | The `(previous, conflicting)` pair `_write_consented` works on: for a decided payload, `previous` = `_same_fact_rows` plus Jev's target and `conflicting` = Jev's target; otherwise `_contradictions` and `_conflict_rows` (the regex subject slot, still used by the spoken ask-mode path and the reply's tool). |

Legacy rows are paged because an old contradiction must not hide behind newer
unrelated rows; the hard cap is deliberate, so an incomplete scan asks the user
instead of saving a possibly contradictory fact.

## Discard

`_discard` (`:1207`) claims the revision for `discard`. `None` →
`MEMORY_DECISION_IN_PROGRESS` (409). A replay row → `_replay_response`. Else it
records `outcome="discarded"` with `{"status": "discarded", "memory": None}`.
Claiming before recording means a losing discard can never report `discarded`
when a concurrent save or replace owns the effect.

## The save path: `_write_consented`

`_write_consented` (`:1840`) is the whole save decision tree for a non-clarifying
`save`. It runs under the advisory subject lock.

```mermaid
flowchart TD
    A["key = _request_key(owner, proposed_turn, text)"] --> B["active_same = _exact_content(status=active)"]
    B --> C{"active_same exists<br/>and is not temporary?"}
    C -- yes --> C1["retire a visible temporary duplicate<br/>already_saved + record saved"]
    C -- no --> D["replay = _exact_content(source_turn_id=proposed_turn)"]
    D --> E{"replay exists<br/>and is not temporary?"}
    E -- yes --> E1["retire a visible temporary duplicate<br/>already_saved + record saved"]
    E -- no --> F["_previous_and_conflicting: Jev's target if decided,<br/>else _contradictions + _conflict_rows"]
    F --> G{"> 1 conflicting?"}
    G -- yes --> G1["MEMORY_MULTIPLE_TARGETS 409"]
    G -- no --> H{"exactly 1?"}
    H -- yes --> H1["_clarify → 409 MEMORY_CLARIFICATION_REQUIRED<br/>(rev N+1, target id/version)"]
    H -- no --> I["temporary = temporary or a temporary row in previous"]
    I --> J{"temporary and<br/>a permanent same-subject row?"}
    J -- yes --> J1["retire temporary<br/>already_saved + record"]
    J -- no --> K["_claim_decision(save)"]
    K --> L{"claim?"}
    L -- None --> L1["MEMORY_DECISION_IN_PROGRESS 409"]
    L -- replay --> L2["_replay_response"]
    L -- lease --> M["_require_lease"]
    M --> N["_promote_or_create with guard = _require_lease(lock=True)"]
    N --> O["record saved (+promoted) and return"]
    N -- exception --> P["_release_claim; re-raise"]
```

Supporting helpers:

| Symbol | Behaviour |
|---|---|
| `_temporary_in_chat` (`:1557`) | Returns the row when it is `scope == conversation` and its source conversation is this chat, else `None`. |
| `_retire_temporary` (`:1563`) | Quietly tombstones a temporary duplicate with `delete_memory(..., scrub_proposals=False, conversation_id=row.source_conversation_id)`: permanent memory wins, and an unbound proposal is never text-matched. |
| `_visible_temporary_duplicate` (`:1568`) | Newest active temporary row of this chat matching the content, or the subject when the capture has one. |
| `_permanent_successor` (`:1584`) | Returns `({"status": "already_saved", "memory": …}, [])` **only** when the permanent row parses to the same `value` and the same `negated`; otherwise `MEMORY_MULTIPLE_TARGETS` (409) listing the active global rows. Silently dropping the user's value or writing a second active fact of one subject are both treated as wrong. |
| `_promote_or_create` (`:1709`) | With a temporary row and no conflict: `promote_temporary_memory(expected_version, content, subject, embedder, guard)` → `(result, promoted=True, None)`. A `PromotionConflict` is reconciled by `_reconcile_promotion_conflict`; a handled response is returned, otherwise a normal permanent row is created with `create_memory` and the listed temporary ids are retired. With no temporary row: `create_memory` → `(result, False, None)`. |
| `_arm_clarification` (`:1779`) | Mints the revision `N+1` token and payload. With no decision at that revision it records `awaiting_confirmation` with `decision="clarify"` and the target; an existing non-awaiting decision is `DECISION_ALREADY_FINAL` (409). Returns `(token, revision)`. |
| `_clarify` (`:1809`) | Arms, then raises `MEMORY_CLARIFICATION_REQUIRED` (409) carrying `token`, `confirmation_id`, `confirmation_revision`, `target_id`, `target_version` and the `_replacement_question`. `auto_commit_memory` consumes this token to replace without asking. |

A permanent save over a temporary fact of the same chat **promotes that row in
place** (same id, `version + 1`, no superseded row), so the user's explicit
choice does not create a second row.

## Replace and retract

`_replace_target` (`:2166`) is the replace/retract orchestrator, entered with a
clarification token whose payload names the target and its version.

```mermaid
flowchart TD
    A["load target: active, owner, visible_in(chat)"] --> B["_replace_recovery"]
    B --> C{"recovered?"}
    C -- yes --> C1["record and return the recovered effect"]
    C -- no --> D{"target missing?"}
    D -- yes --> D1["TARGET_CHANGED 409"]
    D -- no --> E{"recovery_only<br/>(no awaiting row)?"}
    E -- yes --> E1["MEMORY_FRESH_CONFIRMATION_REQUIRED 409"]
    E -- no --> F{"version mismatch?"}
    F -- yes --> F1["TARGET_CHANGED 409 (before claiming)"]
    F -- no --> G["_claim_decision(replace, target)"]
    G --> H["_require_lease + write guard"]
    H --> I{"capture.negated?"}
    I -- yes --> I1["_retract_target: target superseded, version+1"]
    I -- no --> J["_replace_or_promote"]
    J --> K["record corrected (+promoted, previous_content/subject)"]
    H -- exception --> L["_release_claim(awaiting=True); re-raise"]
```

| Symbol | Behaviour |
|---|---|
| `_replace_recovery` (`:2121`) | Reports an effect that committed before its receipt: an exact active row whose `supersedes_id` is the target → `corrected`; or the target itself at `target_version + 1`, global and with the same content → `corrected` plus `promoted: True` (an in-place promotion has no superseded row); or, for a negated capture, a committed retraction → `retracted`. Each case records the decision. |
| `_committed_retraction` (`:1987`) | True when the target row is `superseded` at `target_version + 1`. A retraction creates no new row, so this bumped version is its receipt. |
| `_retract_target` (`:1993`) | Conditional update of the target (`active`, version matches) to `status="superseded"`, `version + 1`; no row → `TARGET_CHANGED` (409). Records the decision `replace`/`retracted` with `commit=False` under the lease, then commits; any `BaseException` rolls back and re-raises. Response: `{"status": "retracted", "memory": None}`. |
| `_replace_or_promote` (`:2039`) | A temporary target of this chat is promoted in place (this is how a spoken replace of a temporary fact becomes permanent while keeping its id) → `(result, True, None)`. A `PromotionConflict` is reconciled; a handled response is returned; otherwise the row is re-read in a fresh session and the call becomes `create_memory` when it is gone, foreign or inactive, else `correct_memory(current.version, scope=GLOBAL)`, retiring the listed temporary ids. A non-temporary target → `correct_memory(target_version, scope=GLOBAL)` → `(result, False, None)`. A `MEMORY_VERSION_CONFLICT` (409) is mapped to `TARGET_CHANGED` (409). |
| `_replace_write_guard` (`:1603`) | Returns an async `guard(session)` that runs `_require_lease(lock=True)` and then `_require_replace_conflict_free`, except for a Jev-decided payload: Jev chose one target, and another saved fact with the same regex slot is a separate fact that stays. It is passed into the write so the fence and the conflict check happen inside the write transaction. |
| `_require_replace_conflict_free` (`:1625`) | Re-runs `_contradictions` inside the write transaction, after the conversation and owner locks, excluding the target and keeping only global rows; any left → `MEMORY_MULTIPLE_TARGETS` (409). A temporary duplicate is reconcilable (it is retired); a second active permanent fact of the subject makes the replace ambiguous. |
| `_reconcile_promotion_conflict` (`:1652`) | Re-reads a row whose in-place update lost its race, in its own transaction with the conversation row lock then the owner lock, `populate_existing=True`. Missing → `({"status": "already_saved", "memory": None}, [])`. Hidden/deleted → `already_saved` with that row. Superseded → `_permanent_successor` when an active permanent row exists, else the ids of this chat's active temporary rows to retire. Not a temporary row of this chat → `already_saved`. An active permanent row → `_permanent_successor`. Active temporary rows → their ids; none → `already_saved`. |

## Error catalogue

Every refusal in this module is a `MemoryCaptureError(code, status, **details)`,
converted by the routes to `HTTPException(status, {"code": code, **details})`.

| Code | Status | Raised by |
|---|---|---|
| `MEMORY_CAPTURE_NOT_CONFIGURED` | 503 | `proposal_for_capture`, `pending_proposal`, `resolve_proposal`, `decide_pending_proposal`, `confirm_memory` |
| `PROPOSAL_INVALID` | 400 / 404 | `_verified` (400 signature/shape, 404 owner/chat/kind mismatch), `confirm_memory`, `_clarification_save` |
| `PROPOSAL_EXPIRED` | 409 | `_verified` |
| `INVALID_DECISION` | 422 | `resolve_proposal`, `decide_pending_proposal`, `_apply_consent_decision` |
| `MEMORY_PROPOSAL_NOT_FOUND` | 404 / 409 | `resolve_proposal`, `decide_pending_proposal` |
| `MEMORY_PROPOSAL_RESOLVED` | 409 | `_resolved_proposal_response`, `confirm_memory` |
| `MEMORY_PROPOSAL_STALE` | 409 | `_require_replace_target`, `_confirm_replace_decision` |
| `MEMORY_PROPOSAL_TARGET_CHANGED` | 409 | `_require_replace_target`, `_confirm_replace_decision` |
| `MEMORY_MULTIPLE_TARGETS` | 409 (with `targets`) | `_require_replace_target`, `_permanent_successor`, `_require_replace_conflict_free`, `_write_consented` |
| `MEMORY_OFF` | 409 | `resolve_proposal` |
| `MEMORY_SENSITIVE` | 409 | `resolve_proposal` |
| `MEMORY_REFERENTIAL_CAPTURE` | 422 | `confirm_memory` |
| `MEMORY_DECISION_IN_PROGRESS` | 409 | `_claim_decision`, `_discard`, `_write_consented`, `_replace_target`, `confirm_memory`, `_confirm_replace` |
| `DECISION_ALREADY_FINAL` | 409 | `_claim_decision`, `_replay_response`, `_apply_decision_row`, `_fenced_receipt`, `_arm_clarification`, `_confirm_replace` |
| `MEMORY_LEASE_LOST` | 409 | `_require_lease`, `_fenced_receipt` |
| `MEMORY_FRESH_CONFIRMATION_REQUIRED` | 409 | `_recover_clarification`, `_replace_target` |
| `CONFIRMATION_STALE` | 409 | `_confirm_replace` |
| `TARGET_CHANGED` | 409 | `_retract_target`, `_replace_target` |
| `MEMORY_CLARIFICATION_REQUIRED` | 409 (with `token`, `question`, `target_id`, `target_version`) | `_clarify` |
| `MEMORY_CONTRADICTION_SCAN_INCOMPLETE` | 409 | `_contradictions` |
| `MEMORY_NEEDS_CONSENT` | 409 | `auto_commit_memory` ([search-and-tools.md](search-and-tools.md#auto-save-and-undo)) |
| `MEMORY_PROMOTION_CONFLICT` | 409 | `PromotionConflict` ([scope-visibility-and-erasure.md](scope-visibility-and-erasure.md#temporary-facts)) |

## Invariants

- **The proposal row is authoritative.** A valid signature alone cannot write,
  and a decided proposal cannot be resurrected by replaying its token.
- **Terminal receipts are write-once.** `_record_decision`, `_fenced_receipt`
  and `_finish_proposal` update only `applying`/`claimed` rows.
- **Fencing is on the lease id.** A takeover replaces the lease, so the previous
  holder's receipt write and commit guard fail closed.
- **A crash is not a release.** `_release_claim` and `_release_proposal` run
  only for exceptions the process observed; an interrupted worker leaves
  `applying` and retries get 409.
- **Locks:** conversation row first (`key_share=True`), then the owner lock,
  inside the write transaction; the decision row lock only in the transaction
  that commits the effect.

## Tests

- `tests/test_memory_capture.py` — the full consent flow, concurrent
  confirms, save vs discard, replace vs discard, clarification retention,
  replay and terminal-state rules, lease takeover, legacy contradiction paging
  and the cap, commit guard refusing a discarded proposal.
- `tests/test_memory_capture_postgres.py` — cross-conversation create/correct,
  concurrent confirms, subject lock release at the transaction boundary, delete
  waiting for a committing write.
- `tests/test_memory_scope_api.py` — promotion, duplicates, cross-chat
  invisibility, already-saved retirement, replace target validation, multiple
  targets failing closed.
- `tests/test_memory_auto.py` — the auto replace path, which consumes
  `MEMORY_CLARIFICATION_REQUIRED`.
