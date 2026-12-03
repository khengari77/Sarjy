# Capture and proposals

This file covers how a sentence or a model-supplied fact becomes a signed,
read-only **proposal**, and how the browser and the spoken path resolve that
proposal by id. Recognition is pure (`domain/memory_capture.py`) and the shell
(`services/memory_capture.py`) owns signing, persistence and the entry points;
what happens after consent is in
[capture-consent-and-ledger.md](capture-consent-and-ledger.md), and the write
itself in [direct-writes-and-embeddings.md](direct-writes-and-embeddings.md).

## Where it sits

`routes/worker.py` calls `propose_memory` on turn start (strict or free-form),
persists the result with `record_proposal`, and exposes the browser endpoints
that call `pending_proposal`, `resolve_proposal` and `decide_pending_proposal`.
`routes/memory.py` calls the same three resolution functions for the management
panel. A proposal is never a write: it is a `memory_write_requests` row in state
`proposed` plus an HMAC-signed token; only `confirm_memory` (see the consent
file) writes a `memories` row.

```mermaid
sequenceDiagram
    participant U as User turn
    participant R as routes/worker.py
    participant D as domain/memory_capture.py
    participant C as services/memory_capture.py
    participant DB as memory_write_requests
    U->>R: text
    R->>C: propose_memory(text, strict=…)
    C->>D: parse_strict_capture / parse_capture
    D-->>C: MemoryCapture or None
    C->>C: proposal_for_capture (sign, exp = +600 s)
    C-->>R: token, confirmation_id, question
    R->>C: record_proposal(db, proposal)
    C->>DB: insert_ignore (request_key = confirmation_id, state="proposed")
    Note over R,DB: no memory row exists yet
```

## `domain/memory_capture.py` — pure recognizer

> `apps/api/app/domain/memory_capture.py`

Purpose: turn an utterance into a `MemoryCapture` candidate, or `None`. It does
no I/O, holds no state, calls no model and writes nothing. The docstring is
explicit that "the result is data, never a write: the service shell owns
authorization, consent, embedding reservations and durable claims."

### The candidate object

`MemoryCapture` (`domain/memory_capture.py:146`, frozen dataclass) has fields
`text: str`, `subject: str | None`, `value: str`, `explicit: bool`,
`replaces: bool = False`, `negated: bool = False`. `text` is the fact as it will
be stored; `subject` is the slot used for contradiction detection; `value` is
the normalised, casefolded value used to compare two facts of one subject.

### Constants

