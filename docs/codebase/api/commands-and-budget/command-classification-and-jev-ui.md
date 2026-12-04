# Command classification and the Jev UI classifier

This file covers the live Jev UI-command path: the store that starts one classification
during `turn/start` and shares it with `/command`
(`services/command_classification.py`), the HTTP client that asks Jev
(`services/jev_ui.py`), and the pure question wording, response validation and decision
tree (`domain/ui_routing.py`). Nothing here applies an effect; the command service does
that with the returned decision.

## Where it sits

- `routes/worker.py` imports `StoredClassifier` and `classification_key`; it starts the
  early call from `_start_early_classification` on `POST /internal/agent/turn/start` and
  wraps the classifier for `/internal/agent/command`.
- `app/main.py` constructs one `ClassificationStore` per app and one `JevUiClient` when
  `jev_commands_enabled` is true and `jev_api_key` is non-empty. Both get `tones=config.persona_enabled`
  (tones ride on the persona), so every request of the process asks the same questions.
- `services/commands.py` receives the classifier as `UiClassifier` and calls it only
  after every deterministic path missed.
- `services/memory_observer.py` calls `JevUiClient.ask` with its own observer body; that
  path shares the same client, reservation, circuit and deadline but does no UI
  classification. See [../memory/observer.md](../memory/observer.md).
- `services/jev_ui.py` imports `JEV_MODEL` and `ReservationRequest` from
  `domain/routing.py`, and `JEV_ENDPOINT`, `JevCircuitBreaker`, `ReservationCallback`
  from `services/jev.py`.
- `services/voice-agent/main.py` imports `FORCED_MEMORY_TOOLS` and
  `FORCED_MEMORY_THRESHOLDS` from `domain/ui_routing.py`, and `WORDLE_OPEN_DETAIL` from
  `wordle_tools.py`.
- The Jev reservation callback (`reserve_jev_request`) writes `development_budgets`.

Source: [`services/command_classification.py`](../../../../apps/api/app/services/command_classification.py),
[`services/jev_ui.py`](../../../../apps/api/app/services/jev_ui.py),
[`domain/ui_routing.py`](../../../../apps/api/app/domain/ui_routing.py).

## Walkthrough

### 1. Start early in `turn/start`

`routes/worker.py` calls `_start_early_classification` for an authorized, non-replayed
turn. It does nothing when the turn is in Wordle mode (the worker answers a guess
locally). Otherwise it calls `ClassificationStore.start` with
`classification_key(conversation_id, request_id)` and the transcript.

`should_classify_early` is a pure-text mirror of the `/command` grammar: it returns true
only when the text is Jev-eligible and neither `parse_exact_command`,
`parse_exclusion_confirmation`, `memory_restore_requested`,
`parse_voice_gender`, `parse_voice_selection` nor `parse_chat_rename` claims it, nor, with `tones` on,
`parse_tone_command` (the tone rows are answered without Jev). A bare "undo" is classified (R2): `/command` decides it
after Jev's answers, so "undo that" after a theme change is not taken as a memory undo. A text that passes this
filter but is later answered by a database-backed path (a voice-catalog lookup) wastes
one request; the docstring accepts that.

`start` expires old entries, deduplicates the same key and text, replaces a changed text,
evicts the oldest entry while at capacity, and creates one task with
`_classify(classifier, request_id, text)`. The task's context is copied and its statement
timer set to `None`, so budget writes do not count in the starting request's
`x-db-ms` / `x-db-statements`. The task is also held in a strong-reference set because
the event loop keeps only weak task references.

### 2. Await the same task in `/command`

The worker wraps the classifier in `StoredClassifier`, keyed by the conversation and
request id. `StoredClassifier.classify` calls `take`; if the stored text matches exactly
it awaits the task through `asyncio.shield`, so a cancelled `/command` does not cancel a
classification that a retry will reuse. If no task is stored it calls the inner
classifier directly.

### 3. Ask Jev once

