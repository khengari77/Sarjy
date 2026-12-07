# Wordle

This area covers the three Wordle modules:
[`wordle_tools.py`](../../../../services/voice-agent/wordle_tools.py) supplies the model-facing
function tools and the pure text helpers that decide whether speech contains a guess, a close
request, spelled letters or an illegal game-state claim;
[`wordle_reply.py`](../../../../services/voice-agent/wordle_reply.py) holds the facts and checks
for the model-worded reply to a recorded guess; and
[`wordle_commands.py`](../../../../services/voice-agent/wordle_commands.py) classifies a finalized
transcript as a Wordle voice command so the worker can suppress the conversational reply. The API
owns the game and the answer, the web client owns argument parsing and spoken results, and the
worker only decides what to call and whether to stay silent. Neither module opens a database
connection.

## `wordle_tools.py`

### Purpose

`wordle_tools.py` mixes five `@function_tool` methods into `SarjyAgent` and adds pure helpers for
recognizing guesses and close requests. Every tool call goes to `/internal/agent/tool/wordle-*`,
which owns the game, and then tells the web client to open or refresh the popup over the
`sarjy.wordle` data topic.

The module docstring records the privacy rule: "The data message carries no game state: the client
refetches the authoritative board, so the answer can never leak through it."

### Where it sits

`SarjyAgent` inherits `WordleTools` and offers the model four of the five tools while the popup is
open — `WORDLE_GAME_TOOLS - {"play_wordle"}` — and none at all while it is closed
(`SarjyAgent._wordle_tools`). `play_wordle` is therefore never offered to the model in normal
operation; opening the game belongs to the exact "play Wordle" grammar and the Jev UI classifier.
Each tool posts through the agent's `backend` client and publishes through the `publish_wordle`
callback injected by `entrypoint`. The pure helpers run per turn in
`SarjyAgent._fixed_reply`, `SarjyAgent._wordle_turn_speech` and `SarjyAgent._guard_wordle_prose`. The module has no
database access; the API route applies the game state transactionally.

### Walkthrough

`_wordle_tool` is the single core. It resolves the turn from the explicit argument or
`current_turn`, raises `ValueError("TOOL_TURN_REQUIRED")` when neither exists, and applies the
guess guard: a `wordle-guess` call that carries a word is refused with `NOT_SAID` when the latest
utterance has no guess candidate or does not literally contain the word. There is no list of everyday
words that are never guesses (owner, 3 Dec): a spoken word is always read back for a yes, so "Great."
that was not a guess is simply answered "no". It adds the turn to `wordle_calls` before posting, so a tool already called
this turn stays offered for a continuation. It then posts `/internal/agent/tool/{path}` with the arguments plus
`turn_id` and `request_id=operation_key(turn, call_id)`, calls `raise_for_status`, and parses the
JSON body. Any `httpx.HTTPError` or `ValueError`, or a non-dict body, returns `WORDLE_FAILED`.

When the call was `wordle-guess` and the body is a recorded guess with every fact
(`wordle_reply.guess_result`), the result is stored in `wordle_recorded[turn]` for the worded
reply and its `key` becomes `wordle_reacted`, so a later board notice for the same guess is not
answered twice. When the body has a non-empty string `spoken`, the line is appended to `wordle_spoken[turn]` so the
worker can speak the server's exact words instead of model prose. When `ui` is one of
`WORDLE_UI_ACTIONS` and a publisher exists, it publishes the action; `confirm_guess` also passes
the word. A publish exception appends `POPUP_FAILED` to the spoken lines when the server supplied
one, and returns `f"{message} ({POPUP_FAILED})"`, because "The spoken line must not claim a popup
the user cannot see." The method returns `body["message"]` or `WORDLE_FAILED`.

`_wordle_direct` runs the same core without the model. It builds a stub run context whose
`call_id` is `direct-<path>`, passes the turn explicitly when the caller knows it, then pops and
joins `wordle_spoken[turn]`. It returns that line, or `None` when the tool produced no spoken line
(for example after a failed POST). Callers that know their turn pass it because a later utterance
may already have moved `current_turn`.