| Constant | Value | Line |
|---|---|---|
| `MAX_CAPTURE_CHARS` | `4000` | `:12` |
| `_WHITESPACE` | `r"\s+"` | `:13` |
| `_EXPLICIT` | five anchored patterns, each with a `content` group: `(please) remember (that) <content>`; `(please) don't / do not forget (that) <content>`; `save/store/note/record this/that fact/memory/information/info/down <content>`; `save/store/note/record this/that <separator> <content>`; `make a note / note / keep in mind that <content>` | `:14-31` |
| `_POLITE_REQUEST` | `^(can|could|would|will) you (please) (?=remember that\b \| (save\|store\|note\|record) (this\|that)\b)` — strips the request frame so the rest is reinterpreted as content | `:34-37` |
| `_HYPOTHETICAL` | `\b(if\|would\|could\|suppose\|supposing\|imagine\|maybe\|perhaps)\b` | `:38` |
| `_REPLACEMENT` | trailing `now` / `instead` / `actually` (optional `.`/`!`), or `no longer`, `not anymore`, `changed my mind`, `from now on` | `:39-43` |
| `_PRONOUN_VALUES` | `{it, this, that, them, him, her, those, these, something, anything}` | `:44` |
| `_REFERENTIAL_WORDS` | `it, this, that, these, those, them, him, her, one, ones, thing, things, something, anything, everything, nothing, stuff` | `:45-65` |
| `_REFERENTIAL_FILLERS` | determiners and possessives (`a, an, the, my, our, your, his, its, their, some, any`) plus `please, again, too, also` and the save imperatives `remember, save, keep, note, store` | `:66-91` |
| `_SLOT_STOPWORDS` | `a, an, the, my, our, your, his, her, its, their, now, instead, actually, please` | `:92-94` |
| `_ATTRIBUTE_STOPWORDS` | `point, question, issue, problem, thing, idea, reason, story` | `:95` |
| `_PREFERENCE_TOPICS` | four topic vocabularies: `beverage` (tea, coffee, water, juice, milk, wine, beer, soda, drink, drinks), `music` (jazz, rock, pop, classical, music, songs, song, rap, metal), `food` (pizza, pasta, food, rice, bread, spicy, sweet, meat, fish), `travel` (travel, trips, trip, flying, trains, beach, mountains) | `:96-101` |
| `_NON_REMEMBERABLE` | leading `don't / do not / never remember`, `never mind`, `forget it / that / this` | `:102-105` |
| `_QUOTED` | a string wholly wrapped in `"`/`“”`/`'` | `:106` |
| `_ORDINARY` | eight `(pattern, subject)` pairs: preference (`I prefer/like/love/enjoy`), `location` (`I live/stay in`), `work` (`I work/am working at/for/in`), `diet` (`I am allergic to`, `I am vegetarian/vegan`), `origin` (`I am/'m from`), `name` (`call me`), `attribute` (`my <key> is/are <value>`) | `:107-116` |
| `_NEGATED` | four pairs: `location` (`I no longer/don't/do not live/stay in`), `diet` (`I am no longer/not allergic to`), `work`, `preference` (with optional trailing `anymore`) | `:119-142` |
| `_NEGATION_PREFIX` | `^i (no longer\|don't\|do not\|am not\|never)` — a negation with no recognised slot yields no capture | `:143` |
| `_STRICT_EXPLICIT` | `(please) remember\|(don't\|do not) forget that <content>` | `:299-301` |
| `MAX_TOOL_FACT_CHARS` | `500` | `:320` |
| `MAX_TOOL_QUERY_CHARS` | `200` | `:321` |

### Functions

| Symbol | What it does | Inputs → outputs |
|---|---|---|
| `_normalize` (`:158`) | Collapses whitespace, strips, then strips leading/trailing `.,;:!?` | `value: str` → `str` |
| `_head_word` (`:162`) | Casefolds, strips punctuation per word, drops `_SLOT_STOPWORDS`, returns the last significant word (else the whole casefolded value) | `value: str` → `str`; "green tea" → `"tea"` |
| `_ordinary` (`:168`) | First matching `_ORDINARY` pattern. Normalises the value; rejects an empty value or one in `_PRONOUN_VALUES`. Subject shaping: `attribute:<key>` (rejected when the key is in `_ATTRIBUTE_STOPWORDS`), `preference:<topic>` when a value word is in a topic vocabulary else `preference:<head word>`, `diet:<casefolded value>`, otherwise the bare subject (`location`, `work`, `origin`, `name`) | `text: str` → `(subject, value) \| None` |
| `_negated` (`:194`) | Same matching and subject shaping for `_NEGATED` | `text: str` → `(subject, value) \| None` |
| `_explicit_subject` (`:212`) | `"explicit:" + sha256(content.casefold())[:32]` — a stable, non-null slot for a fact with no recognised slot | `content: str` → `str` |
| `resolve_subject` (`:217`) | Parses the content; returns its slot subject if there is one, else `_explicit_subject(_normalize(content) or content)`. New rows therefore never fall into the legacy NULL-subject scan | `content: str` → `str` |
| `is_referential` (`:230`) | Strips per-word punctuation, drops `_REFERENTIAL_FILLERS`; true when nothing significant remains or every remaining word is in `_REFERENTIAL_WORDS` ("remember it", "save that") | `content: str` → `bool` |
| `_capture_for` (`:241`) | Builds the candidate: if there is no slot and `_NEGATION_PREFIX` matches, returns `None`; with no slot returns an explicit-style capture (`subject = _explicit_subject`, `value = content.casefold()`, `negated = False`); with a slot sets `value = value.casefold()` and `negated = negated_slot is not None`. `replaces` is set by `_REPLACEMENT` or by a negated slot | `content: str, *, explicit: bool` → `MemoryCapture \| None` |
| `parse_capture` (`:267`) | Free-text fast path: strip a polite-request frame (and a trailing `?`); otherwise a text ending in `?` is rejected. Normalise; reject empty, > `MAX_CAPTURE_CHARS`, `_NON_REMEMBERABLE` or `_HYPOTHETICAL`. Try each `_EXPLICIT` pattern; on a match use its normalised content and mark `explicit=True`. If not explicit, reject a quoted string and require `_ordinary` or `_negated`. Returns `_capture_for` | `text: str` → `MemoryCapture \| None` |
| `parse_strict_capture` (`:304`) | Fast path used when the model classifier is available: reject a question or over-long text, require `_STRICT_EXPLICIT`, then validate the clause with `parse_tool_fact`. It deliberately refuses `remember to…`, `remember when…` and `remember me` (docstring; `tests/test_memory_forced_tool.py`) | `text: str` → `MemoryCapture \| None` |
| `_plain_text` (`:324`) | Replaces every non-printable character with a space, then normalises — a model-supplied argument is untrusted data | `value: str` → `str` |
| `judged_fact_capture` | A fact Jev already judged lasting and not retracted, as DeepSeek worded it: refuses only a question, empty, over-long (`MAX_TOOL_FACT_CHARS`) or back-reference-only text; no hypothetical, negation or replacement regex. The subject is the machine slot new rows carry for indexing, not a contradiction decision | `fact: str` → `MemoryCapture \| None` |
| `parse_tool_fact` (`:329`) | Validates a model fact and never raises. Rejects a question, empty or > `MAX_TOOL_FACT_CHARS`, `_NON_REMEMBERABLE`, `_HYPOTHETICAL`, a quoted string, referential text, a pronoun-only value, and a recognised slot whose value is a pronoun (`_ordinary_matches_pronoun`). Strips one explicit frame, re-checks, then returns `_capture_for(..., explicit=True)` — still only a proposal | `fact: str` → `MemoryCapture \| None` |
| `_ordinary_matches_pronoun` (`:362`) | True when any `_ORDINARY` or `_NEGATED` pattern matches and its normalised value is in `_PRONOUN_VALUES` ("I live in it") | `content: str` → `bool` |
| `clean_tool_query` (`:370`) | Sanitises a model search query; `None` when empty or longer than `MAX_TOOL_QUERY_CHARS` | `query: str` → `str \| None` |

