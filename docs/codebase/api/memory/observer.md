# The background Jev memory observer

This file covers the background observer for **Automatic** memory mode: the
service that asks Jev to rate a finalized user turn (`services/memory_observer.py`),
the worker-facing route that runs it (`POST /internal/agent/memory/observe` in
`routes/worker.py`) and the shared `auto` save gate it calls
(`services/memory_save.py`). The pure question wording and decision rule it
reuses live in `domain/memory_observer.py` and are documented in
[search-and-tools.md](search-and-tools.md). The observer runs off the reply
path, behind a default-off flag, and every ordinary failure is a quiet no-op.

## Purpose

This is the act → show → undo design of issue #286 (§5.1 and §5.2). After a
reply finishes, the voice worker asks the server to observe the user turn. Jev
answers three choice questions about that turn: does it state a lasting fact,
which sensitivity tier fits it, and does it retract an earlier fact. When the
answers allow it, the server takes the fact's wording from the scoped capture
regex, or else from one small first-person DeepSeek extraction, and then saves
it without asking, leaves a pending proposal for the memory panel's Save / Not
now card, or does nothing. A save returns the journalled change; the worker
publishes it on `sarjy.command`, so the app shows "Remembered: … · Undo". It
never edits the reply and never blocks the turn.

In `auto` mode nothing is asked aloud: turn start arms no spoken "should I
remember?" question (`_context_instructions` drops the proposal and
`PENDING_MEMORY_INSTRUCTION`), so the reply's memory tool or this observer saves
the fact. `ask` mode keeps the spoken question, and the observer stays out of it.
With `PERSONA_ENABLED` the reply stops calling the tool for facts mentioned in
passing (`persona.AUTOMATIC_MEMORY_RULE`) and leaves them to this observer; it
still calls it for an explicit "remember …" and for a change to a stored fact.

## Where it sits

- **Worker** (`services/voice-agent/main.py`). After `_finalize_turn` succeeds
  for a `completed` reply, `persist_playout` sends the turn metrics and then
  calls `_observe_memory(turn_id)`: `POST /internal/agent/memory/observe
  {turn_id}` with a 15 s timeout (`OBSERVE_TIMEOUT_SECONDS`). A returned change
  goes through `memory_change_command` and `_publish_command`. The reply's
  `propose_memory` tool publishes the same way when auto mode saved at once.
- **Route** (`routes/worker.py`, `_register_observe_route`). The voice-session
  guard (`allow_ended=True`, so a call that just ended still counts) checks the
  conversation, the request session is committed and released, and
  `run_memory_observer` runs with `app.state.ui_classifier`,
  `config.memory_producer_daily_units` and `_memory_secret(config)`. A disabled
  flag answers `{"change": null}` without calling anything. The answer is
  always `{"change": {...} | null}`.
- **Service** (`services/memory_observer.py`). It owns every eligibility check,
  so the worker only reports which turn finished. It imports
  `build_observer_request`, `parse_observer_response`, `observer_plan`,
  `MAX_OBSERVER_CHARS` and `ObserverAnswers` from `domain/memory_observer.py`;
  `is_app_command` from `domain/commands.py` (an exact command, a known-but-unwired one or a chat rename is never
  observed: "rename this chat to my sister's wedding" is not news about a sister);
  `classify_sensitivity`,
  `combine`, `has_long_number` and `Decision` from `domain/memory_policy.py`;
  `reserve` from `services/budget.py`; `load_effective_memory_mode` from
  `services/memory_mode.py`; `MEMORY_PRODUCER_PROVIDER` from
  `services/memory_producer.py`; `memory_propose_tool` from
  `services/memory_tools.py`; `save_without_asking` from
  `services/memory_save.py`; `decide_replacement` and `ReplacementVerdict` from
  `services/memory_replacement.py`; `decided_proposal_token` and
  `MemoryCaptureError` from `services/memory_capture.py`; `MemoryService` from
  `services/memory.py`; and `DEEPSEEK_TITLE_MODEL`, `DEEPSEEK_TITLE_URL`
  and `_message_content` from `services/titles.py`.
- `services/memory_save.py` is the shared `auto` save gate. Both the reply
  flow's `_save_without_asking` in `routes/worker.py` and the observer's
  `_write` call `save_without_asking`, so a fact passes the same policy,
  keyword, conflict and hidden-fact checks on both paths, and both return the
  same `change`.
- The Jev call goes through `JevUiClient.ask` (`services/jev_ui.py`) and the
  DeepSeek call reuses the title model, so the observer adds no new provider
  client.