The five tool methods are thin wrappers: `play_wordle` refuses when a game is already active;
`submit_wordle_guess` passes `confirm = not counts_at_once(current_text)` so a spoken word, or letters
that came with a negation, a question or other words, is read back for a yes while a clean spelling
counts immediately; `wordle_status` reads the board;
`reset_wordle` only asks the API to arm a confirmation; `close_wordle` closes the popup and leaves
the game saved.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `NOT_SAID` | string | Instruction returned when the model guessed a word the user did not say: ignore the tool, answer normally, and do not mention guesses, marks or counts. |
| `WORDLE_FAILED` | string | Spoken line on tool failure: tell the user the action could not be done and do not guess the outcome. |
| `WORDLE_GAME_TOOLS` | frozenset | `play_wordle`, `submit_wordle_guess`, `wordle_status`, `reset_wordle`, `close_wordle`. |
| `WORDLE_OPEN_DETAIL` | `"WORDLE_OPEN"` | Command detail that `SarjyAgent._command_speech` treats as a loose "play Wordle". |
| `POPUP_FAILED` | `"The popup could not be updated; the game state is saved."` | Appended to the spoken line when publishing fails after a committed tool call. |
| `WORDLE_ALREADY_OPEN` | string | Spoken when the popup is open and the board cannot be read. |
| `WORDLE_MODE_NUDGE` | string | The game prompt's reply for unrelated speech; the worker speaks it when it replaces tool-less prose that read a guess back and no guess can be submitted. |
| `NO_GUESS_WAITING` | string | Spoken without a model call for a bare yes/no while nothing is waiting for one. |
| `WORDLE_FINISHED_NUDGE` | string | Replaces any line asking for a guess once today's game is won or lost: offers to close. |
| `WORDLE_FINISHED_ROUNDS_NUDGE` | string | The same with random rounds on (`wordle_rounds` in the bootstrap): "Say another one for a new word, or close Wordle to chat." (`SarjyAgent._finished_nudge` picks it). |
| `WORDLE_OPEN_DAILY_DETAIL` | `"WORDLE_OPEN_DAILY"` | Jev heard a request for today's daily (rounds on): `_command_speech` runs `wordle-play` with `mode="daily"`, even with a game open. |
| `WORDLE_UI_ACTIONS` | frozenset | `open`, `refresh`, `close`, `confirm_reset`, `confirm_guess`. |
| `publish_wordle` | `async (room, action: str, word: str \| None = None) -> None` | Publishes `{"action": action}`, or `{"action", "word"}`, as reliable data on topic `sarjy.wordle`. |
| `WordleTools` | mixin class | Declares the host attributes it expects: `backend`, `current_turn`, `publish_wordle`, `wordle_spoken`, `wordle_calls`, `current_text`, `wordle_active`, `wordle_finished`, `wordle_recorded`, `wordle_reacted`. |
| `WordleTools._wordle_direct` | `async (path: str, *, turn: str \| None = None, **arguments) -> str \| None` | Runs a tool without the model using a stub `RunContext` whose `call_id` is `direct-<path>`; pops and joins `wordle_spoken[turn]`; returns `None` when there is no spoken line. |
| `WordleTools._wordle_tool` | `async (path: str, ctx: RunContext, *, turn: str \| None = None, **arguments) -> str` | Core implementation: turn resolution, guess guard, `wordle_calls` bookkeeping, idempotent POST, spoken-line capture, UI publish and failure honesty. |
| `WordleTools.play_wordle` | `async (ctx: RunContext)` | Refuses when `wordle_active()`; otherwise posts `wordle-play`. |
| `WordleTools.submit_wordle_guess` | `async (ctx: RunContext, word: str)` | Posts `wordle-guess` with `confirm = not counts_at_once(current_text)`. |
| `WordleTools.wordle_status` | `async (ctx: RunContext)` | Posts `wordle-status` and returns the server's line. |
| `WordleTools.reset_wordle` | `async (ctx: RunContext)` | Posts `wordle-reset`; it only asks the user to confirm by voice. |
| `WordleTools.close_wordle` | `async (ctx: RunContext)` | Posts `wordle-close`. |
| `FILLER` | frozenset | Tokens ignored when deciding whether the whole utterance is a guess (`uh`, `um`, `my`, `word`, `is`, `i`, `think`, `guess`, `the`, `a`, and others). |
| `STATE_CLAIM` | compiled regex | Prose claims about marks (`green`, `yellow`, `gray`, `correct position`, `wrong position`, `not in the word`), outcomes (`you won`, `you lost`, `out of guesses`) or counts (`N guesses`, `zero … five/six attempts`). |
| `LETTER_RUN` | compiled regex | Five single letters in a row in model prose ("S, A, U, C, E"). |
| `CONFIRM_QUESTION` | compiled regex | "is that/this/it/<word> your guess", "say yes" in model prose. |
| `ASKS_FOR_GUESS` | compiled regex | Prose asking for a guess ("five-letter", "say ... guess"). |
| `NEGATIONS` | frozenset | `no`, `not`, `wrong`, `don't`, `isn't` and similar: around spelled letters they make a rejection or a doubt. |
| `QUESTION_STARTS` | frozenset | First words (`is`, `can`, `what`, ...) that make an utterance a question when speech-to-text drops the `?`. |
| `SPOKEN_LETTERS` / `SPOKEN_PAIRS` | lookup tables | How speech-to-text writes a letter said alone (smart_format off): "see" C, "are" R, "why" Y, "you" U, "eye" I, "oh" O, "tea" T, "queue" Q, "ex" X, "zed"/"zee" Z, "double you" W, … A lookup, not a pattern. |
| `spoken_tokens` | `(text: str) -> list[str]` | Lower-case word tokens with a two-word spoken letter ("double you") joined into one letter. |
| `_letter` | `(token: str) -> str \| None` | The letter a token stands for: itself when one character, else its `SPOKEN_LETTERS` entry. |
| `_without_stutter` | `(letters: str) -> str \| None` | Six spelled letters with one doubled letter ("G G R E A T", the first letter heard twice) as the five, only when exactly one five-letter result exists ("s s p e e d" stays ambiguous). |
| `_spelled_run` | `(raw: list[str]) -> tuple[str, int, int, bool] \| None` | The one run of exactly five letter tokens (single letters or spoken letters) as (letters, start, end, repaired); a run of six with one doubled letter is accepted as the five with `repaired` true, which makes `_spelled_guess` read it back for a yes. A longer run drops a leading pronoun `i`, then spoken-letter words at its edges ("oh c r a n e"), which are judged as ordinary words. A spoken-letter word outside a run is just a word ("are you there"). `None` for no run, two runs, or a non-filler stray letter. |
| `_could_be_spoken_as` | `(word: str, letters: str) -> bool` | A possible spoken form of the spelled guess: same first letter, 3-8 letters ("source" for SAUCE). |
| `_spelled_guess` | `(text: str) -> tuple[str, bool] \| None` | Spelled letters plainly offered as a guess, with whether they need a read-back. Besides fillers, at most two other words, each a possible spoken form of the letters or a negation of an earlier different word ("No, not crane, c r a n e"). A `?`, a negation right before or anywhere after the letters ("not s a u c e", "s a u c e is wrong") or any other word ("my initials are j r r t k") gives `None`. A negation or a question opening ("is it s a u c e") needs a read-back. |
| `extract_guess` | `(text: str) -> str \| None` | A plain guess: the letters of `_spelled_guess`, or one five-letter word (possibly repeated) after removing fillers; returns uppercase. |
| `counts_at_once` | `(text: str) -> bool` | True only for a clean spelling (`_spelled_guess` without a read-back); every other guess is submitted with `confirm=True`. |
| `has_guess_candidate` | `(text: str) -> bool` | True when the utterance holds five single-letter tokens or any five-letter word. |
| `spelling_miscount` | `(text: str) -> list[str] \| None` | The spelled letters when the utterance spells a run of four or more single letters that is not five and no guess was found; `_wordle_turn_speech` then says "I heard N letters: …. Please spell five letters." instead of nothing (owner, 3 Dec: "G g r e a t." got no answer). Words that sound like letters never count here. |
| `said_word` | `(utterance: str, word: str) -> bool` | True when the word's letters occur literally in the utterance after removing non-letters, or the utterance spells exactly that word (spoken letters included). |
| `WORDLE_GAME_ACTIONS` | `dict[str, str]` | Jev's in-game command details mapped to the direct action that does them (`"reveal"` runs `wordle-hint`: a hint mid-game, the answer once over; `WORDLE_ANOTHER` → `"another"`, which `_wordle_game_speech` turns into `wordle-play` with `mode="new"`). |
| `claims_game_state` | `(text: str) -> bool` | `bool(STATE_CLAIM.search(text))`. |
| `read_back_letters` | `(text: str) -> str \| None` | The five letters of a `LETTER_RUN` in model prose, uppercase. |
| `reads_back_guess` | `(text: str) -> bool` | True when prose reads a guess back or asks to confirm one (`LETTER_RUN` or `CONFIRM_QUESTION`); only the submit tool may. |

