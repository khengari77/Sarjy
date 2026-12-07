# Tools, memory and commands

This file covers everything that can trigger work outside the ordinary "model answers the user"
path: the model-facing tools (weather, three memory tools, the five inherited Wordle tools), the
memory consent state machine that decides whether a lasting fact is saved or hidden, the command
lookup that lets the API replace the model's answer, the Wordle hooks that keep game speech
deterministic, and the `WordleClientState` plus data/RPC surface shared with the web client.

Source: [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py). Inherited
Wordle tools: [`services/voice-agent/wordle_tools.py`](../../../../services/voice-agent/wordle_tools.py).

## Tools the agent exposes

| Tool | Defined in | Route | Answers with |
|---|---|---|---|
| `get_current_weather` | `main.py` | `POST /internal/agent/tool/weather` | JSON weather data for the model. |
| `web_search` | `main.py` | `POST /internal/agent/tool/web_search` | JSON web results for the model; listed only when the API's bootstrap says `web_search` (see [`web-search.md`](../../api/platform/web-search.md)). |
| `propose_memory` | `main.py` | `POST /internal/agent/tool/memory-propose` | A message; a successful proposal arms the consent question. |
| `propose_forget` | `main.py` | `POST /internal/agent/tool/memory-forget` | A message; a preview may arm the exact spoken question. |
| `recall` | `main.py` | `POST /internal/agent/tool/memory-recall` | JSON saved facts for the model. |
| `play_wordle` | `wordle_tools.py` | `POST /internal/agent/tool/wordle-play` | A message; publishes `sarjy.wordle` `open`. |
| `submit_wordle_guess` | `wordle_tools.py` | `POST /internal/agent/tool/wordle-guess` | A message; may publish `confirm_guess`. |
| `wordle_status` | `wordle_tools.py` | `POST /internal/agent/tool/wordle-status` | A message with the board. |
| `reset_wordle` | `wordle_tools.py` | `POST /internal/agent/tool/wordle-reset` | A message; asks for a spoken yes before resetting. |
| `close_wordle` | `wordle_tools.py` | `POST /internal/agent/tool/wordle-close` | A message; publishes `sarjy.wordle` `close`. |

All tools use `app.domain.tool_operations.operation_key(turn_id, call_id)` as `request_id`, which
makes a retried tool call idempotent at the API. The tools defined in `main.py` record
`t_tool_start_ms` and `t_tool_end_ms` as offsets from the turn hook anchor.

### Weather and recall continue to the model

`get_current_weather` and `recall` return data the model must read before it can answer, so their
result goes back to the model for a second call. The other tools answer with deterministic speech.
A completed `get_current_weather` or `recall` result is also recorded in `data_tool_turns`, which
pauses the next-request prediction for two turns (see `turn-lifecycle.md`).

## Memory tools

### `get_current_weather`

Not a memory tool, but the pattern the others follow. Its description tells the model to always pass
the country when known as an ISO code (city "Riyadh", country "SA") and to follow the message of an
error result. It requires `current_turn` (otherwise
`ValueError("TOOL_TURN_REQUIRED")`), records the tool start, posts `{city, country, turn_id,
request_id}`, calls `raise_for_status()` and returns the JSON body. A refusal or failed lookup comes
back as a 200 `{"error", "message"}` body, which the model reads as is; only a body without `error`
marks the turn in `data_tool_turns`. Its `finally` records the tool
end. Unlike memory tools it does **not** catch errors: weather is model-facing data, so a failed
call surfaces to the SDK instead of being turned into a claim.

### `_memory_tool`

The shared memory-tool transport. It requires `current_turn`, records the start, posts
`/internal/agent/tool/{path}` with the tool arguments plus `turn_id` and `request_id`, and maps a
failure to `{"error": "MEMORY_TOOL_FAILED", "message": FAILED_NOTE}`. `FAILED_NOTE` says the tool
failed, nothing was saved, excluded or changed, and the model must not claim otherwise. The
docstring states the rule: "a failure is reported as not-done, never raised as success."