## Walkthrough

1. **Trigger.** The worker calls the route only after a persisted `completed`
   reply; the route answers `{"change": null}` when the flag is off.
   `run_memory_observer` returns immediately when `jev` is `None` or the secret
   is empty.
2. **Eligibility.** `_observe` builds `key = observer_key(turn_id)`
   (`memobs:<turn_id>`, cut to 100 characters) and calls `_eligible_text`, which
   returns the user turn's own text or `None`. It requires:
   - the conversation exists, is not deleted and belongs to the owner;
   - the turn exists, belongs to that conversation and is a `user` turn;
   - no spoken proposal was armed for it (`turn_armed_memory_proposal`) and it
     is not a Wordle turn (`turn_in_wordle`, from the snapshot's `wordle_open`,
     which turn start records);
   - it is neither an exact nor an unsupported command;
   - its reply (`reply:<turn_id>`, read by `_reply_status`) has status
     `completed`, or `interrupted` when the turn's snapshot carries
     `AUTOMATIC_MEMORY_SNAPSHOT_KEY` (`turn_left_facts_to_observer`), checked by
     `_reply_allows_observation`. `failed` never counts: it is also how the
     worker closes an early turn it did not adopt;
   - the reply did not already make a memory tool call
     (`turn_has_memory_tool_call`). A `memory_propose` the tool refused
     (`status: rejected`, e.g. "already saved" when the model re-sent an older
     fact) changed nothing and does not count (`_refused_save`);
   - the key is not already in `context_operations` or `memory_write_requests`;
   - the effective memory mode is `auto`.
3. **Keyword floor.** `_observe` computes
   `floor = classify_sensitivity(user_text)` and returns before any provider
   call when the text hits the `credential` tier, contains a long number
   (`has_long_number`) or exceeds `MAX_OBSERVER_CHARS` (2000).
4. **Rate with Jev.** `_jev_answers` calls `jev.ask(key, build_observer_request(user_text))`
   and parses the body with `parse_observer_response`. A raised exception or a
   malformed body becomes `None` and logs `memory observer skipped: JEV_FAILURE`.
   `observer_plan("auto", floor, answers, explicit=False)` is checked before
   extraction: `SKIP` (no fact, credential, or not `auto`) ends the run.
5. **Word the fact.** DeepSeek words every fact (owner, 2 Dec: no regex decides
   or rewrites it). `_extract` returns when the DeepSeek key is blank; with `reserve_budget`
   true it calls `reserve(db, MEMORY_PRODUCER_PROVIDER, units=1,
   limit=budget_limit)`, where a refusal logs `memory observer skipped: BUDGET`;
   then `fetch_observer_fact` POSTs the title model once under
   `OBSERVER_FACT_TIMEOUT_SECONDS`, asking for one first-person fact as strict
   JSON `{"fact": "..."}`. The plan is recomputed with
   `combine(floor, classify_sensitivity(fact))`, so the credential floor (a
   credential with its value, a long number) can block but never decides. A
   `SKIP` plan writes nothing.
5b. **Jev decides contradiction.** Before any transaction, `decide_replacement`
   (`services/memory_replacement.py`) finds up to `MAX_REPLACEMENT_CANDIDATES` (3)
   of the owner's closest active facts visible in this chat (`closest_saved_facts`:
   the embedding search and the keyword search, which also finds this chat's
   temporary facts; an exact copy of the new fact is left out) and asks Jev, in one
   request, "does the new fact replace this one?" per candidate. Only a "yes"
   replaces (the most probable "yes" when there are several); otherwise every
   saved fact is kept next to the new one, so "I like espresso" keeps "I prefer
   tea" while "I moved to Dubai" replaces "I live in Cairo". No candidates means
   no Jev call. A search failure, a Jev failure or an invalid answer is
   "undecided" and saves nothing.
6. **Propose, then maybe save.** `_write` reopens a session and re-checks the
   conversation, the effective mode and `_already_observed`, then calls
   `memory_propose_tool` with `confirmation_id=key`, `retire_pending=False` and
   `judged=True` (shape checks only, see `judged_fact_capture`), then re-signs the
   proposal with Jev's verdict through `decided_proposal_token`.
   The observer's proposal is never asked aloud, so it must not retire a forget
   preview the user is confirming. Automatic mode never asks (owner, 2 Dec), so
   `observer_plan` only returns `SAVE` or `SKIP`. On `SAVE`, `_write` calls `save_without_asking(...,
   idempotency_key=key)` and returns its `change`. A `MemoryCaptureError` (for
   example `MEMORY_PROPOSAL_TARGET_CHANGED` when the fact Jev compared against
   changed meanwhile) logs `memory observer skipped: <code>` and saves nothing.
   In the save transaction a decided proposal uses Jev's one target instead of
   the regex subject slot (`_previous_and_conflicting` in
   `services/memory_capture.py`), so the existing replace flow writes
   "Updated" with Undo, and the replace guard does not refuse because another
   saved fact shares the slot.
