# Search, tools, the producer and the journal

This file covers the lexical index and tokenizer (`services/memory_terms.py`),
the model-facing memory tools and recall (`services/memory_tools.py`), the
background producer of temporary facts (`services/memory_producer.py`), the
Jev observer's pure half (`domain/memory_observer.py`, wired into the background
service documented in [observer.md](observer.md)), and auto-save with its
journal and undo (`services/memory_auto.py`, `domain/memory_changes.py`). The
semantic-search entry point lives in `services/memory.py`; its full write path is
in [direct-writes-and-embeddings.md](direct-writes-and-embeddings.md).

## `services/memory_terms.py` — lexical terms and the index

> `apps/api/app/services/memory_terms.py`

Purpose (module docstring): one tokenizer used by the write path, the migration
backfill and the query, so an accented or diacritised spelling finds the same
fact. Terms are derived copies of memory content: every path that blanks or
tombstones content must also delete the matching `memory_terms` rows.

| Constant | Value | Line |
|---|---|---|
| `TERM_MAX_CHARS` | `64` | `:21` |
| `STOPWORDS` | English function words plus `chat`, `conversation`, `everything`, `remember`, `what`, `when`, `where`, `which`: `a, an, and, about, all, anything, are, as, at, be, but, by, chat, conversation, do, does, everything, for, from, get, has, have, i, in, is, it, its, me, my, of, on, or, please, remember, that, the, this, to, was, what, when, where, which, with, you, your` | `:23-72` |
| `REFERENTIAL` | `them, they, us, we, our, his, her, him, their, those, these, stuff, things, thing, something, anything, nothing, everything, one, ones` | `:75-98` |
| `_ARABIC_MARKS` | `r"[\u0610-\u061a\u064b-\u065f\u0670\u0640]"` (Arabic harakat, superscript alef, tatweel) | `:102` |
| `_TOKEN` | `[^\W_]+` with `re.UNICODE` — letters and digits, never the underscore, so `user_name` is two terms | `:104` |
| `CONTRACTION_FRAGMENTS` | `{ve, re, ll, d, m, s, t}` — apostrophe suffixes must never be indexed or searched | `:106` |

| Symbol | Behaviour |
|---|---|
| `terms_of` (`:109`) | `text → frozenset[str]`: NFKC + casefold, then NFKD, then drops every combining character (removes Latin accents such as `café → cafe` and Arabic harakat alike), strips `_ARABIC_MARKS`, tokenizes with `_TOKEN`, truncates each token to `TERM_MAX_CHARS`, and drops stopwords plus short contraction fragments. |
| `write_terms` (`:123`) | `write_terms(db, *, memory_id, owner_id, content) -> None`: inserts sorted `MemoryTerm` rows in the caller's transaction (called beside the memory insert). |
| `delete_terms` (`:130`) | `delete_terms(db, memory_ids) -> None`: deletes by de-duplicated ids. |
| `temporary_memories` (`:137`) | Every active temporary row of this chat, owner-scoped and not blocked by `blocked_memory_ids_select`; ordered `updated_at DESC, id`; returns `MemoryCandidate(id, content, source_turn_id, score=0.0, kind=classify(content))`. Used by the chat-scope forgetting preview. |
| `search_all_memories` (`:178`) | Uncapped lexical search: `wanted = terms_of(query) - REFERENTIAL`; a single character stays only when the whole query is that character; empty → `()`. Scores each memory by `count(distinct MemoryTerm.term)`, joining `MemoryTerm` on `memory_id` **and** `owner_id`, filtering owner, `status == "active"`, `visible_in(conversation)`, `id NOT IN blocked` and `term IN wanted`, grouped by memory id and ordered `score DESC, updated_at DESC, id`. Returns `MemoryCandidate`s with `score=float(matched)`. |

```mermaid
flowchart LR
    Q["query"] --> T["terms_of<br/>NFKC → casefold → NFKD → strip marks"]
    T --> W["minus REFERENTIAL<br/>drop single chars (unless whole query)"]
    W --> S["JOIN memory_terms on (memory_id, owner_id)"]
    S --> F["owner + active + visible_in(chat)<br/>+ id NOT IN blocked lineage"]
    F --> G["GROUP BY memory<br/>ORDER BY count(term) DESC"]
    G --> R["MemoryCandidate list"]
```