A successful body is returned when it is a dict and either has no `error` or has
`status == "rejected"`. A `rejected` body reaches the model with its own message (for example
"already saved") instead of the generic failure note. The `finally` records the tool end.

### `propose_memory`

The only tool path that creates a save proposal. `compile` can also arm one from the turn
snapshot's `memory_proposal` (see the consent state machine below).

1. On the turn that answered a previous confirmation (`current_turn == decision_turn`) it returns
   `DECISION_TURN_NOTE` without calling the API. The note tells the model the user is answering the
   previous confirmation and must not propose anything this turn.
2. `_memory_tool("memory-propose", fact=fact)`, plus `background_save=True` when
   `MEMORY_BACKGROUND_SAVE` is on. `_memory_tool` first waits for any background save in flight
   (`_settle_memory_saves`), so a second fact, a forget or a recall sees it.
3. When the body status is `"proposed"`, `proposal` is a dict and `proposal["token"]` is a string,
   it disarms any previous proposal, stores the new one, sets `memory_question_turn` and
   `tool_armed_turn` to the current turn, and clears `forced_speech`.
4. When the body status is `"saved"` (the server's `auto` mode saved it at once) and the body's
   `change` is valid for `memory_change_command`, it publishes that change as a `MemoryChange`
   command in a tracked task, so the app shows "Remembered: … · Undo" without delaying the reply.
5. When the body status is `"saving"` with a string `token` and `spoken` (Automatic mode, the
   server's checks passed, nothing written yet), it sets `tool_armed_turn`, stores
   `forced_speech = (current_turn, spoken)` so the continuation speaks the fixed line with no model
   call (unless a consent question is due this turn, which is spoken instead), and starts `_finish_memory_save(token)` in `memory_saves` and `pending`. That task posts
   `/internal/agent/memory/save` (`MEMORY_SAVE_TIMEOUT_SECONDS`, one retry on a transport error or
   5xx; the commit is idempotent per proposal), publishes the returned change as a `MemoryChange`,
   says nothing for `MEMORY_ALREADY_SAVED`, and otherwise notifies `MEMORY_SAVE_FAILED`. The next
   turn's `compile`, any memory tool and the observer wait for it first, at most
   `MEMORY_SETTLE_SECONDS` (8 s); a slower save keeps running and still lands.
6. With background saves on, a `MEMORY_ALREADY_SAVED` rejection that carries the server's `spoken`
   line ("That's already saved.") is spoken through `forced_speech` instead of a second model call,
   unless a consent question is due.
7. It returns the body's `message` or `FAILED_NOTE`. Steps 3–6 live in `_take_propose_result`, which
   the direct path for an exact "remember that X" (`_direct_fact`, see `reply-pipeline.md`) shares.

The worker itself never saves: in `ask` mode saving requires the user's confirmation through
`_resolve_memory`, and in `auto` mode the server decides and the worker only shows the result. The SDK's
continuation inference for the same turn finds the question due and speaks it from `_reply`'s
deterministic question branch, so the model cannot paraphrase it.

### `propose_forget`

1. The same decision-turn guard returns `DECISION_TURN_NOTE`.
2. `_memory_tool("memory-forget", topic=topic, scope=scope)`.
3. When `spoken` is a non-empty string, the body has no `error`, and status is one of `hidden`,
   `not_hidden` or `proposed`, it disarms any remember proposal (only one flow may be armed), sets
   `tool_armed_turn` and stores `forced_speech = (current_turn, spoken)`.
4. It returns the body's `message` or `FAILED_NOTE`.

The docstring states that a forget only previews: the app says how many it found and asks once
before hiding anything. The stored `spoken` question is delivered by `_fixed_reply` on the
continuation inference after the tool result, so the model cannot paraphrase or skip it.

### `recall`

`_memory_tool("memory-recall", query=query)` then `json.dumps(body, ensure_ascii=False)`. It is
read-only and its result returns to the model as a tool result.

## Consent state machine

Consent is bound to one proposal identity, `_proposal_key(proposal) == (confirmation_id,
confirmation_revision)`, and it requires evidence that the exact question was heard, not merely
yielded.

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Proposed: propose_memory returns proposed, or compile arms the snapshot proposal
    Proposed --> QuestionYielded: _reply yields the exact question and sets memory_question_key
    QuestionYielded --> Heard: _schedule_prompt_confirmation sees a clean playout
    QuestionYielded --> Disarmed: next turn compile sees prompted key != proposal key
    Heard --> Affirmative: _memory_decision save, or _clarify_decision replace
    Heard --> Negative: _memory_decision discard, or _clarify_decision discard
    Heard --> Disarmed: unrelated utterance
    Affirmative --> Outcome: _resolve_memory 2xx
    Negative --> Outcome: _resolve_memory 2xx
    Disarmed --> Outcome: memory_outcome = not_saved
    Outcome --> Idle: _reply consumes the note, or the next compile clears it
    Affirmative --> Clarify: non-2xx MEMORY_CLARIFICATION_REQUIRED with a string token
    Clarify --> QuestionYielded: replacement question is due
```

### Decision phrases

`_memory_decision(text)` and `_clarify_decision(text)` are deliberately small exact-match
classifiers, not model calls.

- Both normalize by casefolding, collapsing whitespace, and stripping leading/trailing spaces and
  the punctuation `.!?;:`. `_memory_decision` also replaces commas with spaces first;
  `_clarify_decision` additionally maps the curly apostrophe to a straight one.
- `_memory_decision` returns `"save"` for affirmatives such as `yes`, `yeah`, `sure`, `ok`,
  `go ahead`, `save it`, `remember it`, `confirm`, and `"discard"` for negatives such as `no`,
  `nope`, `don't`, `not now`, `skip`, `cancel`, `discard`, `forget it`. Anything else is `None`.
- `_clarify_decision` returns `"replace"` for phrases such as `replace`, `replace it`,
  `use the new one`, `update it`; and `"discard"` for `no`, `cancel`, `keep`, `keep it`,
  `keep the old one`, `decline`. Anything else is `None`.

The sets are the fast path and the fallback. On a miss ("yeah sure", "nah", "hmm not now"),
`SarjyAgent._jev_memory_answer` reads Jev's answer for the turn from the read-only `/internal/agent/command/peek`
(the classification turn/start already started, so no new Jev request), and `_jev_memory_decision` maps a confident
(`CONFIDENCE_THRESHOLD`) yes to `"save"` (`"replace"` for a replacement question) and no to `"discard"`. No confident
answer, a peek failure or an answer that also named a request leaves `None`: the one-shot proposal is disarmed with
`not_saved` instead of guessing.

### Resolution: `_resolve_memory`

`_resolve_memory(decision)` posts `{"token": proposal["token"], "decision": decision}` to
`/internal/agent/memory/confirm` and updates the consent state:

- On `httpx.HTTPError`: clear the proposal, `memory_clarify` and `memory_question_turn`; set
  `memory_outcome = "failed"`; notify `MEMORY_SAVE_FAILED` when `notify` exists.
- On any non-success response: parse `detail` when it is a dict; notify the detail's `code` or
  `MEMORY_SAVE_FAILED`.
- On success: clear the proposal, clarification flag, question turn and both keys; read `status`;
  set `memory_outcome` to `"replace"` when status is `corrected` or `retracted`, otherwise to the
  decision itself (`save`, `discard` or `replace`).
- On any non-success response whose dict `detail` has `code == "MEMORY_CLARIFICATION_REQUIRED"` and
  a string `token`: adopt a new proposal built from the old one, with the server's token,
  `confirmation_id`, `confirmation_revision`, `target_id`, `target_version` and `question`; set
  `memory_clarify = True`, clear both keys, and set `memory_outcome = "clarify"`. The comment
  explains that the old token can never authorize a replacement and the replacement question must
  name the existing fact rather than repeat the initial save question.
- Any other non-success: clear the proposal, the clarification flag, the question turn and both
  keys, and set `memory_outcome = "failed"`.

### Question delivery and playout

- `_question_due()` is true when a proposal exists and `memory_question_key !=
  _proposal_key(proposal)`. It means the question text has not been yielded for this revision.
- `_reply` yields the question once and sets `memory_question_key`. It does not arm consent.
- `_schedule_prompt_confirmation(key, handle)` starts a background task that awaits
  `handle.wait_for_playout()`. It returns without arming when the wait raises, when the handle was
  interrupted or carries an exception, or when the proposal identity changed. Otherwise it sets
  `memory_prompted_key = key`.
- On the next `compile`, a proposal whose key differs from `memory_prompted_key` is disarmed with
  `memory_outcome = "not_saved"`: the specific question was never delivered, so the utterance
  cannot be consent for it.

### Consent bookkeeping

| Symbol | What it does | Invariants |
|---|---|---|
| `_proposal_key` | Returns `(confirmation_id, confirmation_revision)`. | `(None, None)` for no proposal; the identity consent is bound to. |
| `_question_due` | True when a proposal exists and its key differs from `memory_question_key`. | Separates "question yielded" from "question heard". |
| `_disarm_memory_proposal` | Clears the proposal, clarification flag, question turn and both keys. | Called before arming a new proposal and before deterministic Wordle speech, so only one flow is armed and no stale question follows. |
| `_schedule_prompt_confirmation` | Starts the nested `mark_after_playout` task that arms consent after a clean playout. | Returns without arming on a playout error, a barge-in, a handle exception or a changed proposal; the task is tracked in `pending`. |

### Outcome notes

When `_reply` reaches the normal model path with a `memory_outcome`, it pops the outcome and
appends a trailing system message with `_with_memory_note`:

| Outcome | Note to the model |
|---|---|
| `save` | Confirm the save succeeded. |
| `failed` | Apologise; do not claim it was saved. |
| `discard` | The user declined; do not claim it was saved. |
| `clarify` | An existing fact conflicts; ask to replace it and do not claim a save before confirmation. |
| `replace` | The earlier fact was updated. |
| `not_saved` | The pending memory was not saved; do not claim it was saved. |

The note is a new trailing system message because, as the docstring explains, `instructions`
mirrors `messages[0]` and adapters build the provider request from `messages`; editing only
`instructions` would make the note dead data. A trailing message also keeps the cached start of
the prompt intact.

### Forced memory choice

`_forced_memory_choice(message_id, available)` lets Jev's `memory_op` answer force one memory tool
on the **first** inference of a turn:

1. It returns `None` when the message is already in `memory_forced`, or when
   `current_turn == decision_turn`.
2. It reads `memory_ops[message_id]`, which `command_for` stored from the command response. A
   non-dict or missing answer returns `None`.
3. It maps `choice` through `FORCED_MEMORY_TOOLS` and `FORCED_MEMORY_THRESHOLDS` from
   `app.domain.ui_routing`.
4. It refuses when the tool is unknown, the threshold is missing, the tool is not in the offered
   schemas, `probability` is a bool or not a number, or the probability is below the threshold.
5. Otherwise it adds the message id to `memory_forced` and returns an OpenAI-style
   `{"type": "function", "function": {"name": tool}}` for `tool_choice`.

Only the first inference is forced, so a continuation after the tool result cannot loop. Anything
missing or below threshold is not forced, and the model answers normally.

## Commands

"Command" here means a server-side interpretation of a finalized turn, not an exact Wordle
grammar command. Exact Wordle commands are suppressed before any API turn call and answered by the
web client through `sarjy.say`; the command endpoint is for server-side UI actions and for Jev's
`memory_op` answer.

### `command_for`

- Once per message id, through `self.commands`.
- Posts `{"turn_id": prepared[message.id]["turn_id"]}`.
- On success records `command_server_ms`, `command_db_ms` and `command_api_headers_ms`, reads
  `command` and `memory_op`; a dict `memory_op` is stored in `memory_ops[message.id]`.
- On `httpx.HTTPError`, `ValueError`, `KeyError`, `TypeError` or `AttributeError`: retry once only
  when the error is an `httpx.TransportError` or an HTTP status of 500 or above. A non-retryable
  error, or a second failure, logs and leaves `command` as `None`.
- Always records `command_ms`, `t_command_begin_ms` and `t_command_end_ms` first-only.
- Returns the cached command or `None`.

The retry is safe because the request id derives from the source turn and the endpoint replays a
committed result, so a retry cannot double-apply. If both attempts fail, the turn continues
conversationally and no success is spoken.

### `_command_speech`

- For `WORDLE_OPEN_DETAIL` (`"WORDLE_OPEN"`), the loose "let's play Wordle" command runs the same
  server play as the `play_wordle` tool:
  - popup already open: `_wordle_direct("wordle-status", turn=turn_id)`, or `WORDLE_ALREADY_OPEN`
    when the status read returns nothing;
  - popup closed: `_wordle_direct("wordle-play", turn=turn_id)`, or the command's own `spoken`
    line when the play fails.
  - The command is not published. The play itself publishes `sarjy.wordle`.
- For a Jev game detail (`WORDLE_GAME_ACTIONS`: `WORDLE_STATUS`, `WORDLE_HISTORY`, `WORDLE_RESET`,
  `WORDLE_CLOSE`, `WORDLE_REVEAL`), `_wordle_game_speech` runs it for the action and turn id, or the command's
  `spoken` exact-phrase hint when it returns `None`:
  - nothing runs once the popup has closed (`wordle_active()` false);
  - status and history read `wordle-status`, reset runs `wordle-reset` (which asks for a voice yes), quit runs
    `wordle-close`, all through `_wordle_direct(..., turn=turn_id)`;
  - reveal (giving up) runs `wordle-hint` and speaks the server's line: a hint mid-game ("You haven't tried A.
    How about Aster?"), the answer only once the game is over (owner, 3 Dec). Nothing is asked first.
- For every other command: `_publish_command(command)` then return `command["spoken"]`.
- It sets `call_question_open` when the command's `detail` is in `CALL_CONFIRMATION_DETAILS`
  (`CONFIRM_END_CALL`, `CONFIRM_NEW_CONVERSATION`, `CONFIRM_MUTE`): Jev heard a call control and
  the API asked first ("End the call?") instead of acting. The question is still published, so
  the web shows it; it has no client effect (`needs_confirmation`, no `action`). Any other command
  clears the flag.

### `_note_call_answer`

`compile` calls it for a new message before `_start_speculation`. When `call_question_open` is set it
records the message id in `call_answer`, whatever the words: Jev's answer at `/command` decides "yeah sure" or "nah"
as well as the exact words (R2). Either way it closes the question, because only the very next utterance can answer
it. A turn whose
id is `call_answer` gets no speculative start and no held early reply, and `_open_early_turn` waits
for the turn hook: `/command` answers it, running the stored control on "yes" (published and
spoken through `_command_speech` like the exact phrase) or saying nothing changed on "no". The API
owns the pending state (`services/call_confirmations.py`); these two fields only keep model calls
off a turn the application owns.

### `_publish_command`

The effect is already committed before publication. The method tries `self.publish(dict(command))`
at most twice; both attempts failing sets `command_resync_required` and logs an error. It never
retries the command itself: the comment says the UI did not receive a committed effect, so the next
turn boundary is asked to resync the server snapshot.

### `_publish_resync`

Called by `compile` at each turn boundary. When `command_resync_required` is set and a publish
callback exists, it publishes `{"resync": True}` on `sarjy.command`. Success clears the flag; a
failure logs and leaves the flag set for the next turn. At most once per turn boundary.

### `publish_command`

The module-level publisher bound in `entrypoint` as `partial(publish_command, ctx.room)`. It sends
`json.dumps(dict(command))` reliably on topic `sarjy.command`, the one authoritative result for
the shared UI store.

## Wordle hooks

### Tool list: `_offered_tools`

Every request's tool list goes through `SarjyAgent._offered_tools`: it drops `web_search` unless the bootstrap
turned it on, then applies `_wordle_tools`.

### Tool list: `_wordle_tools`

- If the current turn is in `wordle_calls` (a Wordle tool already ran this turn), return the list
  unchanged so the continuation request keeps the same schema.
- Popup open: keep only `WORDLE_GAME_TOOLS - {"play_wordle"}`. Memory and weather tools are
  withdrawn while the game is open, and `play_wordle` is withdrawn because a game already exists.
- Popup closed: remove every tool in `WORDLE_GAME_TOOLS`.

The offered list depends only on the popup state and on whether a tool already ran, not on the
utterance, so the provider's cached prompt prefix survives transitions. The docstring notes that
opening the game belongs to the exact "play Wordle" grammar and the UI classifier, and the shared
tool guard still refuses an unsaid guess.

### Direct speech: `_wordle_turn_speech`

- It takes `turn = current_turn` and pops any lines accumulated in `wordle_spoken[turn]`. Spoken
  lines from a Wordle tool win and are joined.
- With the popup closed it returns `None`.
- A whole-utterance close request (`is_close_request`, the shared grammar's `quit` and `quit_active`
  phrases) runs `_wordle_direct("wordle-close")`. The web client normally answers those first and the
  worker suppresses the turn, so this is the fallback.
- Otherwise `extract_guess(text)`: when the utterance is one five-letter word, or five spelled
  letters with at most two other words that could be their spoken form (fillers ignored; a question or a
  negation of the letters gives no guess; six letters with one doubled, "G g r e a t", are read as the five),
  it runs
  `_wordle_direct("wordle-guess", word=word, confirm=not counts_at_once(text))`. Only a clean
  spelling counts immediately; a spoken word (any word, even "great"), a repaired doubled letter, or
  letters with a negation or a question opening, is read back and counts only after a yes.
- No guess but a spelled run of four or more single letters that is not five (`spelling_miscount`): it
  says "I heard N letters: …. Please spell five letters." instead of nothing.
- Any other non-guess utterance returns `None`, so the normal reply path continues.

When a direct line exists, `_serve` yields it as the whole answer, disarms any memory proposal and
does not call the model.

### Prose guard: `_guard_wordle_prose`

While the popup is closed, the stream passes through untouched. While it is open, every chunk is
buffered and, when no chunk carries a tool call, `_wordle_prose_replacement` decides whether the
prose is replaced:

- A read-back or confirmation question (`reads_back_guess`: five single letters in a row, "is that
  your guess", "say yes") becomes the real submit: `extract_guess(current_text)` or the letters the
  model read back (`read_back_letters`) go to `_wordle_direct("wordle-guess", ..., confirm=True)`:
  the model only asked, so the server reads the guess back and the client arms the yes. The submit guard refuses letters the user did not say; then, or when there are
  no letters, the nudge (`_wordle_nudge`) is spoken instead. Only the submit tool reads a guess back.
- A claim of marks, attempts or an outcome (`claims_game_state`) becomes
  `_wordle_direct("wordle-status")`; a failed read keeps the original prose.
- Once the game is won or lost (`wordle_finished`), a line asking for a guess (`ASKS_FOR_GUESS`)
  becomes `WORDLE_FINISHED_NUDGE`.
- Otherwise the buffered chunks are yielded in order.

### Fixed lines: `_fixed_reply` and `_wordle_nudge`

`_fixed_reply` first delivers a `forced_speech` that belongs to exactly this turn, once, and clears
it. Then, while the popup is open, when no question is due and no memory outcome is pending, a bare
yes or no (`is_yes_or_no`; the client takes yes/no itself while it waits for one, so nothing is
waiting) returns `NO_GUESS_WAITING`, or `WORDLE_FINISHED_NUDGE` once the game is won or lost.
Everything else goes to the model under the Wordle prompt with the Wordle tools (including
`close_wordle`). The comment: a consent question armed before the popup opened is still asked; the
line never swallows it. `_wordle_nudge` is `WORDLE_MODE_NUDGE`, or `WORDLE_FINISHED_NUDGE` once the
game is finished, so no line asks for a guess after a win or loss.

### Suppression and shared state

- `is_command` is the closure in `entrypoint`:
  `is_wordle_command(text, answer_pending=wordle_state.pending, wordle_active=wordle_state.active)`. A message
  it accepts is added to `suppressed` at the hook and never reaches the model.
- `_wordle_tool` (inherited) adds the turn to `wordle_calls` and appends the server's `spoken`
  lines to `wordle_spoken[turn]`. `_wordle_direct` runs the tool with a synthetic call id and pops
  those lines for the exact turn.
- The inherited tools publish `sarjy.wordle` (`open`, `refresh`, `close`, `confirm_reset`,
  `confirm_guess`); the payload never carries game state, only the action (and a word for
  `confirm_guess`).

## `WordleClientState` and client controls

`WordleClientState` is the per-call flag holder shared with the web client. The client tells the worker
whether the popup is open and whether it is waiting for a spoken yes/no; the worker uses that to
classify Wordle commands and to decide whether an exact command is suppressed.

| Member | Behaviour | Why it matters |
|---|---|---|
| `WordleClientState` | Holds `_pending`, `_kind`, `_active`, `_cleared_at`, `_finished`. | One instance is created in `entrypoint` and closed over by `wordle_active`, `wordle_finished` and `is_command`. |
| `finished` (getter/setter) | True only while the popup is open and the client reported today's game won or lost. | The worker then offers to close instead of asking for a guess. |
| `active` (getter/setter) | Reads or writes the popup flag. Setting false clears `_pending`, `_kind` and `_cleared_at`. | "A closed popup ends every Wordle yes/no at once, grace included." |
| `pending` (getter) | With `_pending` true, returns `_active or _kind != "guess"`. With `_pending` false, returns true only while the popup is open and `monotonic() - _cleared_at < 1.5`. | A spoken-guess confirmation only exists inside the open game; a reset may be asked without it. |
| `pending` (setter) | On true→false records `_cleared_at`; assigns; clears `_kind` when false. | The grace window starts when the client clears its pending flag. |
| `pending_guess` (getter) | True while the popup is open and a spoken guess awaits yes or no. | Shown in the app-state block. |
| `pending_kind` | A `"guess"` while the popup is closed is dropped. Sets `pending = kind is not None`, then stores the kind. | A stale guess flag cannot revive when the popup reopens. |

`PENDING_GRACE_SECONDS` is 1.5. The comment explains the window: the client clears its pending
yes/no the moment it handles the user's "yes", which can land (about 0.1 s in a live call) before
the worker classifies that same turn. For 1.5 s after a clear, and only while the popup is open,
yes/no still belongs to the client; the window is short enough that a second spoken yes/no cannot
fall inside it.

### `apply_control`

Accepts a data packet only when the topic is `sarjy.control`, a participant is attached and the
participant's kind is not `PARTICIPANT_KIND_AGENT`. It parses JSON and requires a dict. Supported
types:

- `wordle.pending`: the value when it is `reset` or `guess`, otherwise `None` (giving up is answered with a
  hint since 3 Dec, so `reveal` is no longer a yes/no the client waits on; the old `wordle.answer_pending`
  message is ignored).
- `wordle.active`: `active = value is True`.
- `wordle.finished`: `finished = value is True`.
- `wordle.guessed`: when an `on_guessed` callback was passed (the entrypoint passes
  `SarjyAgent.wordle_guessed`), calls it with the packet's `via`. The notice carries no game state:
  a guess was recorded on the board, and the worker reads the stored game itself (see
  [`../modules/wordle.md`](../modules/wordle.md)).
- `ui.state`: the browser's theme, microphone and open panel for the app-state block, kept in
  `ClientUi` (validated; see [`../../api/context/app-state.md`](../../api/context/app-state.md)).

Anything else, including malformed JSON or an unknown type, is ignored. Agent participants cannot
set flags or send the notice. The parsing lives in `_apply_control`; `apply_control(packet, reveal, ui,
on_change, on_guessed)` calls `on_change` (the agent's `note_context_changed`) when a `ui.state` report or
the popup or pending-guess flag changed what the app-state block shows.

### `register_voice_controls`

Registers two things on the room:

- RPC `sarjy.say`, whose nested closure `say` calls `perform_say(session, data,
  ctx.room.remote_participants)`.
- The room's `data_received` event, whose nested callback `on_data` calls `apply_control(packet,
  reveal, ui, on_change, on_guessed)`.

### `resolve_say_request` and `perform_say`

`resolve_say_request(data, participants)` authenticates by identity, not by payload: it looks up
`data.caller_identity` in the room's remote participants and rejects a missing caller or one whose
kind is `PARTICIPANT_KIND_AGENT` with `SARJY_SAY_FORBIDDEN`. It then calls
`parse_say_payload(data.payload)`; a `ValueError` becomes `SARJY_SAY_PAYLOAD_INVALID`.

`perform_say(session, data, participants)` returns a JSON string:

- invalid caller or payload → `{"ok": false, "code": <error>}`;
- `session.say(text, allow_interruptions=True, add_to_chat_ctx=False)` failure with `RuntimeError`
  → `{"ok": false, "code": "SARJY_SAY_UNAVAILABLE"}`;
- otherwise `{"ok": true}`.

`add_to_chat_ctx=False` is the game-reply rule: client-owned speech never becomes conversation
history or a model input.

## Invariants and gotchas

- **The worker never decides a save.** `propose_memory` and `propose_forget` only prepare a
  proposal or a question; the server's `auto` policy may save a proposed fact at once, and the
  worker then only publishes the returned change. The worker itself changes memory only through
  `/memory/confirm`.
- **A tool failure is spoken as a failure.** `_memory_tool` returns `FAILED_NOTE` rather than
  raising, so the model cannot mistake a failed call for a success.
- **Only one memory flow is armed.** `propose_memory` and `propose_forget` both disarm any previous
  proposal before arming; a forget retires a pending remember.
- **A tool-armed turn owns consent.** `tool_armed_turn` stops `compile` from re-arming a
  `/turn/start` proposal over a typed tool's proposal for the same turn.
- **A decision turn cannot start a new proposal.** Both memory tools return `DECISION_TURN_NOTE`,
  and `_forced_memory_choice` refuses on it.
- **Consent is exact-match and revision-bound.** A paraphrase is not consent; a different proposal
  revision cannot reuse the previous question's delivery.
- **A proposal is a one-shot.** An unrelated next utterance disarms it with `not_saved`.
- **The question is delivered once and must be heard.** Yielding sets `memory_question_key`; only
  clean playout sets `memory_prompted_key`.
- **Forced tools cannot loop.** Only the first inference of a message is forced.
- **Commands are looked up once and retried only for transient failures.** A permanent failure
  falls through to conversation without claiming success.
- **The command effect is never replayed.** Publication failure sets a resync flag instead.
- **Wordle tool availability follows the popup, not the utterance.** This preserves the cached
  provider prefix; the shared tool guard still refuses guesses the user did not say.
- **Wordle prose cannot invent game state.** The guard replaces a claim that made no tool call,
  and falls back to the original prose only when the status line cannot be read.
- **`sarjy.say` cannot be called by an agent.** `resolve_say_request` checks the caller's kind.
- **Control messages are non-agent only.** `apply_control` ignores agent participants, unknown topics
  and unknown types.

## Tests

- `tests/test_worker_memory_tools.py`: remember/forget/recall tools, consent after playout,
  thresholds, no save before confirmation, one-shot behaviour, failure honesty, tool-armed turn,
  decision turn.
- `tests/test_memory_capture.py`: affirmative-only confirmation, double compile decides once,
  clarification adoption, replacement question, trailing note.
- `tests/test_memory_forced_tool.py`: one forced tool on the first inference, thresholds,
  unavailable tool, decision turn, no prose before a forced call.
- `tests/test_memory_visibility.py`: no model tool can delete or hide a memory.
- `tests/test_worker_commands.py`, `tests/test_worker_command_followups.py`: command line and
  publication, transient retry, persistent failure fall-through, resync once, consent blocks the
  command endpoint.
- `tests/test_wordle_worker_tools.py`: tool registration and routes, popup actions, failure
  honesty, guess extraction and confirmation, prose guard, reset confirmation, popup state in
  `/turn/start`, `WORDLE_OPEN`.
- `tests/test_wordle_voice_worker.py`: shared classifier fixtures, suppression, reveal/pending
  flags, grace, RPC `say`, control messages, command endpoint while Wordle is open.
- `tests/test_worker_budget.py`: speech reserve before TTS, exhausted budget reporting, tier caps
  and the DeepSeek bound.