### Invariants and gotchas

- Every capture carries a non-null `subject`. Only rows written before the
  column existed may have `subject IS NULL`, and `resolve_subject` exists so a
  fresh row cannot join them.
- The recognizer is conservative on purpose: a hypothetical, a question, a
  quotation, a bare back-reference and a negation with no recognised slot all
  produce nothing.
- `parse_strict_capture` is narrower than `parse_capture`: it interprets only
  the unambiguous "remember that …" shape and leaves every other phrasing to
  the model's typed tool.

Tests: `tests/test_memory_capture.py`,
`tests/test_memory_forced_tool.py`, `tests/test_memory_tool_domain.py`,
`tests/test_memory_policy_cases.py` (recognizer cases), `tests/test_memory.py`
(capture through service).

## `services/memory_capture.py` — proposal creation

> `apps/api/app/services/memory_capture.py`

The module docstring calls it a "consent-aware memory capture shell around the
existing memory service." Its public surface is `__all__` (`:2299`):
`MemoryCaptureError`, `confirm_memory`, `pending_proposal`, `propose_memory`,
`resolve_proposal`; `record_proposal`, `proposal_summary`,
`decide_pending_proposal` and `auto_commit_memory`'s callees are imported
directly by the routes and by `services/memory_auto.py`.

### Constants and module state

| Constant | Value | Line |
|---|---|---|
| `CAPTURE_KIND` | `"memory_capture"` | `:36` |
| `PROPOSAL_TTL_SECONDS` | `600` | `:37` |
| `LEGACY_SUBJECT_SCAN` | `500` (rows per page of the legacy NULL-subject scan) | `:38` |
| `LEGACY_SUBJECT_SCAN_MAX` | `5000` (hard cap; reaching it fails closed) | `:39` |
| `TERMINAL_OUTCOMES` | `frozenset({"saved", "corrected", "retracted", "discarded"})` | `:40` |
| `_SUBJECT_LOCKS` | process-wide `dict[(loop, owner_id, subject), asyncio.Lock]` | `:41` |