### Callers in `main.py`

- `SarjyAgent(WordleTools, Agent)` mixes the class in.
- `_wordle_tools` filters the offered tool list: while a turn has already called a Wordle tool it
  keeps the whole list; while the popup is open it keeps `WORDLE_GAME_TOOLS - {"play_wordle"}`;
  while the popup is closed it removes every `WORDLE_GAME_TOOLS` entry.
- `_wordle_reply_text` (called by `_serve`) takes the fixed line from `_wordle_turn_speech`, or the
  stored result of a board guess from `wordle_typed`; when the turn recorded a guess and the line is
  exactly its `spoken`, `_worded_guess_reply` has the model word it (see `wordle_reply.py` below).
- `_wordle_turn_speech` pops `wordle_spoken`, calls `_wordle_direct("wordle-close")` for a close
  request (`wordle_commands.is_close_request`), and calls `_wordle_direct("wordle-guess", word=..., confirm=not counts_at_once(text))` for
  an extracted guess.
- `_guard_wordle_prose` buffers prose and, when no tool ran, `_wordle_prose_replacement` turns a
  read-back (`reads_back_guess`) into the real submit (`extract_guess` or `read_back_letters`) or the
  nudge, a state claim (`claims_game_state`) into `_wordle_direct("wordle-status")`, and, once the game
  is finished, a line matching `ASKS_FOR_GUESS` into `WORDLE_FINISHED_NUDGE`.