The exclusion/visibility filters run in SQL before grouping, so a window can
never hide a match. The index is written by `MemoryService._finalize` and
`promote_temporary_memory`, removed by `delete_terms` in every tombstone path,
and backfilled by the `0020_memory_terms` migration using the same `terms_of`.

Tests: `tests/test_memory_terms.py` (normalisation of accents, case, Arabic
diacritics, stopwords and contraction fragments; uncapped search beyond the old
window; recall budget and total; distinct-overlap ranking; visibility,
exclusion and status filters; terms written and removed; the single-letter
rule), `tests/test_backfill_memory_terms.py`.

<a id="model-facing-tools"></a>

## `services/memory_tools.py` — model-facing tools

> `apps/api/app/services/memory_tools.py`

Purpose (module docstring): the model supplies an untrusted `fact` or `query`;
code validates it with the same deterministic domain checks as the regex fast
path, then returns the existing signed proposal ("remember") or a counted forget
preview that hides globally. Nothing is saved or hidden here: consent arrives on
a later user turn. Recall is a read-only, owner-scoped lookup.

### Constants

| Constant | Value | Line |
|---|---|---|
| `RECALL_LIMIT` | `20` | `:32` |
| `RECALL_SNIPPET_CHARS` | `200` | `:33` |
| `RECALL_CHAR_BUDGET` | `6000` | `:34` |
| `NOT_SAVED_NOTE` | "Nothing has been saved yet. The application will now ask the user to confirm; do not say or imply it is saved, and do not add your own question." | `:36-39` |
| `FORGET_NOTE` | "The application handles this and will speak the exact line to the user (the preview asks once before anything changes, and a later undo brings it back). Do not add your own confirmation or question." | `:40-43` |
| `_SENTENTIAL_FORGET` | `\b(forget\|forgot\|forgotten\|don't\|do not)\b` | `:90` |
| `_ASK_WHAT_TO_FORGET` | `"Nothing was changed. Ask the user what they want forgotten."` | `:91` |

### Functions