### Types and errors

| Symbol | Purpose |
|---|---|
| `_Claim` (`:77`, frozen dataclass) | The result of a decision claim: `lease_id: str \| None = None` (one owned lease) and `replay: object \| None = None` (a terminal row that may be replayed). |
| `MemoryCaptureError` (`:85`) | `__init__(code: str, status: int = 409, **details)`. Routes convert it to `HTTPException(status, {"code": code, **details})`. It is raised for every refusal in this module; the catalogue is in [capture-consent-and-ledger.md](capture-consent-and-ledger.md#error-catalogue). |

### Locking helpers

| Symbol | Behaviour |
|---|---|
| `_subject_lock` (`:44`) | Returns the process-wide `asyncio.Lock` for `(asyncio.get_running_loop(), owner_id, subject or "explicit")`, creating it on first use. The key includes the loop because a lock belongs to the loop that first awaited it (tests run several loops per process). |
| `_advisory_subject_lock` (`:56`, `@asynccontextmanager`) | First takes `_subject_lock`. If the session's dialect is not PostgreSQL it just yields. Otherwise it opens a **dedicated** session from the engine, `begin()`s it, executes `SELECT pg_advisory_xact_lock(hashtext(:key))` with `key = f"memcap:{owner_id}:{subject or 'explicit'}"`, and yields inside that transaction. The lock is released by commit/rollback, so a crash cannot leak a session-level lock and the connection cannot return to the pool holding it. |

The advisory lock serialises one owner/subject across workers; it is taken
around the save and replace write paths but **not** on the clarification-save
branch (`_clarification_save`).

### Signing and read-only proposal objects

| Symbol | Behaviour |
|---|---|
| `_request_key` (`:93`) | `"memcap:" + sha256(f"{owner}|{source_turn}|{content.casefold()}")[:80]` — the idempotency key for one memory write that a proposal of one source turn produces. |
| `propose_memory` (`:98`) | `propose_memory(text, *, owner_id, conversation_id, source_turn_id, secret, strict=False) -> dict \| None`. Chooses `parse_strict_capture` or `parse_capture`; returns `None` when the text is not a fact, else `proposal_for_capture`. |
| `proposal_for_capture` (`:114`) | `proposal_for_capture(capture, *, owner_id, conversation_id, source_turn_id, secret, confirmation_id=None) -> dict`. An empty secret raises `MEMORY_CAPTURE_NOT_CONFIGURED` (503). Mints `confirmation_id = confirmation_id or uuid4()` and signs the payload `{v: 1, kind: CAPTURE_KIND, confirmation_id, revision: 1, owner_id, conversation_id, source_turn_id, content, subject, value, explicit, replaces, negated, exp: now + 600 s}` with `sign_proposal` (`domain/context_operations.py`: HMAC-SHA256, base64url body + hex signature). Returns `{token, text, explicit, negated, confirmation_id, confirmation_revision: 1, question}`. The optional fixed `confirmation_id` lets the background observer reuse `memobs:<turn_id>` as the proposal key (see [observer.md](observer.md)). |
| `_confirmation_question` (`:151`) | `f"Should I remember this: {content}?"` |
| `_replacement_question` (`:155`) | The clarification line quoting the stored fact and the new one, and telling the user to say "replace it" or "keep it". |
| `_is_clarification` (`:162`) | `revision > 1` or `target_id is not None`. |
| `_verified` (`:167`) | `_verified(token, secret, owner_id, conversation_id)`. Verifies the signature (`verify_proposal`), then checks `kind`, `owner_id` and `conversation_id`; a signature failure is `PROPOSAL_INVALID` (400), a claim mismatch `PROPOSAL_INVALID` (404). Requires a non-empty string `content` and a string `value` (an empty-string `value` passes), a string-or-null `subject`, boolean `explicit`/`replaces`/`negated`, a string `confirmation_id` with an integer `revision`, and an integer `exp` that
is not in the past (`PROPOSAL_EXPIRED`, 409). Returns a `(MemoryCapture, payload)` pair; the capture's `subject` is `subject or resolve_subject(content)` so a token minted before subjects existed still yields a non-null slot. The annotation says `-> MemoryCapture` while the body returns the pair. |
| `_clarification_token` (`:213`) | `revision + 1`; copies the payload and adds `target_id` / `target_version`; returns `(signed token, revision)`. |

**The signed payload is the authority.** `_verified` deliberately does not
re-parse `content` (comment at `:193`): re-parsing would break explicit
remembering whose payload is not itself a first-person sentence, such as
`Remember to buy milk` or a quoted phrase. The token is opaque and is never
handed to the browser card — only `confirmation_id` is.

### Persistence

| Symbol | Behaviour |
|---|---|
| `record_proposal` (`:224`) | `record_proposal(db, *, owner_id, conversation_id, proposal: dict \| None) -> None`. No-op on `None`. `insert_ignore`s a `MemoryWriteRequest` with `request_key = confirmation_id`, `fingerprint = sha256(token)`, `state = "proposed"`, `result = {"proposal": proposal}`. The unique `(owner_id, request_key)` makes a retried turn idempotent. |
| `load_proposal` (`:253`) | `load_proposal(db, *, owner_id, confirmation_id, conversation_id=None)`. Returns `(proposal, state)` where `proposal = row.result["proposal"]` only when it is a dict; `(None, None)` when no row. |
| `_stored_proposal` (`:268`) | `(proposal, token)` from a row, or `(None, None)` when the row is missing, the result is not a dict, `result["scrubbed"]` is set, or the token is not a string. |
| `pending_proposal` (`:279`) | `pending_proposal(db, *, owner_id, conversation_id, secret) -> dict \| None`. No secret → `MEMORY_CAPTURE_NOT_CONFIGURED` (503). Reads up to **20** rows with `state == "proposed"` for this owner and conversation, newest first (`created_at DESC, id DESC`). For each: `_verified` (a `MemoryCaptureError` skips the row), then `_conflict_rows(await _indexed_contradictions(...))` (on error `[]`). Returns the first valid one as `{id, fact, expires_at: ISO(payload["exp"]), created_at, kind: "replace" when exactly one conflict else "save", replaces: {id, version, content} \| None}`. Only the **indexed** subject lookup is used, so a cross-chat temporary contradiction is neither quoted nor blocking (`tests/test_memory_scope_api.py`). |

### Browser resolution

| Symbol | Behaviour |
|---|---|
| `resolve_proposal` (`:469`) | `resolve_proposal(db, memory_service, *, owner_id, conversation_id, proposal_id, decision, secret, mode, target_id=None, target_version=None) -> dict`. Refuses without a secret (503); `decision` must be `save`, `decline` or `replace` (`INVALID_DECISION`, 422), and `replace` requires both target arguments. Loads the row by owner + conversation + `request_key = proposal_id`; no stored proposal/token → `MEMORY_PROPOSAL_NOT_FOUND` (404). `decline` → `confirm_memory(decision="discard")`. `mode == "off"` → `MEMORY_OFF` (409) so a proposal armed before memory was turned off cannot be saved. Re-checks the pure policy with `plan_for_proposal`; `SKIP` → `MEMORY_SENSITIVE` (409). `replace` → `_resolve_replace_proposal`, else `confirm_memory("save")`. |
| `decide_pending_proposal` (`:540`) | `decide_pending_proposal(db, memory_service, *, owner_id, conversation_id, confirmation_id, decision, secret, mode) -> dict`. The browser card's Save / Not now. `decision` must be `confirm` or `decline` (422). If `pending_proposal` is this id: decline → `resolve_proposal(decline)` and `{"decided": "declined"}`; a pending proposal with `replaces` → `resolve_proposal(replace, target…)`; otherwise `resolve_proposal(save)`. If it is not the pending id: a stored `state == "saved"` with `confirm` replays its terminal outcome through `_replayed_decision(decision="replace")` (which accepts a stored save or replace), with any error mapped to `MEMORY_PROPOSAL_NOT_FOUND` (409); a stored `state == "discarded"` with `decline` returns `{"decided": "declined"}`; anything else is `MEMORY_PROPOSAL_NOT_FOUND` (409). No write happens on the replay paths. |
| `_replayed_decision` (`:333`) | For `replace` tries the stored decision `"replace"` then `"save"` (a replace may have completed as a plain save); returns the first non-`None` `_resolved_proposal_response`, re-raises the last `MemoryCaptureError` if every candidate refused, else `None` while the proposal is still pending. |
| `_require_replace_target` (`:356`) | Refuses with `MEMORY_PROPOSAL_STALE` (409) when the exact content is already active; more than one conflict → `MEMORY_MULTIPLE_TARGETS` (409, with `targets`); a single conflict that is not exactly the requested `target_id`/`target_version` → `MEMORY_PROPOSAL_TARGET_CHANGED` (409, echoing both). Returns the live target row. |
| `_resolve_replace_proposal` (`:433`) | Replays a terminal replace; otherwise verifies the proposal, requires the target and delegates to `_confirm_replace_decision`. |
| `_confirm_replace_decision` (`:387`) | Arms the clarification revision (`_arm_clarification`) and then calls `confirm_memory(token, decision="replace", source_turn_id=None)` so the replace path is the only writer. Maps a `TARGET_CHANGED` error to `MEMORY_PROPOSAL_TARGET_CHANGED` and a `status == "already_saved"` result to `MEMORY_PROPOSAL_STALE`. |

`proposal_summary` (`:1244`) returns `(confirmation_id, text, explicit, negated)`
from a verified token for callers outside the module (the worker and
`auto_commit_memory`). When the token predates the `negated` claim it re-derives
the flag with `parse_capture` rather than treating a missing claim as "not
negated".

## Proposal state machine

The persisted proposal is a `memory_write_requests` row keyed by
`confirmation_id`; the decision ledger in the next file is keyed by
`(confirmation_id, revision)`.

```mermaid
stateDiagram-v2
    [*] --> proposed: record_proposal / insert_ignore
    proposed --> claimed: _claim_proposal (save, replace or discard)
    claimed --> proposed: _release_proposal (observed failure before the effect)
    claimed --> saved: _finish_proposal (decision save/replace)
    claimed --> discarded: _finish_proposal (decision discard)
    proposed --> discarded: scrub (memory deleted while armed)
    saved --> [*]
    discarded --> [*]
```

- Terminal proposal states are never claimable (`_claim_proposal` returns
  `False` for anything outside `proposed`/`claimed`), and `_finish_proposal`
  only updates a row that is still `claimed`.
- `_resolved_proposal_response` replays a matching terminal decision with
  `idempotent: True`; a scrubbed result replays as a discarded outcome; a
  different decision on a resolved proposal is `MEMORY_PROPOSAL_RESOLVED`
  (409).
- A proposal whose memory was deleted has `result["scrubbed"] = True` and no
  token; `pending_proposal` skips it and `confirm_memory` can only report the
  discarded outcome.

## Where the rest of the lifecycle is documented

The same module's second half is in
[capture-consent-and-ledger.md](capture-consent-and-ledger.md):

- the **decision claim** and fenced lease (`_claim_decision`, `_require_lease`,
  `_record_decision`, `_fenced_receipt`, `_release_claim`);
- **contradiction** detection and the legacy NULL-subject paged scan
  (`_contradictions`, `_indexed_contradictions`, `proposal_conflicts`);
- the **save** decision tree and **replacement** / retraction paths
  (`_write_consented`, `_promote_or_create`, `_replace_target`,
  `_retract_target`, `_clarify`);
- the error catalogue.

**Idempotency keys used by this module:** a proposal is keyed by its
`confirmation_id` in `memory_write_requests` (unique per owner); the consent
decision is keyed by `(confirmation_id, revision)`; the source-turn replay key
produced by `_request_key` is prefixed `memcap:` and is used when the save path
needs a memory idempotency key.

## Tests

- `tests/test_memory_capture.py` — recognizer examples, the full ask → confirm
  → recall → correct → isolate flow, replacement markers, referential and
  quoted text, replay identity and terminal states, scrubbing.
- `tests/test_memory_proposal_api.py`, `tests/test_memory_routes.py` — the HTTP
  proposal lifecycle (never leaks the token, owner scoping, confirm once then
  replay, decline, expired, replace plus replay).
- `tests/test_memory_scope_api.py` — pending proposal uses the indexed lookup
  only, stale ids, save/decline/replay, mode re-check.
- `tests/test_memory_forced_tool.py`, `tests/test_worker_memory_tools.py` —
  strict fast path and consent arming around the tools.