`JevUiClient.classify` rejects an empty instruction, then delegates to the shared
`JevUiClient._request` helper. `_request` guards first: an empty key or an open circuit
returns `None` without reserving. It builds a `ReservationRequest` for provider `jev`
with `JEV_MODEL`, a fixed input-token estimate and cost 1, then calls the injected
reserve callback under a 0.3 s bound. A reservation exception becomes
`permitted = False`; a reservation timeout logs `RESERVATION` with the caller's label
and returns `None` without touching the circuit (a database problem is not a provider
failure).

With permission it posts through `_post` under the 1.2 s provider deadline. Timeout,
`httpx.HTTPError`, a non-200 status and an unparseable JSON body each record a circuit
failure and return `None`, logging the caller's label (`jev ui classification` or
`jev memory observer`). A parsed JSON body is returned to the caller. `classify` then
runs `parse_ui_response`, records a circuit failure for a semantically invalid body and
a success for a valid one. The connection is a single lazily created `AsyncClient`
(`_connection`) with keep-alive limits and no redirects; `_post` retries exactly once on
`httpx.RemoteProtocolError`, which means a server closed an idle connection rather than
a provider fault. `warm` performs a best-effort `HEAD` with no reservation and no
circuit effect; `aclose` closes and forgets the shared client.

`JevUiClient.ask` reuses exactly the same guards, reservation, deadline and circuit:
it passes the caller's body and label `jev memory observer` to `_request`, records a
circuit success when a JSON body comes back, and returns it. It deliberately performs
no semantic validation, because the observer parses its own answer shape; the caller
owns request construction and response validation.

### 4. Turn the answers into a decision

`build_ui_request` sends the nine questions with an empty recent context. The ninth, `answer` (yes / no / other),
is Jev's answer to an open yes/no question ("End the call?", "Should I remember that?"); it rides every request so
an open question costs no extra round trip, and code reads it only when a question is open and no exact word
matched (`answer_decision`, `answered_family`). The live set `tests/fixtures/jev_answer_live_cases.json` and
`scripts/jev_answer_eval.py` measure it (see `docs/jev-answer-eval.md`).