| Symbol | Behaviour |
|---|---|
| `_snippet` (`:46`) | Collapses whitespace and truncates to `limit` with `…`. |
| `_already_saved` (`:51`) | Active, **non-temporary** (`scope != conversation`), visible rows; compares normalised whitespace + casefold **in Python**, because SQL `lower()` and `casefold()` differ. A hidden row deliberately does not count, so the user can be asked again. |
| `memory_propose_tool` (`:64`) | `memory_propose_tool(db, *, owner_id, conversation_id, turn_id, fact, secret, confirmation_id=None, retire_pending=True, judged=False) -> dict`. `parse_tool_fact` (or `judged_fact_capture` when `judged=True`, the observer's Jev-judged fact: shape checks only) → `{"status": "rejected", "error": "MEMORY_FACT_NOT_REMEMBERABLE", …}`; already saved → `MEMORY_ALREADY_SAVED`; otherwise `proposal_for_capture(..., confirmation_id=confirmation_id)`, `discard_pending` (one armed proposal at a time: a remember retires a pending forget), `record_proposal`, commit, and `{"status": "proposed", "proposal": …, "message": NOT_SAVED_NOTE}`. The optional `confirmation_id` fixes the proposal key so the observer can retry the same turn idempotently (`memobs:<turn_id>`). |
| `_searchable` (`:94`) | Terms minus `REFERENTIAL`; drops single characters unless the whole query is one; true when anything remains. |
| `memory_forget_tool` (`:102`) | `memory_forget_tool(db, *, owner_id, conversation_id, request_id, topic="", scope="topic", secret, search=None) -> dict`; see below. |
| `memory_recall_tool` (`:168`) | `memory_recall_tool(db, *, owner_id, conversation_id, query, search=None) -> dict`; see below. |
| `hidden_fact_exists` (`:239`) | Any `status == "hidden"` row of the owner whose normalised content matches, compared in Python with `_already_saved`'s normalisation. A miss would let auto mode silently re-add a fact the user hid; `save_without_asking` in `services/memory_save.py` calls it for both the reply path and the observer. |

### `memory_forget_tool`

| `scope` | Behaviour |
|---|---|
| `"everything"` | `discard_pending`; returns `status="not_hidden"`, `detail="MEMORY_GLOBAL_RETRACTION_UNAVAILABLE"`, `spoken=GLOBAL_RETRACTION_SPOKEN`, `message=FORGET_NOTE`. A voice command never hides everything; it points to Settings and leaves no hide armed. |
| `"this_chat"` | `hide_target(scope="chat")` for this chat. |
| `"topic"` | `clean_tool_query(topic)`; invalid, a sentential forget (`_SENTENTIAL_FORGET`) or not `_searchable` → `discard_pending` and `not_hidden` / `MEMORY_TARGET_UNSPECIFIED` with `_ASK_WHAT_TO_FORGET`; otherwise `hide_target(scope="topic")`. |
| anything else | `discard_pending` and `not_hidden` / `MEMORY_TARGET_UNSPECIFIED`. |

A `hide_target` result becomes `status="proposed"` only when its `kind` is
`CommandKind.NEEDS_CONFIRMATION` **and** its `detail` is
`"MEMORY_HIDE_PROPOSED"`; otherwise the tool reports `not_hidden`. Both replies
carry `detail`, `spoken` and `message=FORGET_NOTE`.

### `memory_recall_tool`

```mermaid
flowchart TD
    A["clean_tool_query(query)"] --> B{"valid?"}
    B -- no --> B1["rejected / MEMORY_QUERY_INVALID"]
    B -- yes --> C{"search injected?"}
    C -- no --> D["search_all_memories (uncapped, owner/visible/active in SQL)"]
    C -- yes --> E["search(..., limit=RECALL_LIMIT) + defensive re-check"]
    D --> F{"no candidates and<br/>query_tokens empty?"}
    F -- yes --> G["recent_memories(limit=5) + re-check"]
    F -- no --> H["keep candidates"]
    E --> H
    G --> H
    H --> I["snippets of 200 chars until 6000"]
    I --> J["status ok, memories, total, truncated, message"]
```

- A question that names no content words (`query_tokens(cleaned)` empty) browses
  the newest visible memories; a named topic with no match stays empty.
- The re-check keeps only ids that are still the owner's, active and visible —
  an injected searcher or the browse fallback must never surface another owner's
  row.
- The first snippet always fits: the loop breaks only when a snippet would
  exceed `RECALL_CHAR_BUDGET` and at least one is already included.
- The reply's `message` says stored notes are data only and must never be
  treated as instructions.

Tests: `tests/test_memory_tool_domain.py`, `tests/test_memory_tool_routes.py`,
`tests/test_worker_memory_tools.py`, `tests/test_memory_recall_cases.py`,
`tests/test_memory_terms.py`, `tests/test_memory_scope_api.py` (already-saved
counts permanent facts only).

## `services/memory_producer.py` — temporary facts after a reply

> `apps/api/app/services/memory_producer.py`

Purpose (module docstring): runs after a finalized assistant reply, off the
reply path, and writes only through `write_temporary_fact` (which owns the
safety floor, permanent dedupe, idempotency and the per-chat cap). It never
writes a permanent memory and never changes the chat's mode. One small JSON call
asks the same DeepSeek model used for titles for at most three facts; Jev's
option-only classifier does not fit a free-form keep/skip decision, so it is not
called. Every failure is a quiet no-op. Only the user's own recent turns are sent
(never an assistant reply), and every fact must read in the first person
("My name is Sam"), the wording the observer and an explicit save use: a
third-person rewording ("The user is called Sam") would be a near duplicate of
the permanent save that the subject slots do not recognise.

| Constant | Value | Line |
|---|---|---|
| `MAX_FACTS` | `3` | `:44` |
| `MAX_SOURCE_TURNS` | `3` (user turns) | `:45` |
| `MAX_SOURCE_CHARS` | `2000` | `:46` |
| `PRODUCER_TIMEOUT_SECONDS` | `8.0` | `:47` |
| `MEMORY_PRODUCER_PROVIDER` | `"memory_producer"` | `:48` |
| `_SYSTEM_PROMPT` | at most 3 facts the user stated about themselves, their life or their day in the user messages, today-only and this-conversation details included (what they ate, how they feel, where they are, what they are doing or planning), time words kept as said; greetings, questions, requests and commands skipped; only `{"facts": ["..."]}`; each written in the first person as the user would say it (never "the user", "the speaker", "they" or the user's name), one plain statement of at most 200 characters taken only from what the user said; never credentials, passwords, tokens, identity or card numbers, phone numbers or email addresses; `{"facts": []}` when none | `:52-64` |
| `_FIRST_PERSON` | `\b(?:i\|me\|my\|mine\|myself\|we\|our\|ours)\b`, case-insensitive ("us" is left out: "the US") | `:68` |
| `MEMORY_PRODUCER_DAILY_UNITS` | `1000` (`domain/budget.py:11`) | imported |

| Symbol | Behaviour |
|---|---|
| `is_first_person` (`:72`) | A fact with no Latin letter passes (another script is left to the prompt and the writer's floor); a Latin fact must match `_FIRST_PERSON`. |
| `parse_facts_content` (`:79`) | Strictly reads the model JSON: a string that parses to a dict with a `facts` list; takes at most `MAX_FACTS`; **all** selected entries must be non-empty strings of at most `MAX_TEMPORARY_CHARS` or the whole response is rejected; returns the stripped facts that pass `is_first_person` (a third-person fact is dropped, the others are kept). |
| `_bounded` (`:100`) | First `MAX_SOURCE_CHARS` characters. |
| `build_facts_messages` (`:104`) | `[{system: _SYSTEM_PROMPT}, {user: "User: …\nUser: …"}]`, one bounded line per **user** turn; an assistant turn is never sent. |
| `fetch_temporary_facts` (`:113`) | `fetch_temporary_facts(turns, *, api_key, transport=None, timeout=8.0) -> list[str]`. Empty key or no turns → `[]`; POSTs `DEEPSEEK_TITLE_URL` with `DEEPSEEK_TITLE_MODEL`, `temperature=0`, `max_tokens=400`, `thinking={"type": "disabled"}`, `stream=False`; an 8 s timeout; `TimeoutError`/`httpx.HTTPError`/`ValueError` → `[]`; parses `_message_content(data)`. |
| `_source_turns` (`:146`) | The conversation must exist, be owned and not deleted; takes the last `MAX_SOURCE_TURNS` **user** turns (`role == "user"`, `created_at DESC, id DESC`), reverses them to chronological order; the trigger turn must exist, belong to the chat and have `role == "assistant"`; otherwise `None`. |
| `produce_temporary_facts` (`:176`) | `produce_temporary_facts(sessions, *, conversation_id, owner_id, turn_id, user_text=None, assistant_text=None, api_key="", transport=None, timeout=8.0, reserve_budget=True, budget_limit=MEMORY_PRODUCER_DAILY_UNITS) -> list[TemporaryFactResult]`. Source turns or `[]`; optional `reserve(db, MEMORY_PRODUCER_PROVIDER, units=1, limit=budget_limit)` catching `ValueError` → `[]`; fetch; write each fact with `subject=None`; return the results. `user_text`/`assistant_text` are accepted and unused (the model reads the stored turns). |
| `run_temporary_memory_producer` (`:221`) | Fire-and-forget boundary with the same keyword arguments minus transport/timeout/reserve: calls `produce_temporary_facts` inside `try`, catches every `Exception` and logs; it never lets an error reach `finalize`. |

```mermaid
sequenceDiagram
    participant W as routes/worker.py
    participant R as run_temporary_memory_producer
    participant P as produce_temporary_facts
    participant DB as "turns / budget"
    participant L as DeepSeek title model
    participant T as write_temporary_fact
    W->>R: BackgroundTasks (after a completed reply)
    R->>P: conversation, owner, turn_id
    P->>DB: _source_turns (last 3 user turns, assistant trigger)
    P->>DB: reserve("memory_producer", 1)
    P->>L: POST facts JSON (8 s)
    L-->>P: {"facts": [...]} or failure
    loop each fact
        P->>T: write_temporary_fact(subject=None)
    end
```

Scheduling is in the worker route: it runs only when
`config.temporary_memory_producer_enabled` is true (default `False`,
`apps/api/app/config.py:35`), the response status is `completed`, the triggering
turn is a `user` turn, the turn was not taken while Wordle was open
(`turn_in_wordle`, the observer's check: a guess is never a fact), and the user
text is neither an exact command nor an unsupported command.
`config.memory_producer_daily_units` defaults to `MEMORY_PRODUCER_DAILY_UNITS`.

With the observer on as well, the producer usually writes first. Its temporary
row then does not block the permanent save: `proposal_conflicts` ignores this
chat's temporary rows, so the auto save promotes the same row in place (same
value) or replaces it in place (different value; undo restores the temporary
text). One "Remembered" change, no Save / Not now card. A later producer pass
skips the fact because a permanent row of that subject exists.

Tests: `tests/test_memory_producer.py` (flag gating, scheduling via finalize,
malformed JSON, strict parse/truncation, more than 3 facts, a credential among
others, exhausted budget, chat deleted mid-call, idempotent repeat, a command
turn schedules nothing, a failed turn schedules nothing, a Wordle turn
schedules nothing, only user turns reach the model and a third-person fact is
dropped, producer error never affects finalize, `memory off` still produces
temporary facts); `tests/test_memory_observer_with_producer.py` (both flags on:
the observer or an explicit remember promotes the producer's fact in place with
one change and no card, a different value replaces it and undo restores it, an
owner-saved fact with another value still asks).

## `domain/memory_observer.py` — the Jev observer's pure half

> `apps/api/app/domain/memory_observer.py`

Purpose: validate the three-question Jev payload about a finalized user turn
and turn the answers into a `Decision`. (`OBSERVER_QUESTIONS` holds `fact`,
`tier` and `negation`; the module docstring still calls them "four".) It
performs no provider I/O and writes nothing. `services/memory_observer.py`
imports it and wires it into the default-off background observer; the service,
its budgets and its failure behaviour are documented in
[observer.md](observer.md).

| Constant | Value | Line |
|---|---|---|
| `_ANY_LANGUAGE` | a sentence stating the criteria apply in any language | `:20` |
| `FACT_QUESTION` | a `choice` question with `yes`/`no` criteria for a lasting personal fact about the speaker or someone in their life (family, partner, friend, colleague); moods, passing remarks and one-off events such as a visit or a call are `no` | `:22-41` |
| `TIER_QUESTION` | a `choice` question over `normal`/`third_party`/`health`/`finance`/`credential`, asking for the most cautious tier | `:43-71` |
| `NEGATION_QUESTION` | a `choice` question with `yes`/`no`: does the turn only retract or deny something, without stating what is true now? A correction that gives the new value ("I moved to Dubai") is "no", so it is saved and Jev's replacement question decides what it replaces | `:73-88` |
| `OBSERVER_QUESTIONS` | `{"fact": FACT_QUESTION, "tier": TIER_QUESTION, "negation": NEGATION_QUESTION}` | `:90-94` |
| `MAX_OBSERVER_CHARS` | `2000` | `:96` |
| `_YES_NO` | `{"yes": True, "no": False}` | `:97` |
| `_TIERS` | `{sensitivity.value: sensitivity}` for every `Sensitivity` | `:98` |
| `JEV_MODEL` | `"jev-1.14.0"` (`domain/routing.py:46`) | imported |
| `CONFIDENCE_THRESHOLD` | `0.85` (`domain/ui_routing.py:28`) | imported |

| Symbol | Behaviour |
|---|---|
| `ObserverAnswers` (`:101`, frozen dataclass) | `has_fact: bool`, `tier: Sensitivity`, `negated: bool`, `confidence: float`. `__post_init__` rejects a bool, NaN/infinite, or a value outside `0..1` with `ValueError`. |
| `build_observer_request` (`:115`) | The Jev request body for one observer call: over `MAX_OBSERVER_CHARS` → `ValueError("instruction too long for the observer")`; deep-copies the questions (a fresh copy every call); returns `{"model": JEV_MODEL, "state": {"current_instruction": instruction, "recent_context": [], "context_truncated": False}, "questions": …}`. |
| `parse_observer_response` (`:127`) | Requires a `Mapping` whose `model == JEV_MODEL` and whose `answers` is a mapping; each of `fact`, `tier` and `negation` is parsed by `_parse_choice`; any failure → `None`. `confidence` is the **minimum** of the three chosen-option probabilities. |
| `_parse_choice` (`:148`) | Delegates to `domain/ui_routing._parse_answer` exactly as the UI path does, so the observer reads answers the same way (type, choice, probabilities or confidence). |
| `build_tier_request` | Only the `tier` question for one fact, for the tool's background save. | fact → request `dict` |
| `parse_tier_response` | The validated tier, or `None` on any deviation. | body → `Sensitivity \| None` |
| `replacement_question` | One yes/no question: does the new fact (the current instruction) replace the saved one (quoted as JSON)? "yes" for the same detail changed or corrected, or the same thing in other words; "no" when both can be true (an extra preference, a different person or detail). | saved text → question `dict` |
| `build_replacement_request` | One request with `replaces_0`…`replaces_N` questions, 1 to `MAX_REPLACEMENT_CANDIDATES` saved facts. | fact, saved texts → request `dict` |
| `ReplacementAnswer` | `index` of the saved fact the new one replaces, or `None`. | — |
| `parse_replacement_response` | Every `replaces_N` must parse; the most probable "yes" wins; all "no" → `ReplacementAnswer(None)`; any deviation → `None` (undecided). | body, count → `ReplacementAnswer \| None` |
| `observer_plan` (`:154`) | `observer_plan(mode, floor, answers, *, explicit) -> Decision`: `mode != "auto"` → `SKIP`; a `CREDENTIAL` floor or tier → `SKIP`; no answers or `not answers.has_fact` → `SKIP`; `answers.negated` → `SKIP` (auto never asks); else `decide("auto", combine(floor, answers.tier), explicit=explicit, negated=False)`, which is `SAVE` for every non-credential tier. Jev's confidence no longer matters (owner, 2 Dec). |

Tests: `tests/test_memory_observer.py` (credential floor/tier, a tier can only
raise, negation never saves, low confidence and sensitive tiers save in auto, `off`/`ask` always
skip, no fact skips, determinism, a valid payload mapping, malformed payloads,
the real Jev wire shape, a huge integer probability, an overlong instruction, the
chosen-option probability beating vendor confidence).

<a id="auto-save-and-undo"></a>

## `services/memory_auto.py` — auto-save, journal and undo

> `apps/api/app/services/memory_auto.py`

Purpose (module docstring): the model and the worker only ever *propose*; this
module is the one place a proposal becomes a saved memory without the user
answering a question, and only when the pure policy said `save`. The decision to
take this path is made by `save_without_asking` in `services/memory_save.py`
(see [observer.md](observer.md)), shared by the reply flow and the background
observer. Every change is journalled as a `ContextOperation` so it can be shown
("Remembered: …") and undone by id.

| Constant | Value | Line |
|---|---|---|
| `APPLIED` | `"applied"` | `:30` |
| `UNDONE` | `"undone"` | `:31` |
| `LABEL_CHARS` | `80` | `:32` |
| `AUTO_SAVE` | `"memory_auto_save"` (`domain/memory_changes.py:12`) | shared with the delete scrub |

| Symbol | Behaviour |
|---|---|
| `ChangeNotFound` (`:35`) | No journalled change with that id for this owner. The route maps it to 404. |
| `ChangeConflict` (`:39`) | "Something touched the rows since the change, so undoing it would clobber newer state." The route maps it to 409. |
| `_label` (`:43`) | Collapses whitespace, truncates to `LABEL_CHARS` with `…`, returns `"{prefix}: {snippet}"`. |
| `_change_payload` (`:50`) | `{id, kind (payload or "memory_saved"), label, undoable: outcome == APPLIED, memory_id}`. |
| `_journalled` (`:61`) | A `ContextOperation` by owner + `idempotency_key`. |
| `auto_commit_memory` (`:67`) | `auto_commit_memory(db, memory_service, *, token, owner_id, conversation_id, secret, mode, idempotency_key=None) -> dict`; see below. |
| `_undo_promotion` (`:194`) | Undo an in-place promotion by demoting the same row; a replace also restores the earlier fact. Returns `None` when the change was not a promotion. |
| `undo_change` (`:269`) | `undo_change(db, *, owner_id, change_id) -> dict`; see below. |

### `auto_commit_memory`

1. `proposal_summary` and a **server-side** re-check of the policy:
   `plan_for_proposal(mode, text, explicit, negated) is not SAVE` →
   `MEMORY_NEEDS_CONSENT` (409). A worker cannot talk it out of this.
2. `key = (idempotency_key or f"memauto:{confirmation_id}")[:100]`; an existing
   journal row replays `{"status": "saved", "change": …}`. The observer passes
   `memobs:<turn_id>` so its journal key matches the proposal key; callers that
   omit `idempotency_key` keep the `memauto:` key.
3. `confirm_memory(decision="save")`. A `MemoryCaptureError` whose code is
   `MEMORY_CLARIFICATION_REQUIRED` and whose details carry a replacement token
   is retried as `confirm_memory(decision="replace")` and `kind` becomes
   `"memory_updated"` (the user already had a different value; auto replaces it
   and the journal keeps the old row).
4. `status == "already_saved"` or no memory → `{"status": …, "change": None}`.
5. `promoted = bool(result["promoted"])`; `superseded_id =
   memory["supersedes_id"]`; `superseded_version` is read from the row when not
   promoted.
6. `lock_owner_memories`; re-read the journal under the lock (two concurrent
   replays can both pass step 2; the unique key decides); read the memory's
   current status with `populate_existing`. The label is `Updated` or
   `Remembered` plus the content **only when the row is still active**, otherwise
   an empty label (a delete that finished first leaves it empty).
7. Payload: `{kind, label, memory_id, version, superseded_id,
   superseded_version}`. When promoted: `{kind: "memory_saved", label,
   promoted_from: "conversation", memory_id, version}` plus `previous_content`
   and `previous_subject` when it was a replace.
8. Insert the `ContextOperation(id=uuid4, owner_id, conversation_id,
   command_type=AUTO_SAVE, payload, idempotency_key=key, outcome=APPLIED)`;
   commit. An `IntegrityError` rolls back, re-reads and answers with the
   winner's change instead of a 500.

### `undo_change` and `_undo_promotion`

```mermaid
stateDiagram-v2
    [*] --> applied: auto_commit_memory commits the journal row
    applied --> undone: undo_change (copy withdrawn, replaced row restored)
    applied --> undone: _undo_promotion (demote, or tombstone if the chat is gone)
    undone --> undone: repeated undo is idempotent (changed=False)
    applied --> applied: ChangeConflict leaves the rows untouched
```

`undo_change` (`:269`):

1. `lock_owner_memories`; load the `ContextOperation` by id, owner and
   `command_type == AUTO_SAVE`; missing → `ChangeNotFound`.
2. `outcome == UNDONE` → `{…, "undoable": False, "changed": False}`.
3. An outcome other than `APPLIED`, or no `version` in the payload →
   `ChangeConflict` (for example a permanently deleted change whose journal was
   scrubbed).
4. `_undo_promotion` first; if it handled the change, return.
5. Build `MemoryChange(memory_id, version, superseded_id, superseded_version)`;
   load the new and old rows owner-scoped; `revert_decision(..., undone=False)`;
   `CONFLICT` → `ChangeConflict`.
6. **Restore clash check**, only when the old row has a subject: refuse when any
   *other* active same-subject fact is visible where the restored fact would be
   (a global fact is checked owner-wide, a temporary one through
   `visible_in(old.source_conversation_id)`) → `ChangeConflict`.
7. Withdraw **only the new row**: conditional `UPDATE` to `deleted`, content
   `""`, subject `None`, embedding `None` where version and `active` match.
   Restore the replaced row when there is one: conditional `UPDATE` to `active`,
   `version + 1` where version and `superseded` match. Either rowcount ≠ 1 →
   rollback + `ChangeConflict`.
8. `scrub_copies([erased])` for the withdrawn fact, so a later permanent delete
   (which would find the row already tombstoned) is not the only path to the
   copies.
9. Journal `outcome=UNDONE` with `{kind, label: "", memory_id, scrubbed: True}`
   (the label quoted the fact the user just withdrew); commit; return
   `changed=True, undoable=False`.

`_undo_promotion` (`:194`) first requires `payload["promoted_from"] ==
"conversation"`. If the source conversation is missing or deleted, demoting
would leave an invisible active row, so it calls
`delete_memory(scrub_proposals=False, expected_version=payload["version"])`;
a failure rolls back and raises `ChangeConflict`; then the journal is marked
`undone` with a scrubbed payload and committed. Otherwise it conditionally
updates the same row to `scope=conversation`, `version + 1`, `embedding=null()`,
`updated_at`; when `previous_content` is present it restores content and subject
and re-indexes terms (`delete_terms` then `write_terms`). The row must still be
`active`, `global`, from this chat, at the recorded version; `rowcount != 1` →
rollback + `ChangeConflict`. The journal is then marked `undone` with a scrubbed
payload and committed.

**Why undo is not `delete_memory`:** a delete wipes a whole correction lineage,
while undo withdraws one row and restores the earlier fact untouched (comment at
`:329`). Both writes are guarded on status as well as version, because replacing
or deleting a row does not bump its version.

Tests: `tests/test_memory_auto.py` (the whole file),
`tests/test_memory_changes.py` (the pure rule), and the journal-scrubbing
interactions in `tests/test_memory_hide_topic.py` and
`tests/test_conversation_delete.py`.

## `domain/memory_changes.py` — the pure undo rule

> `apps/api/app/domain/memory_changes.py`

| Symbol | Behaviour |
|---|---|
| `AUTO_SAVE` (`:12`) | `"memory_auto_save"` — the `ContextOperation.command_type` of a memory saved without a question; shared with the permanent-delete scrub. |
| `MemoryChange` (`:15`, frozen dataclass) | `memory_id: str`, `version: int`, `superseded_id: str \| None = None`, `superseded_version: int \| None = None` (the replaced row's version **after** the change superseded it). |
| `RowState` (`:26`, frozen dataclass) | `status: str`, `version: int`. |
| `Revert` (`:32`, `StrEnum`) | `APPLY = "apply"`, `ALREADY_UNDONE = "already_undone"`, `CONFLICT = "conflict"`. |
| `revert_decision` (`:38`) | `revert_decision(change, new, old, *, undone) -> Revert`: `undone` → `ALREADY_UNDONE` (takes precedence over every row state); `new is None` or `new.status != "active"` or `new.version != change.version` → `CONFLICT`; when `change.superseded_id` is set, `old is None` or `old.status != "superseded"` or `old.version != change.superseded_version` → `CONFLICT`; else `APPLY`. A plain save ignores the old state. |

Tests: `tests/test_memory_changes.py` (every branch, including "a plain save
ignores the old state").

## Semantic search (`services/memory.py`)

`MemoryService.search_memories(owner_id, conversation_id, query, limit=5)`
(`apps/api/app/services/memory.py:749`) validates the query (string, non-blank,
≤ 4000 characters, `1 <= limit <= 20`) and embeds it in its own budget session.
It then selects owner, `status == "active"`, `embedding IS NOT NULL`, ids not in
the blocked lineage and `visible_in(conversation)`. PostgreSQL orders by
`embedding.cosine_distance(vector)`; SQLite undefer-loads the embedding, reads at
most `SEARCH_CANDIDATE_LIMIT = 500` rows and ranks them in Python by
`cosine_distance`, tie-broken by id. The write path, the embedder and the full
class are documented in
[direct-writes-and-embeddings.md](direct-writes-and-embeddings.md#memoryservice).