7. **The shared save gate.** `save_without_asking` re-reads the proposal with
   `proposal_summary`, requires `plan_for_proposal("auto", fact, explicit=False,
   negated=negated) is Decision.SAVE`, `latin_only(fact)` (the English keyword
   net cannot judge another script), no `has_long_number`, no
   conflicting fact (this chat's temporary rows do not count, so a fact the
   producer already kept is promoted in place rather than asked about) and no
   `hidden_fact_exists`. It then re-reads the
   effective mode: `off` returns a `MEMORY_OFF` rejection, a mode other than
   `auto` keeps the proposal, and `auto` calls `auto_commit_memory` with
   `MemoryService`. Any leftover doubt keeps the proposal instead of saving it.

```mermaid
sequenceDiagram
    participant W as voice worker
    participant R as POST /memory/observe
    participant O as run_memory_observer
    participant DB as database
    participant J as JevUiClient.ask
    participant D as DeepSeek title model
    participant S as save_without_asking
    participant A as app (sarjy.command)
    W->>W: finalize completed, send metrics
    W->>R: {turn_id}
    R->>O: flag on, guard passed
    O->>DB: _eligible_text (owner, user turn, reply completed, not command or Wordle, no memory tool, auto)
    O->>O: keyword floor
    O->>J: ask(memobs:<turn_id>, observer questions)
    J-->>O: answers or None
    alt SKIP
        O-->>R: None
    else SAVE
        O->>O: one DeepSeek extraction (first person)
        O->>DB: closest saved facts (embedding + keyword search)
        O->>J: ask(memobs:<turn_id>:replace, one replaces_N question per fact)
        J-->>O: which one it replaces, or none
        O->>DB: memory_propose_tool(judged, confirmation_id=key), signed with the verdict
        O->>S: save_without_asking(idempotency_key=key)
        S->>DB: auto_commit_memory (journal + memory)
        S-->>O: change
        O-->>R: change
        end
    end
    R-->>W: {"change": ...}
    W->>A: MemoryChange (Remembered · Undo)
```

## `services/memory_observer.py`

> `apps/api/app/services/memory_observer.py`

Purpose (module docstring): after a finalized user turn the voice worker calls
`POST /internal/agent/memory/observe` in the background; Jev rates the turn and
the server saves, asks or skips. A save returns the journalled change, which the
worker publishes so the app shows "Remembered" with Undo. It runs off the reply
path, behind a default-off flag.

### Constants