- `_command_speech` compares `command["detail"]` with `WORDLE_OPEN_DETAIL`, then calls
  `_wordle_direct("wordle-status", turn=turn_id)` or `_wordle_direct("wordle-play", turn=turn_id)`
  and falls back to `WORDLE_ALREADY_OPEN` or the command's spoken hint.
- `_fixed_reply` returns `NO_GUESS_WAITING` (or `WORDLE_FINISHED_NUDGE` after a win or loss) for a
  bare yes/no while the popup is open, no consent question is due and no memory outcome is pending.
  Anything else reaches the model under the Wordle prompt.
- `entrypoint` passes `publish_wordle=partial(publish_wordle, ctx.room)`,
  `wordle_active=lambda: reveal.active` and `wordle_finished=lambda: reveal.finished` into the agent.
- LiveKit invokes the tool methods through the decorators; tests call the underlying functions
  directly.

### Invariants and failure handling

- The client data message never carries the board or the answer; it carries an action, plus the
  guessed word only for `confirm_guess`.
- A spoken guess is read back for a yes before it is recorded; spelled letters count at once,
  because there is nothing for speech-to-text to mishear.
- `play_wordle` is never offered to the model in normal operation, and it refuses if called anyway
  while a game is already active.
- A failed POST returns `WORDLE_FAILED` and never updates the popup; a failed publish after a
  successful POST returns a message carrying `POPUP_FAILED` and, when the server supplied a spoken
  line, also queues `POPUP_FAILED` for speech, so the model's line and the persisted turn agree with
  what the user can see.
- Every tool call is idempotent through `request_id = operation_key(turn, call_id)`; a direct call
  uses `direct-<path>` as the call id.
- The turn is added to `wordle_calls` before the POST, so a continuation keeps the tools offered
  even when the call fails.
- The prose guard buffers only while the popup is open, and replaces prose only when no tool ran in
  that reply: the model never reads a guess back, asks for a yes, or states marks or outcomes itself.