**In-game question (R3, owner 2 Dec: Jev decides, the grammar is the fallback).** When the turn's frozen
snapshot says the Wordle popup was open (`wordle_open`) and `wordle_enabled` is on, `/internal/agent/command`
passes `wordle_open=True` to the turn's shared classification (`_TurnClassification`) and `_jev_ui_action`, and `build_ui_request(..., wordle_open=True)` adds one more
choice question, `wordle_game` (`WORDLE_GAME_QUESTION`: guess, reveal, reset, quit, status, history, other), to the
same request: no extra round trip. `parse_ui_response(..., wordle_open=True)` then requires that answer too (it is
ignored when it was not asked). `evaluate_wordle_game` turns a confident reveal, reset, quit, status or history
answer into `UiWordleGameDecision`, which `_jev_ui_action` returns before the ordinary decision as
`unsupported_result(detail=WORDLE_GAME_DETAILS[action], spoken=WORDLE_GAME_SPOKEN[action])`
(`WORDLE_REVEAL`, `WORDLE_RESET`, `WORDLE_CLOSE`, `WORDLE_STATUS`, `WORDLE_HISTORY`; the spoken line is the exact
phrase, for a worker that does not know the detail). "guess" and "other" decide nothing: Jev cannot spell, so a
guess stays with the worker's guess parser and the model's submit tool. Exact grammar hits are handled by the client
before any of this and still act at once. `StoredClassifier` skips the early classification for such a turn (turn
start starts none in Wordle mode). The keyword is passed only when true, so a classifier without it keeps working
outside the game. Live set: `tests/fixtures/jev_wordle_live_cases.json`, scored by `scripts/jev_wordle_eval.py`
(2 Dec: grammar on main 21/50 with 5/30 game actions; Jev 49/50 with 29/30 and no false actions; p50 268 ms).
**Random Wordle rounds (`WORDLE_RANDOM_ENABLED`, owner 4 Dec).** `JevUiClient(..., rounds=True)` passes
`rounds=True` to `build_ui_request` and `parse_ui_response`. `_add_round_questions` rewords the route and `wordle`
family to "a Wordle game" (`WORDLE_ROUNDS_FAMILY_CRITERION`: any request to play, including a random, new or another
round), adds the `wordle_daily` family right after `wordle` (`WORDLE_DAILY_FAMILY_CRITERION`: a request that names
today's daily puzzle), and, while the popup is open, replaces the `reset` criterion with "start this game over with
the same word" and adds `another` (a new word) before `other` (`WORDLE_ROUNDS_GAME_CRITERIA`,
`WORDLE_ROUNDS_GAME_OPTIONS`). `_family_options(*, tones, rounds)` lists the families the parser accepts. A
confident `wordle_daily` becomes `UiWordleOpenDecision(daily=True)` and the command detail
`WORDLE_OPEN_DAILY_DETAIL` (`WORDLE_OPEN_DAILY`); a confident `another` becomes `WORDLE_ANOTHER`. The worker plays
them with `wordle-play` `mode="daily"` and `mode="new"`. Off, the request is byte-identical
(`tests/test_jev_wordle_rounds.py`). Live sets: `jev_wordle_rounds_open_live_cases.json` (`jev_ui_eval.py --rounds`)
and `jev_wordle_rounds_game_live_cases.json` (`jev_wordle_eval.py --rounds`). 4 Dec: open 19/19 after naming
"show" and "go back to" in the daily criterion (16/19 before; the three misses chose `wordle_daily` at 0.82–0.83);
game 17/18 with no false actions; the base set with the round options in the request 117/122 against 115/122 off,
every miss also missed off.
**Tones (`PERSONA_ENABLED`, owner 3 Dec: no tone regexes).** With tones on, `build_ui_request(..., tones=True)`
(`_add_tone_questions`) offers a `tone` option on `family` (`TONE_FAMILY_CRITERION`, placed before `none`), names
"how the assistant talks" in the `family` instructions and the `route` `ui_command` criterion, and asks
`TONE_QUESTION`: the 12 kept wheel tones (`emotion_wheel.TONES`), `default` (Sarjy's own character),
`unsupported` (a negative tone, refused honestly) and `none` (`TONE_OPTIONS`). The criteria name the near misses:
the user's own feelings, someone else's behaviour, questions such as "are you serious?", "be honest with me", the
sound or speed of the voice, and edits to the user's own text. `parse_ui_response(..., tones=True)` then accepts the
`tone` family and requires the tone answer (`UiClassification.tone`; `None` when not asked). With tones off the
request body is byte-identical to the one before tones existed. The exact rows (`parse_tone_command`, in
[commands.md](commands.md)) answer the common phrasings first and are the fallback when Jev is unavailable; Jev
decides every other wording ("could you cheer up a bit?").

`parse_ui_response` requires the exact model, an `answers` mapping and one valid answer
per question. `evaluate_ui_classification` then walks the answers:

- first, a `memory_panel`, `memory_mode` or `memory_undo` family (`_MEMORY_FAMILIES`) while
  `_memory_tool_wanted(memory_op)` holds → `None`, so "what do you know about me?" still
  reaches recall and "stop remembering my job" still reaches forget. This comes before the
  compound check: the one-change-at-a-time question would also take the turn and drop the
  forced memory tool;
- a confident `multiple_commands` route → `UiClarificationDecision`;
- a confident `conversation` route → `None`;
- an unconfident family → `None`;
- a confident `wordle` family → `UiWordleOpenDecision` (there is no detail question);
  with the popup already open the game question below decides first;
- a confident `end_call`, `new_conversation` or `mute` family (`CALL_CONTROL_FAMILIES`) →
  `UiConfirmDecision` with `EndCall`, `NewConversation` or `MuteMicrophone`. It is never
  applied: the command service asks first ("End the call?") and acts only on the next "yes"
  (owner decision, 1 Dec; see [commands.md](commands.md));
- a confident `memory_undo` family → `UiMemoryUndoDecision` (the exact "undo" path);
- a confident `tone` family → `_tone_decision`: a confident tone → `UiActionDecision` with `SetTone`, `default` →
  `SetTone(tone=None)`, `unsupported` → `UiToneRefusedDecision` (spoken as `tone_refusal_spoken()`), anything else
  or an unsure answer → `None`;
- a confident `help`, `memory_panel` or `history` family → `UiActionDecision` with
  `ShowHelp`, `OpenMemoryExplorer` or `ShowConversationHistory` (`PANEL_FAMILIES`; no
  detail question, since opening a panel changes nothing);
- a confident theme/captions/speed family → `_detail_decision`, which also requires the
  detail answer to be confident and agreeing;
- a confident `memory_mode` family with a confident `memory_mode` detail → `UiActionDecision`
  with `SetMemoryMode(scope="chat")` (`off`, `ask`, `auto`, or `default` → mode `None`);
  the account default stays exact-only;
- a confident voice family with a gendered value → `UiVoiceGenderDecision`;
- anything else → `None`.

```mermaid
sequenceDiagram
    participant W as voice-agent
    participant API as API worker
    participant CS as ClassificationStore
    participant JC as JevUiClient
    participant B as budget
    participant J as Jev
    W->>API: POST turn/start
    API->>CS: start(key, text, classifier)
    CS->>JC: task: classify(request_id, text)
    JC->>B: reserve one jev request (0.3 s)
    JC->>J: POST build_ui_request (1.2 s)
    API-->>W: turn_id and snapshot
    W->>API: POST /internal/agent/command
    API->>CS: take(key, text)
    API->>CS: await shield(task)
    CS-->>API: UiClassification or None
    API->>API: evaluate_ui_classification
    API-->>W: CommandResult or None
```

The `family` options are `theme`, `captions`, `speed`, `voice`, `wordle`, `help`,
`memory_panel`, `history`, `end_call`, `new_conversation`, `mute`, `memory_mode`,
`memory_undo` and `none`. Each new family's criteria name its not-a-request examples ("how do I
end a call?", "the call ended early yesterday", "new conversation topic: dogs", "I muted the
TV", "undo the last change in my essay"). Call controls were exact-only until 1 Dec, when "Can we
end the call here?" reached the model and the call kept running; because a false positive would
end or reset the call, or mute a microphone that voice cannot unmute, a Jev call control only
ever asks first.

### 5. Record the decision

`services/commands.py::_jev_ui_action` logs one INFO line per Jev-classified turn on the
non-propagating `sarjy.jev_ui` logger (built with `timing_logger`, because uvicorn leaves
app loggers at WARNING): `jev_ui_decision {...}` with compact JSON from
`ui_decision_record`: `request_id` (the `command:` id), `route`/`route_p`,
`family`/`family_p`, `detail`/`detail_p` for a family with a detail question,
`memory_op`/`memory_op_p`, `answer`/`answer_p` and `decision` (`none`, an action kind such as
`OpenMemoryExplorer` or `SetMemoryMode`, `voice_gender`, `clarification`, `wordle_open` or
`memory_undo`). A call control logs its action kind (`EndCall`, `NewConversation`,
`MuteMicrophone`) plus `confirm: "asked"`, since it was asked about rather than applied.
`memory_mode` has a detail question, so its `detail`/`detail_p` are logged too. A failed or
missing classification logs `{"decision":"unavailable","request_id":...}`. The user's
words are never logged, and a deterministic hit before Jev logs nothing.

## `services/command_classification.py`

Purpose: start one Jev classification per conversational turn and let `/command` reuse it
instead of paying for a second request. The store is process-local and holds no effects.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `classification_key` | Builds `"{conversation_id}:{request_id}"`. | ids → `str` |
| `should_classify_early` | True only when the text is eligible and none of the deterministic `/command` parsers claims it. | `text` → `bool` |
| `_Entry` | Dataclass holding `text`, the `asyncio.Task`, and the creation timestamp. | — |
| `ClassificationStore` | Capacity-bounded, TTL-expiring store of in-flight classifications; owns no effects. | — |
| `ClassificationStore.start` | Validates the classifier and text, expires, deduplicates, evicts, detaches the statement timer and creates the task. | `key`, `text`, classifier → `None` |
| `ClassificationStore.take` | Returns the task only when the stored text equals the argument exactly. | `key`, `text` → task `\| None` |
| `ClassificationStore._expire` | Drops entries older than the TTL. | → `None` |
| `ClassificationStore._discard` | Pops the entry only; never cancels the task. | `key` → `None` |
| `_classify` | Runs the classifier and swallows every exception to `None`. | classifier, `request_id`, `text` → `UiClassification \| None` |
| `StoredClassifier` | A `UiClassifier` for one `/command` call that reuses the turn's early task when present. | — |
| `StoredClassifier.classify` | Reuses the stored task with `asyncio.shield`; otherwise calls the inner classifier. | `request_id`, `instruction` → `UiClassification \| None` |

Constants: `CAPACITY = 128`, `TTL_SECONDS = 120.0`.

## `services/jev_ui.py`

Purpose: one HTTP request, a validated immutable result, and no exception ever escapes;
every failure returns `None` so the turn proceeds to the main model.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `UiClassifier` | Protocol for the injected classifier: `async classify(*, request_id, instruction)`. | → `UiClassification \| None` |
| `JevUiClient` | The live HTTP client; requires a callable reserve callback and a positive deadline. | — |
| `JevUiClient.circuit` | Property exposing the shared `JevCircuitBreaker`. | → `JevCircuitBreaker` |
| `JevUiClient.classify` | Rejects an empty instruction, calls `_request`, then validates with `parse_ui_response` and records the circuit outcome. | keywords → `UiClassification \| None` |
| `JevUiClient.ask` | Sends one caller-supplied body through `_request` under label `jev memory observer`; returns the parsed JSON object without semantic validation. | `request_id`, `body` → `dict \| None` |
| `JevUiClient._request` | Shared guard/reserve/post helper: empty key, open circuit, reservation bound, 1.2 s provider deadline, circuit failures, parsed JSON return. | `request_id`, `body`, `label` → `dict \| None` |
| `JevUiClient.warm` | Best-effort `HEAD` to reuse a live connection; no reservation and no circuit effect. | → `None` |
| `JevUiClient._post` | Sends bearer auth and the JSON body; retries once on `httpx.RemoteProtocolError`. | `body` → `httpx.Response` |
| `JevUiClient._connection` | Lazily creates one process-wide `AsyncClient` with keep-alive limits, the provider timeout and no redirects. | → `httpx.AsyncClient` |
| `JevUiClient.aclose` | Closes and forgets the shared client. | → `None` |

Constants: `_ESTIMATED_INPUT_TOKENS = 900`, `UI_DEADLINE_SECONDS = 1.2`,
`RESERVATION_DEADLINE_SECONDS = 0.3`, and `KEEP_ALIVE` (20 connections, 4 keep-alive,
60 s expiry).

## `domain/ui_routing.py`

Purpose: pure question wording, strict response validation and the decision tree; no
provider I/O.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `UiAnswer` | One answer: `choice` (1-40 chars) and `probability` in `[0, 1]`. | — |
| `UiClassification` | Immutable answers to all nine questions: route, family, theme, captions, speed, voice, memory_op, memory_mode, answer. `memory_mode` (0.0 `none`) and `answer` (0.0 `other`) have defaults only for hand-built classifications; `parse_ui_response` still requires them. | — |
| `UiActionDecision` | Decision carrying a typed `Action`. | — |
| `UiVoiceGenderDecision` | Decision carrying `"male"` or `"female"`. | — |
| `UiClarificationDecision` | Decision with the single-change spoken line `MULTIPLE_COMMANDS_SPOKEN`. | — |
| `UiWordleOpenDecision` | Decision that the worker should run the daily Wordle play. | — |
| `UiWordleGameDecision` | A game action Jev heard while the popup is open (`reveal`, `reset`, `quit`, `status`, `history`). | — |
| `evaluate_wordle_game` | `UiWordleGameDecision` for a confident game action; `None` for no answer, guess, other or an unsure answer. | `UiClassification` → decision or `None` |
| `UiConfirmDecision` | A call control Jev heard (`CallControl`: `EndCall`, `MuteMicrophone` or `NewConversation`); the application asks first and acts only on "yes". | — |
| `UiMemoryUndoDecision` | Undo the last memory change through the exact "undo" path. | — |
| `UiToneRefusedDecision` | A negative tone Jev heard (tones on); `_jev_ui_action` answers with `TONE_UNSUPPORTED` and `tone_refusal_spoken()`. | — |
| `_add_round_questions` | Rounds on: the round wording, the `wordle_daily` family after `wordle`, and the in-game `another` option and same-word `reset`, on a copy. | questions `dict` → `None` |
| `_family_options` | The family choices the parser accepts: the base set, plus `wordle_daily` with rounds and `tone` with tones. | keyword `tones`, `rounds` → `tuple[str, ...]` |
| `_add_tone_questions` | Tones on: the `tone` family option before `none`, the family and route wording, and `TONE_QUESTION`, on a copy. | questions `dict` → `None` |
| `_tone_decision` | A confident tone answer → `SetTone` (`default` → `None`) or `UiToneRefusedDecision`; anything else `None`. | `UiAnswer \| None` → `UiDecision \| None` |
| `build_ui_request` | Returns a fresh deep copy of the questions in the `{model, state, questions}` body; `wordle_open` adds the game question and `tones` the tone family and question. | `instruction`, `wordle_open`, `tones` → `dict` |
| `ui_text_is_eligible` | Non-empty, at most 160 characters and at most 25 words. | `text` → `bool` |
| `parse_ui_response` | Rejects a non-mapping, wrong model or missing `answers`; every expected question must parse, while extra answer keys are ignored. | `body` → `UiClassification \| None` |
| `_parse_answer` | Requires `type == "choice"`, a known option, a `probabilities` map keyed only by options that includes the choice (or a flat `confidence`), and a finite value in `[0, 1]`; booleans are rejected. | raw answer, options → `UiAnswer \| None` |
| `_confident` | `probability >= CONFIDENCE_THRESHOLD`. | `UiAnswer` → `bool` |
| `_memory_tool_wanted` | True when the memory answer would force a memory tool at the worker's thresholds (`FORCED_MEMORY_THRESHOLDS`); then the memory families step aside. | `UiAnswer` → `bool` |
| `_detail_decision` | Turns a confident detail answer into a theme, captions, speed, voice-gender or chat-scope memory-mode decision. | family, detail → `UiDecision \| None` |
| `evaluate_ui_classification` | Walks the decision tree described above. | `UiClassification` → `UiDecision \| None` |
| `ui_decision_record` | Choices, probabilities and the decision label for the per-turn log line; never text. | `UiClassification`, decision → `dict` |
| `answer_decision` | Jev's confident yes (`True`) or no (`False`) to an open question, else `None` (also when Jev is missing). | `UiClassification \| None` → `bool \| None` |
| `answered_family` | The family Jev confidently heard (not `none`), so a caller can refuse "yes, dark mode" as an answer. | `UiClassification \| None` → `str \| None` |
| `memory_undo_heard` | Jev confidently heard the `memory_undo` family or a `restore` memory_op. | `UiClassification \| None` → `bool` |
| `memory_tool_wanted` | The worker will force a memory tool for this classification (`_memory_tool_wanted` on `memory_op`). | `UiClassification \| None` → `bool` |
| `memory_op_is_none` | Jev is confident the turn is not about long-term memory. | `UiClassification \| None` → `bool` |

`UiDecision` is the union of the six decision types.

Constants and tables: `CONFIDENCE_THRESHOLD = 0.85`, `MAX_UI_COMMAND_CHARS = 160`,
`MAX_UI_COMMAND_WORDS = 25`, `SPEED_STEP = 0.1`; `FORCED_MEMORY_TOOLS` maps
`remember → propose_memory`, `forget → propose_forget`, `recall → recall`;
`FORCED_MEMORY_THRESHOLDS` uses 0.85 for remember and 0.75 for forget/recall;
`MULTIPLE_COMMANDS_SPOKEN`, `WORDLE_OPEN_DETAIL = "WORDLE_OPEN"` and
`WORDLE_OPEN_SPOKEN`; `_SCOPE` is the shared instruction-scoping text; `QUESTION_OPTIONS`
and `UI_QUESTIONS` hold the option sets and wording. `_THEMES` and `_GENDERS` are the
small decision lookups; `_DETAIL_FAMILIES` names the families answered by a detail
question and `PANEL_FAMILIES` maps `help`, `memory_panel` and `history` to their actions;
`CALL_CONTROL_FAMILIES` maps `end_call`, `new_conversation` and `mute` to the call control
asked about; `_MEMORY_MODES` maps the `memory_mode` answers to modes; `_MEMORY_FAMILIES` names
the families a confident `memory_op` vetoes.

## Invariants and gotchas

- The store is process-local by design. A restart, eviction or retried `turn/start` with
  other text just means `/command` classifies for itself; it is never a correctness
  dependency.
- `start` keeps a strong reference to every running task until it finishes, because the
  event loop keeps only weak references.
- Early request ids are `"ui-early:" + sha256(key)[:32]`, distinct from the `/command`
  request id. It is still one HTTP request either way.
- `_discard` never cancels: a `/command` may be awaiting the task, and cancellation would
  abort that request instead of producing a clean miss.
- The early task is detached from the starting request's statement timer, pinned by
  `tests/test_early_classification.py::test_the_early_task_is_outside_the_starting_requests_statement_timer`.
- Wordle-mode turns start no early classification.
- `should_classify_early` is a pure-text mirror; one wasted request is the accepted cost
  of a database-backed path answering later.
- Fail-open for the turn and fail-closed for spending: no reservation means no request;
  any provider failure returns `None` and the main model answers.
- A reservation timeout logs `RESERVATION` and does not touch the circuit; a reservation
  exception is swallowed to `permitted = False` without a log.
- The circuit breaker sees only provider or validation failures: timeout,
  `httpx.HTTPError`, non-200 and invalid body. A valid body resets it. Three consecutive
  failures open a 300 s bypass window (the shared `JevCircuitBreaker` defaults).
- `classify` never retries a non-200 and never raises.
- A stale idle connection is retried once; that retry is not a provider failure.
- `ReservationRequest.estimated_cost_micro_usd` is 1 in the client, but the production
  callback ignores the request body and reserves exactly one request unit against
  `jev_daily_requests`.
- `parse_ui_response` is strict per question: it iterates the nine expected names, and a
  missing or invalid answer to any of them rejects the whole body. Extra keys under
  `answers` are ignored, and there are no partial decisions.
- `_parse_answer` accepts either a `probabilities` map whose keys are all drawn from the
  question's options and which contains the selected choice, or a flat `confidence`; the
  stored `probability` is the selected choice's own value, not a vendor-level confidence.
- `memory_op` is parsed and exposed; in this area it only vetoes the memory families. `domain/memory_observer.py`
  imports the private `_parse_answer` and the shared threshold, a layering smell.
- The live client's 1.2 s provider deadline is longer than the older routing client's
  0.75 s total deadline.

## Tests

- `tests/test_early_classification.py` — reuse once, one early call per conversational
  turn, no Wordle call, no call for deterministic texts, replay handling, fallback,
  prefilter parity, forget reaching Jev, store dedupe/replacement, capacity and TTL,
  cancelled command not cancelling the task, failing classifier as a miss, slow
  reservation, reservation past its bound not tripping the circuit, eviction not
  cancelling, statement-timer exclusion.
- `tests/test_jev_ui_commands.py` — decision table (including the panel families and
  their confidence gate), the per-turn decision log line, recorded live answers, immutability,
  threshold inclusivity, malformed payloads, request shape and eligibility, question
  wording, Wordle family, client validation and failure statuses, timeout, transport
  error, circuit opening, missing key and denied reservation, mandatory reserve callback,
  connection reuse and close, stale-connection retry, ledger limit.
- `tests/test_memory_observer.py` — shares `CONFIDENCE_THRESHOLD`.