| Constant | Value | Meaning |
|---|---|---|
| `MAX_OBSERVER_FACT_CHARS` | `200` | An extracted fact longer than this is rejected. |
| `OBSERVER_FACT_TIMEOUT_SECONDS` | `8.0` | DeepSeek extraction deadline, also the `fetch_observer_fact` default. |
| `MEMORY_TOOL_NAMES` | `("memory_propose", "memory_forget", "memory_recall")` | `tool_calls.name` values that mark a turn as already handled on the reply path. |
| `KEY_PREFIX` | `"memobs:"` | Prefix of the per-turn idempotency key. |
| `_SYSTEM_PROMPT` | at most one durable personal fact about the speaker or someone in their life, written in the first person as the speaker would say it (never "the speaker", "the user" or "they"); only `{"fact": "..."}`; at most 200 characters; only the user's turn; never credentials, identity or card numbers, phone numbers or email addresses; `{"fact": ""}` when none | Extraction prompt. |

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ObserverJev` | Protocol for the injected client: `async ask(request_id, body)`. | → `dict \| None` |
| `parse_observer_fact_content` | Strictly reads the model JSON: a string that parses to a dict whose `fact` is a non-empty string of at most `MAX_OBSERVER_FACT_CHARS`; everything else is `None`. | content → `str \| None` |
| `build_observer_fact_messages` | Builds `[{system: _SYSTEM_PROMPT}, {user: "User: …"}]`, truncating the user text to `MAX_OBSERVER_CHARS`. | user text → `list[dict[str, str]]` |
| `fetch_observer_fact` | `fetch_observer_fact(user_text, *, api_key, transport=None, timeout=8.0) -> str \| None`. Blank key or text → `None`; POSTs `DEEPSEEK_TITLE_URL` with `DEEPSEEK_TITLE_MODEL`, `temperature=0`, `max_tokens=200`, `thinking={"type": "disabled"}` and `stream=False`; `TimeoutError`, `httpx.HTTPError` and `ValueError` → `None`; parses `_message_content(data)`. | user text, key → `str \| None` |
| `observer_key` | `f"{KEY_PREFIX}{turn_id}"[:100]`. | turn id → `str` |
| `reply_key` | `"reply:" + turn_id`, the request id `turn/finalize` gives the assistant reply. | turn id → `str` |
| `turn_armed_memory_proposal` | True when the turn snapshot holds a `memory_proposal` dict, i.e. turn start armed a spoken proposal (`ask` mode); the observer then never writes, so a spoken "no" always wins. | turn → `bool` |
| `turn_in_wordle` | True only when the snapshot's `wordle_open` is `True`; Wordle mode forces memory off. | turn → `bool` |
| `turn_has_memory_tool_call` | True when any `tool_calls` row for this turn has a name in `MEMORY_TOOL_NAMES`, apart from a refused save. | db, turn id → `bool` |
| `_refused_save` | True for a `memory_propose` row whose result status is `rejected` (nothing was saved). | name, result → `bool` |
| `_reply_status` | Status of the reply turn `reply:<turn_id>` in this conversation, or `None`. | db, conversation id, turn id → `str \| None` |
| `_reply_allows_observation` | True when the reply has status `completed`, or `interrupted` for a turn whose prompt left facts to the observer; never `failed`. |
| `_forget_asked_since` | True when a later turn in this chat recorded a `memory_forget` tool call. `_write` checks it for an interrupted reply after the Jev and DeepSeek wait, so a barge-in "no, forget that" is not followed by a late save. | db, conversation id, user turn → `bool` | db, conversation id, user turn → `bool` |
| `turn_left_facts_to_observer` | True only when the snapshot's `AUTOMATIC_MEMORY_SNAPSHOT_KEY` (`automatic_memory_rule`) is `True`; turn start sets it when `persona.AUTOMATIC_MEMORY_RULE` was sent. | turn → `bool` |
| `_already_observed` | True when a `context_operations` row has this `idempotency_key` or a `memory_write_requests` row has this `request_key` for the owner. | db, owner, key → `bool` |
| `_eligible_text` | Every eligibility check in one session (walkthrough step 2); returns the user turn's text or `None`. | sessions, conversation/owner/turn ids, key → `str \| None` |
| `_jev_answers` | Calls `jev.ask` and `parse_observer_response`; any exception logs `JEV_FAILURE` and returns `None`. | jev, key, user text → `ObserverAnswers \| None` |
| `_extract` | One budgeted DeepSeek extraction (no regex wording); re-plans with the keyword floor and returns `(fact, plan)` only when the plan is not `SKIP`. | sessions, user text, floor, answers, DeepSeek key, budget limit, flags → `tuple[str, Decision] \| None` |
| `_write` | Re-checks the conversation, mode and idempotency; proposes with `confirmation_id=key`, `retire_pending=False` and `judged=True`, and re-signs it with Jev's `verdict` (`decided_proposal_token`); on `SAVE`, saves through `save_without_asking` with `idempotency_key=key` and returns its `change`; on `ASK`, leaves the proposal pending. | sessions, ids, key, fact, plan, verdict, embedder, secret → `dict \| None` |
| `_observe` | The internal pipeline: guards, eligibility, credential floor, Jev questions, DeepSeek wording, Jev's replacement verdict (outside any transaction) and write. | sessions, observer inputs → `dict \| None` |
| `run_memory_observer` | Public boundary called by the route; calls `_observe` inside one `try`, logs any escaped exception and returns `None` for it. | sessions, observer inputs → change `dict \| None` |

## `services/memory_save.py`

> `apps/api/app/services/memory_save.py`

Purpose (module docstring): the model and the worker only ever propose; this
module is the one place that decides whether an `auto` proposal may be committed
without a question, so the memory-propose tool and the observer apply the same
checks.

### Constants

| Constant | Value |
|---|---|
| `MEMORY_OFF_NOTE` | "Memory is turned off, so nothing was saved. Tell the user memory is off; do not claim it was saved." |
| `AUTO_SAVED_NOTE` | "Saved. Tell the user in one short sentence what you remembered; the app shows an undo. Do not ask a question and do not offer to save it again." |
| `ALREADY_SAVED_NOTE` | "That is already saved. Tell the user it is already saved; do not propose it again." |
| `SENSITIVE_NOTE` | "Not saved: that is a password, code or other secret, and secrets are never kept." — the background save's answer when Jev's tier is `credential`. |
| `AUTO_SAVE_FAILED_NOTE` | "The save could not be confirmed. Tell the user you could not confirm it was saved; do not claim it was saved and do not ask them to confirm." |

### Symbols

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `finish_background_save` | `finish_background_save(db, embedder, token, *, owner_id, conversation_id, secret, jev=None)`: the second half of a save the propose tool answered `saving` for. A committed replay returns the same change; otherwise `_jev_says_credential` asks Jev's tier, then `auto_save_blocked` and `commit_auto_save` run. | db, embedder, token, ids, secret, Jev → `dict` |
| `TierJev` | Protocol: `ask(request_id, body) -> dict \| None`, the `JevUiClient` shape. | — |
| `_jev_says_credential` | Jev's tier question (`build_tier_request`, `parse_tier_response`) on a tool-proposed fact, under the request id `<confirmation_id>:tier`. It commits the request's read-only transaction first, so Jev is never awaited inside a transaction. No Jev, an exception or an invalid answer leaves the floor alone in charge (returns `False`), so a Jev outage does not stop ordinary saves. | db, Jev, token, ids, secret → `bool` |
| `latin_only` | True only when the text has at least one letter and every letter has a Unicode name starting with `LATIN`. The keyword safety net only knows English, so another script is never judged safe by it. | text → `bool` |
| `save_without_asking` | `save_without_asking(db, embedder, proposed, *, owner_id, conversation_id, secret, idempotency_key=None) -> dict`; the full gate described in the walkthrough. It returns the original proposal when doubtful, `{"status": "rejected", "error": "MEMORY_OFF" \| "MEMORY_SAVE_FAILED" \| "MEMORY_ALREADY_SAVED", "message": …}` on a terminal outcome, or `{"status": "saved", "change_id": …, "change": {id, kind, label, undoable, memory_id}, "message": AUTO_SAVED_NOTE}`; the worker publishes `change` and the model reads only `message`. | db, embedder, proposal, ids, secret, optional key → `dict` |

## Idempotency and budgets

The per-turn key is `memobs:<turn_id>`, truncated to 100 characters by
`observer_key`. It is reused in three places so a retried observe request cannot
write twice: as the Jev `request_id` in `ask`, as the proposal
`confirmation_id` passed to `memory_propose_tool` (which becomes
`memory_write_requests.request_key`), and as the `idempotency_key` passed to
`save_without_asking` and then `auto_commit_memory` (which becomes
`context_operations.idempotency_key`). `_already_observed` checks both the
journal and the proposal row before doing any work, so a repeat of the same turn
writes no second memory and no second journal entry; the journal key is
`memobs:<turn_id>` rather than the usual `memauto:<confirmation_id>`.

The path is budgeted as one Jev request and one `memory_producer` unit per
observed turn. The Jev request is reserved by `JevUiClient._request` against
`jev_daily_requests` (2,000 by default) and is not spent when the turn is
ineligible or hits the keyword floor. The `memory_producer` unit is reserved
against `memory_producer_daily_units` (1,000 by default) immediately before the
DeepSeek extraction, so a `SKIP` before extraction spends no unit. The flag is
`MEMORY_OBSERVER_ENABLED` (`config.memory_observer_enabled`), default `false`;
it is independent of `TEMPORARY_MEMORY_PRODUCER_ENABLED` and of the memory mode,
and the observer still requires an effective mode of `auto`.

## Failure behaviour

- `run_memory_observer` is the only public boundary and catches every
  `Exception`; it logs one warning with `conversation_id`, `turn_id` and
  `owner_id` and returns `None`, so the route answers `{"change": null}`. The
  worker treats an HTTP error or bad JSON the same way: one warning, nothing
  published. The turn is already persisted and spoken either way.
- Ineligibility, a blank secret, a missing Jev client, a keyword-floor hit, an
  already-observed turn, a non-`auto` mode, a blank DeepSeek key, a malformed
  Jev body, a malformed extraction, an empty fact and a `SKIP` plan are all
  silent no-ops.
- A Jev exception logs `memory observer skipped: JEV_FAILURE` and writes
  nothing; a malformed body becomes no answers and is otherwise silent. A budget
  refusal logs `memory observer skipped: BUDGET` and writes nothing. Provider
  timeout, `httpx.HTTPError` and JSON decode failure in `fetch_observer_fact`
  all become `None` and write nothing.
- `save_without_asking` returns a proposal instead of raising when a policy,
  script, long-number, conflict or hidden-fact check is doubtful. A save error
  (`MemoryCaptureError`, `ValueError`, `HTTPException`) rolls back and returns
  `MEMORY_SAVE_FAILED`; a concurrent winner returns `MEMORY_ALREADY_SAVED`. Once
  a write is attempted, the observer never falls back to a question or to a
  claim that the fact was saved.
- **Automatic mode never asks (owner, 2 Dec).**
  - A real fact is saved whatever Jev's confidence, including a
    `health`/`finance`/`third_party` tier. A fact that contradicts a saved one
    replaces it ("Updated", and Undo restores the earlier fact).
  - A retraction (`answers.negated`) is skipped; the chat's temporary memory
    still holds it. A hidden fact, a non-Latin fact or a long number keeps its
    proposal and is not saved.
  - Before 2 Dec, low confidence (`< 0.85`) and the sensitive tiers left a
    pending row that no voice path ever asked about, so those facts were lost.
- **Key width.** `memobs:<turn_id>` is 43 characters.
  `memory_capture_decisions.confirmation_id` was `String(36)` until migration
  0026 widened it to 100. Before that, PostgreSQL rejected every observer save,
  and the request stayed `claimed`. SQLite ignores the length, so the SQLite
  tests passed. `tests/test_memory_auto_postgres.py` (its own CI step) covers it.
- **A database error after the claim** rolls the session back before the claim
  is released (`confirm_memory`), so the request returns to `proposed` instead
  of staying `claimed`.

Tests: `tests/test_memory_observer_route.py` drives turn/start, finalize and
the observe route. It covers:
- flag off, and finalize alone never observing;
- a save returning the change, with Undo removing it;
- the regex wording used without DeepSeek;
- `auto` arming no spoken question, while `ask` keeps it and the observer stays
  out;
- credential and long-number skips, `ask`/`off` modes, Wordle turns,
  unfinished replies, voice commands and an earlier memory tool call;
- another chat's turn, Jev `None`/malformed/timeout, the health floor reaching
  the card, and a non-Latin fact;
- idempotency, a deleted conversation, an armed spoken proposal, a pending
  forget preview staying armed, and an escaped failure.

`tests/test_worker_memory_changes.py` covers the worker side: the
`MemoryChange` contract, malformed changes, observing only a completed and
persisted reply, and publishing a tool auto-save. The `ask` cases are in
`tests/test_jev_ui_commands.py`.

## `services/memory_replacement.py`

> `apps/api/app/services/memory_replacement.py`

Purpose: Jev decides whether a new fact replaces a saved one (owner, 2 Dec: Jev
decides, regex only guards). Runs after the reply and before the save opens its
transaction; never raises.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `ReplacementJev` | Protocol: `ask(request_id, body) -> dict \| None`. | — |
| `ReplacementVerdict` | `replace_id`/`replace_version` of the saved fact to replace, both `None` to keep all. | — |
| `KEEP_ALL` | `ReplacementVerdict()`: replace nothing. | — |
| `SavedFact` | `id`, `content`, `version` of one candidate. | — |
| `_interleave` | Alternates between result lists, closest first, without repeats. | lists → `list[SavedFact]` |
| `closest_saved_facts` | `MemoryService.search_memories` (embedding; a failure logs and falls back) interleaved with `keyword_search` (finds this chat's temporary facts, which carry no vector), versions read in the same session, exact copies of the new fact dropped, capped at `MAX_REPLACEMENT_CANDIDATES`. | memory service, ids, fact → `list[SavedFact]` |
| `decide_replacement` | No candidates → `KEEP_ALL` without a Jev call; else one `jev.ask("<key>:replace", build_replacement_request(...))` and `parse_replacement_response`. Search failure, Jev exception or invalid answer → `None` (undecided). | Jev, memory service, ids, fact, request id → `ReplacementVerdict \| None` |

Tests: `tests/test_memory_jev_contradiction.py`. Live check:
`scripts/jev_contradiction_eval.py` (22 labelled pairs; subject slots 11/22, Jev
22/22 on 2 Dec).