- Read-backs, the yes/no answers, closes and the nudges stay fixed lines; only the line after a
  recorded guess is worded by the model, from the stored result and with the stored line as the
  fallback.

### Tests

`tests/test_wordle_worker_tools.py` pins tool registration, routes, request ids, popup
synchronization, failure honesty, extraction/spelling/state-claim helpers, tool filtering, the
fixed lines, the owner's 1 December call utterances and the prose guard (read-back, state claim,
finished game). `tests/test_worker_early_reply.py` covers the fixed-line interaction, and
`tests/test_wordle_voice_worker.py` covers the command side.

## `wordle_reply.py`

### Purpose

Every recorded guess, spoken or typed on the board, gets a spoken reply worded by the model
(DeepSeek, the call's one LLM) and becomes part of the conversation. `wordle_reply.py` is the pure
core of that: it parses the server's facts, writes the trusted note the model words the reply
from, writes the user-side application note for a board guess, and checks the worded reply before
it is spoken. The module docstring states the rule: every fact "comes from the server's stored
game", and a reply that contradicts it is replaced by the server's own line.

### Where it sits

`WordleTools._wordle_tool` calls `guess_result` on a `wordle-guess` body. `SarjyAgent` in `main.py`
uses the rest:

- `_wordle_reply_text` decides, in `_serve`, between a fixed line and a worded one;
- `_worded_guess_reply` builds the request with `_reply_request`, appends `reply_note(result)` as
  a trailing system message (`_with_memory_note`, so the cached start of the prompt is unchanged),
  streams one reply through `_stream_reply` with `tool_choice="none"` and the turn's usage
  recording, collects it whole (Wordle mode already buffers every reply), and speaks it only when
  `reply_contradicts` is false and no tool call came back; any `GenerationFailure` or `ValueError`
  (timeout, provider failure, size bound) speaks `result.spoken`;
- `wordle_guessed` is the `wordle.guessed` notice handler (`apply_control`): ignored while the
  popup is closed; otherwise one reaction task at a time (`wordle_reaction`), and a notice arriving
  meanwhile only sets `wordle_notice_again`, so `_react_to_guesses` checks once more after the
  reply is spoken;
- `_react_once` returns when no call is live (`self.session` raises `RuntimeError`), reads
  `/internal/agent/wordle/latest`, skips a result whose `key` equals `wordle_reacted` (a duplicate
  notice, or a guess already answered by voice) or a popup closed meanwhile, waits through
  `_user_quiet` (at most `WORDLE_QUIET_SECONDS`, 8 s, while `session.user_state` is `speaking`;
  after that the reply is dropped), and then calls `session.generate_reply(user_input=...)` with a
  `ChatMessage` whose text is `application_note(result, via)`. The message id maps to the result in
  `wordle_typed`, and the reaction waits for the playout. The SDK queues the reply behind any
  current speech and runs `llm_node` with that message, so the turn goes through `turn/start`
  (usage limit, budget, `wordle_open`), `_serve`, persistence and metrics like any turn.

The web client sends the notice (`sendGuessed` in `wordleActive.ts`) after a recorded guess:
`via: "typed"` from `submitDraft`, `via: "voice"` from `guessWord` (a spoken guess the client
recorded after a yes, or spelled letters). In a call the client then only shows that guess's line
(`showOnly` in `wordleVoice.ts`) and the worker speaks.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `MARKS`, `STATUSES` | frozensets | `green`/`yellow`/`gray`; `in_progress`/`won`/`lost`. |
| `SOURCES` | dict | `via` → the note's wording: `typed` → "typed on the Wordle board", `voice` → "spoken Wordle guess". Anything else reads as `typed`. |
| `NUMBERS` | dict | Number words (`no`, `zero` … `six`) the count checks read. |
| `WIN_CLAIM`, `OUT_CLAIM` | compiled regexes | A claimed win ("you got it", "well done", "congrat…", "solved", "that's the word"); a claimed loss ("out of guesses", "no guesses left", "you lost"). |
| `LEFT_CLAIM`, `USED_CLAIM`, `WON_IN_CLAIM` | compiled regexes | "N guesses left/remaining/to go"; "in N guesses/tries"; after a win also a bare "in four". |
| `MARK_WORDS` | tuple | Mark phrases and the marks each may describe: colours, `correct`/`present`/`absent`, "(in the) correct/right/wrong spot(s)/place(s)/position(s)", "not in the word", and "in the word" (green or yellow). |
| `LETTER_CLAIM` | compiled regex | Capital letters, optionally quoted, named with a mark: "S green", "S's green", "S and E are in the right spots", "the 'A' is in the wrong spot". A capital inside a word never counts. |
| `COUNT_CLAIM` | compiled regex | Counted marks: "two greens", "one letter is yellow". |
| `GuessResult` | frozen dataclass | `game_id`, `word`, `marks`, `status`, `guesses`, `attempts_remaining`, `spoken`, `answer`; `key` is `(game_id, guesses, word)`, one reply per key. |
| `_word`, `_count` | `(value) -> str \| None`, `(value) -> int \| None` | Five capital letters; an int from 0 to 6 (not a bool). |
| `guess_result` | `(body: object) -> GuessResult \| None` | Only a body with every fact: a recorded status, a five-letter word, five known marks, at least one guess, a count left, a spoken line, a game id, and an answer for a loss. A read-back, repeat, error or partial body gives `None`, so the fixed line stays. |
| `marks_text` | `(result) -> str` | "S green, A yellow, …". |
| `outcome_text` | `(result) -> str` | "N guesses left; the game goes on", "the user won … in N guesses", or "… lost; the answer was X". |
| `application_note` | `(result, via) -> str` | The user side of a board-guess turn: "(typed on the Wordle board) SAUCE. Result: S green, …; 3 guesses left; the game goes on." Built by the worker from the stored game, never from the client, and persisted by `turn/start`, so later turns know the guess and its result. |
| `reply_note` | `(result) -> str` | The trusted system note for the worded reply: the stored marks with their meaning, the outcome, "one or two short spoken sentences: a brief natural reaction, then the result", "Say the word", "Use only these facts", and per status: never mention the answer or hint (in progress), congratulate (won), say the answer (lost). |
| `_number`, `_marks_for` | helpers | A number word or digit as an int; the marks a phrase may describe. |
| `_wrong_letter_mark` | `(text, result) -> bool` | A letter claim no position of the guess supports (letters may repeat). |
| `_wrong_mark_count` | `(text, result) -> bool` | A counted mark that differs from the stored marks. |
| `_wrong_count` | `(text, result) -> bool` | A guesses-left or guesses-used count that differs from the stored game (for a win, a bare "in N" too). |
| `_wrong_outcome` | `(text, result) -> bool` | A win claim unless won, no win claim when won, a loss claim before the end, a loss reply without the answer, or any mention of "answer" mid-game. |
| `names_word` | `(text, word) -> bool` | The guess appears as the word or spelled letter by letter. |
| `reply_contradicts` | `(text, result) -> bool` | True for an empty reply, a reply without the guess, or any of the wrong outcome, count, letter or counted-mark checks. |

### Invariants and failure handling

- Marks, counts, the outcome and the answer reach the model only from the stored game: the tool
  result for a spoken guess, `/internal/agent/wordle/latest` for a board guess. The client notice
  carries no game state and cannot choose the note's content beyond the `SOURCES` wording.
- Mid-game the model is never given the answer, and a reply that talks about it is not spoken.
- A board guess is recorded once, by the client; the worker only reads and replies. One reply per
  guess key, whichever of voice or the board recorded it.
- The check is a floor, not proof: lowercase letter claims or loosely worded marks pass it. The
  model is told to use only the given facts, and the fallback is always the server's line.

### Tests

`tests/test_wordle_guess_reply.py`: the check (faithful replies pass, each kind of contradiction
is caught, a Hypothesis property that the server's own in-progress line never counts as a
contradiction), `guess_result` rejecting read-backs, repeats, errors and partial bodies, the
model-worded reply to a recorded spoken guess (and the fallback on a win claim, a dropped word or a
failed call), the read-back staying fixed without a model call, a `wordle.guessed` notice giving
one status read and one worded reply with duplicates ignored, no reply while the popup is closed or
for a guess already answered by voice, the reply waiting while the user speaks (and dropped for
good past `WORDLE_QUIET_SECONDS`), a notice during a reply read again and answered once per guess,
and the next turn's compiled context holding the board guess, its result and the reply.

## `wordle_commands.py`

### Purpose

`wordle_commands.py` classifies a finalized transcript as a Wordle voice command and validates the
authenticated `sarjy.say` payload. The worker only needs to know whether a transcript is a command
so it can suppress the conversational reply; argument parsing and spoken results stay in the web
client.

The module docstring explains the shared source: "The allowlist is not duplicated here: it is
loaded from `packages/contracts/wordle_commands.json`, the same file the web client parses, and
both sides execute `wordle_command_fixtures.json` in their test suites."

### Where it sits

`main.entrypoint` builds the `is_command` lambda from `is_wordle_command` with the live
`WordleClientState` (`wordle_state.pending`, `wordle_state.active`) and passes it into `SarjyAgent`.
`main.resolve_say_request` calls `parse_say_payload` for the authenticated `sarjy.say` RPC. The
classifier therefore runs on the turn path and on the RPC surface. The spec is read at import time;
there is no API or database access.

### Walkthrough

At import, `SPEC_PATH` is read into `_SPEC`, and the module compiles the shared patterns:
`_CONVERSATIONAL`, `_GUESS_PATTERNS`, `_SPELLED`, `_EXACT` (eight kinds), `_RESET_ACTIVE`, `_QUIT_ACTIVE`,
`_AMBIGUOUS_PLAY` and `_AMBIGUOUS_ACTION`. A missing or invalid spec file fails the import rather
than silently degrading the grammar.

`normalize_utterance` lowercases, replaces curly single and double quotes with straight ones,
replaces commas and semicolons with spaces, strips a trailing `.!?:`, collapses whitespace and
strips. Its docstring says it must "Match the web client's normalization exactly."

`command_kind` applies the rules in order:

1. Normalize; an empty string is `None`.
2. When `answer_pending` is true, an exact `confirm` or `cancel` wins.
3. When `wordle_active` is true, `_open_game_kind` may return `guess`, `ambiguous`, `reset` or `quit`.
4. The exact patterns are tested in the order `play`, `remaining`, `guesses`, `quit`, `reveal`,
   `reset`.
5. `_AMBIGUOUS_ACTION` returns `"ambiguous"`.
6. `_AMBIGUOUS_PLAY` returns `"ambiguous"` only while a game is active or the whole utterance is
   exactly `"wordle"`.
7. Otherwise `None` for ordinary speech.

`_open_game_kind` is the gate for intents that match everyday speech. It returns a guess intent
when `_guess_intent` recognizes one (including the malformed `"ambiguous"` case), a guess when
`_SPELLED` matches after an optional `please`/`for me`, `reset` when `_RESET_ACTIVE` matches, and
`quit` when `_QUIT_ACTIVE` matches (the looser closes: "close word", "close word on", "close world",
polite lead-ins, "stop playing", "I'm done", "end the game", a bare "quit").
`_guess_intent` drops trailing `please`, `for me` or `now`, drops a leading `the`, `a` or `word`,
returns `"ambiguous"` for an empty tail, returns `None` when the first word is one of
`_CONVERSATIONAL`, and otherwise returns `"guess"`. The code comment explains why a malformed
guess is still a command: "the client speaks the re-prompt and nothing must reach the
conversational LLM."

`is_wordle_command` is `command_kind(...) is not None`. `parse_say_payload` parses JSON into a
dict with a string `text`, strips it, and rejects an empty value, more than `MAX_SAY_CHARS`
characters, or any control character (`ord < 32`) with
`ValueError("SARJY_SAY_PAYLOAD_INVALID")`.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `SPEC_PATH` | `Path` | `<repo>/packages/contracts/wordle_commands.json`; read with `json.loads` at import, so a missing or invalid file fails the import. |
| `MAX_SAY_CHARS` | `300` | Largest accepted `sarjy.say` text. |
| `_CONVERSATIONAL` | frozenset | The spec's conversational first words; a guess phrase starting with one is not a command. |
| `_GUESS_PATTERNS` | tuple of compiled regexes | The spec's `guess_intent_patterns`. |
| `_SPELLED` | compiled regex | The spec's `spelled_pattern`. |
| `_EXACT` | dict of compiled regexes | Eight kinds: `confirm`, `cancel`, `play`, `remaining`, `guesses`, `quit`, `reveal`, `reset`. |
| `_RESET_ACTIVE` | compiled regex | Reset wording that counts only while a game is active. |
| `_QUIT_ACTIVE` | compiled regex | The spec's `quit_active`: close wording that counts only while a game is active. |
| `_AMBIGUOUS_PLAY` | compiled regex | Bare play/open/start/game wording. |
| `_AMBIGUOUS_ACTION` | compiled regex | Action verb followed by `wordle`, reported as ambiguous. |
| `normalize_utterance` | `(text: str) -> str` | Lowercase; curly quotes to straight; commas/semicolons to spaces; strip trailing `.!?:`; collapse whitespace; strip. |
| `_guess_tail` | `(normalized: str) -> str \| None` | First guess-pattern match; returns the text after it. |
| `_guess_intent` | `(normalized: str) -> str \| None` | Strips trailing `please`/`for me`/`now` and leading `the`/`a`/`word`; empty -> `"ambiguous"`; a conversational first word -> `None`; otherwise `"guess"`. |
| `_open_game_kind` | `(normalized: str) -> str \| None` | Guess intent -> guess; spelled pattern (after optional please/for me) -> guess; `_RESET_ACTIVE` -> reset; `_QUIT_ACTIVE` -> quit. |
| `command_kind` | `(text: str, *, answer_pending: bool = False, wordle_active: bool = False) -> str \| None` | Returns the command kind or `None` for ordinary speech, using the order above. |
| `is_wordle_command` | `(text: str, *, answer_pending: bool = False, wordle_active: bool = False) -> bool` | `command_kind(...) is not None`. |
| `is_close_request` | `(text: str) -> bool` | The exact `quit` or `_QUIT_ACTIVE` phrases, after `normalize_utterance`; used by `SarjyAgent._wordle_turn_speech` while the popup is open. |
| `is_yes_or_no` | `(text: str) -> bool` | An exact `confirm` or `cancel` phrase other than a bare "stop" (which may mean stop playing); `SarjyAgent._fixed_reply` answers it when nothing is waiting. |
| `parse_say_payload` | `(payload: str) -> str` | Parses JSON; requires a dict with a string `text`; strips; rejects empty, over 300 characters, or any control character with `SARJY_SAY_PAYLOAD_INVALID`. |

### Callers in `main.py`

- `entrypoint` passes `is_command=lambda text: is_wordle_command(text, answer_pending=wordle_state.pending, wordle_active=wordle_state.active)`
  into `SarjyAgent`, after the agent exposes the command and Wordle hooks.
- `resolve_say_request` calls `parse_say_payload(data.payload)` for the authenticated
  `sarjy.say` RPC and returns the parsed text with the RPC result.

### Invariants and failure handling

- Guess-style intents are commands only while `wordle_active` is true, because they match everyday
  speech. Explicit Wordle phrases work whether or not a game is open.
- A malformed guess intent is still a command, so the client can re-prompt and the conversational
  LLM never sees it.
- An exact `confirm`/`cancel` while a reveal is pending wins over every other rule.
- The shared JSON spec keeps the worker and the web client aligned; the worker does not carry a
  private copy of the allowlist.
- `parse_say_payload` accepts only a dict with a string `text`; control characters are rejected so
  a payload cannot inject terminal or separator characters into speech.
- Import-time spec loading makes a broken contract a start-up failure rather than a partial
  grammar.

### Tests

`tests/test_wordle_voice_worker.py` runs the shared fixture corpus, command kinds, `sarjy.say`
authentication and payload validation, active gating and suppression. It also checks that exactly one
side acts on each fixture: every client `quit` is a worker `is_close_request`, and a `workerGuess` case
is left alone by the client and recorded by the worker's `extract_guess`.
`tests/sim/wordle_sim.py` exercises the flow in simulation.
