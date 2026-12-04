# The daily Wordle module

`apps/web/src/lib/wordle/` is a self-contained client for one server-owned
daily puzzle. The API owns the answer, the letter marks and the attempt count;
the browser never scores a guess locally. One `WordleGame` object holds the
shared state, the stage renders it, and a deterministic voice adapter drives
the same object from finalized transcripts. The game is mounted at stage level
by `WordleLauncher` and portalled into the shell's dialog region, so a closed or
inert rail can never hide it.

## Where it sits

The module is browser-only and not on any voice-turn or call-start path: it
opens from the history rail, from a model tool event, or from a spoken command
during a call. It calls the API through `lib/api.ts` (`/api/v1/wordle/...`),
which means the proxy, the web-service secret and the request gate apply as they
do to every other call. It reads and writes no local storage except the
per-tab voice scope in `sessionStorage`; progress is the server's.

## API client and normalisers — wordleApi.ts

File: [`wordleApi.ts`](../../../../apps/web/src/lib/wordle/wordleApi.ts).

`createWordleClient(send = request)` builds five calls:

| method | request | returns |
| --- | --- | --- |
| `today()` | `GET wordle/today` | `WordleToday` |
| `guess(word, requestId)` | `POST wordle/guesses {guess, request_id}` | `WordleGuessResult` |
| `check(word)` | `POST wordle/guesses/check {word}` | `boolean` from `allowed`; throws `WORDLE_RESPONSE_INVALID` when absent |
| `reset()` | `POST wordle/reset {}` | `WordleToday` with a fresh board |
| `stats()` | `GET wordle/stats` | `WordleStats` |

The normalisers accept several server shapes and reject anything unsafe:

- a mark may be a string (`correct|green`, `present|yellow`, `absent|gray|grey`,
  case-insensitive), a number (`2`/`1`/`0`) or an object with
  `mark|state|result`; exactly five are required;
- a guess is `{word}` or `{guess}`, upper-cased, matching `^[A-Z]{5}$`, with five
  valid marks; a list with any invalid entry is rejected;
- a game defaults `guesses` to `[]`, an unknown status to `in_progress`, and
  requires `attempts_remaining` to be an integer 0–6 (otherwise it derives
  `max(0, 6 - guesses.length)` — "the remainder is derived, never invented");
- today requires a `^\d{4}-\d{2}-\d{2}$` date and `available` exactly `true` or
  `false`; when unavailable there is no game and an optional `code` is kept
  only when it matches `^[A-Z0-9_]+$`, otherwise it is dropped to `undefined`;
  the answer is read only when the game is terminal, from `game.answer` or a
  top-level `answer`;
- a guess result prefers the echoed full game, then the last guess's marks and
  the echoed status; the answer is kept only at terminal;
- stats require four non-negative integers (`played`, `won`,
  `current_streak`, `max_streak`).

Any other shape throws `WORDLE_RESPONSE_INVALID`: no partial board and no
fabricated answer.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `Mark` (type) | Letter mark. | — | `'correct' \| 'present' \| 'absent'`. |
| `GameStatus` (type) | Puzzle status. | — | `'in_progress' \| 'won' \| 'lost'`. |
| `MAX_ATTEMPTS` | Attempt count. | — | `6`. |
| `WordleGuess` (interface) | One submitted guess. | — | `{word, marks}`. |
| `WordleGame` (interface) | Server game snapshot. | — | `{id?, guesses, status, attemptsRemaining}`. |
| `WordleToday` (interface) | The daily payload. | — | `{date, available, game, answer?, code?, timezone?}`. |
| `WordleGuessResult` (interface) | One guess response. | — | `{marks, status, answer?, game?}`. |
| `WordleStats` (interface) | Aggregate stats. | — | `{played, won, current_streak, max_streak}`. |
| `RequestFn` (type) | Transport seam. | `(path, body?)` -> `Promise<unknown>` | Defaults to `api.request`. |
| `normalizeToday` | Validates a today payload. | `unknown` -> `WordleToday` | Hides a non-terminal answer; throws on a bad shape. |
| `normalizeGuessResult` | Validates a guess response. | `unknown` -> `WordleGuessResult` | Echoed game preferred; answer only at terminal. |
| `normalizeStats` | Validates stats. | `unknown` -> `WordleStats` | Four non-negative integers. |
| `createWordleClient` | Binds the five calls. | `RequestFn` -> client | Paths above. |
| `WordleClient` (type) | Client type. | — | `ReturnType<typeof createWordleClient>`. |

Private helpers: `invalid`, `record`, `mark`, `marks`, `status`, `answer`,
`attempts`, `guess`, `guessList`, `game`, `revealedAnswer`; maps
`MARK_ALIASES`, `STATUSES`.

## Board and presentation — wordleState.ts

File: [`wordleState.ts`](../../../../apps/web/src/lib/wordle/wordleState.ts).
Pure.

`WORD_LENGTH` is 5. `WORDLE_TIMEZONE` is `'Africa/Tripoli'`, mirroring the
documented backend default because the contract does not echo its configured
timezone; the countdown is never presented as local time. `KEYBOARD_ROWS` is
the QWERTY layout with `ENTER` and `BACKSPACE`.

`buildBoard(guesses, draft, accepting)` returns six rows: revealed rows from
the server guesses, then the first empty row as `draft` only while accepting,
then empty rows. It never derives a mark. `keyboardMarks` keeps the best mark
per letter (correct over present over absent). `tileLabel` carries the letter,
row and column plus state, so a cell never relies on colour alone.
`describeGuess` produces the spoken description used by the voice adapter.
`statusText` is the win/loss/remaining copy. `friendlyError` maps known
`WORDLE_*` and `HTTP_401/403` codes to user copy and everything else to a
generic retry message. `formatPuzzleDate` renders `Friday 13 November` in UTC.
`nextPuzzleCountdown` returns milliseconds to the next midnight in the puzzle
timezone using an `Intl.DateTimeFormat` wall clock, `formatCountdown` renders
`HH:MM:SS`, and `requestId` is `crypto.randomUUID()` when available with a
timestamp fallback.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `WORD_LENGTH` | Word size. | — | `5`. |
| `MAX_ATTEMPTS` | Re-export of the API constant. | — | `6`. |
| `WORDLE_TIMEZONE` | Puzzle timezone mirror. | — | `'Africa/Tripoli'`. |
| `KEYBOARD_ROWS` | On-screen keyboard rows. | — | `string[][]`. |
| `RowState` (type) | Row kind. | — | `'empty' \| 'draft' \| 'revealed'`. |
| `Tile` (interface) | One cell. | — | `{letter, mark, column}`; `mark` is null while drafting. |
| `BoardRow` (interface) | One row. | — | `{index, state, tiles}`. |
| `buildBoard` | Builds six rows. | `(guesses, draft, accepting)` -> `BoardRow[]` | One draft row at most, only while accepting. |
| `keyboardMarks` | Best mark per letter. | `WordleGuess[]` -> `Record<string, Mark>` | correct > present > absent. |
| `tileLabel` | Accessible cell label. | `(tile, rowIndex)` -> `string` | Position and state, never colour alone. |
| `markSymbol` | Visual mark glyph. | `Mark` -> `string` | ✓ / ≈ / ×. |
| `describeGuess` | Spoken guess description. | `WordleGuess` -> `string` | One clause per letter. |
| `statusText` | Result or remaining copy. | `(status, attempts, answer?, attemptsRemaining?)` -> `string` | Won, lost, or "N guesses left.". |
| `friendlyError` | Code-to-copy map. | `string` -> `string` | Unknown code -> "That didn't go through. Try again.". |
| `formatPuzzleDate` | Human date. | `string` -> `string` | `YYYY-MM-DD` in UTC. |
| `nextPuzzleCountdown` | Time to next midnight. | `(now, timeZone?)` -> `number` | Milliseconds; default timezone is `WORDLE_TIMEZONE`. |
| `formatCountdown` | Clock text. | `number` -> `string` | `HH:MM:SS`. |
| `requestId` | New guess id. | — -> `string` | UUID when available. |

## Spoken commands — wordleCommands.ts

File: [`wordleCommands.ts`](../../../../apps/web/src/lib/wordle/wordleCommands.ts).
Pure, and only for finalized transcript text. Patterns come from
`packages/contracts/wordle_commands.json`, shared with the Python voice worker;
both suites run `wordle_command_fixtures.json` so the two cannot drift.

`normalizeUtterance` lowercases, folds curly apostrophes and quotes, turns
commas and semicolons into spaces, strips trailing `.!?:`, collapses whitespace
and trims. The parser matches confirm/cancel first. Guess parsing happens only
while a game is open: a leading guess phrase is stripped, trailing "please/for
me/now" and a leading "the/a/word" removed, an empty tail asks for a guess, a
first word in the shared conversational set means ordinary conversation, a
non-letter character is `guess_invalid`, and a spelled sequence (`C R A N E`,
`c-r-a-n-e`, `c.r.a.n.e`) collapses to one word. A bare five-letter word without
a guess phrase is not a command; a five-letter tail after a guess phrase is.
`reset` matches the explicit phrase always and the shorter active-only phrasing
while a game is open; `play`, `remaining`, `guesses`, `quit` and `reveal` match
their exact patterns.

`guessRequestId(scope, puzzleDate, word)` is `<scope>-<date>-<WORD>`, stable per
scope/day/word, so a replay is idempotent and a changed word is a new guess.
`alreadyGuessed` compares upper-case.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `WordleCommand` (type) | Command union. | — | `play`, `guess {word, spelled}`, `guess_invalid {spoken}`, `remaining`, `guesses`, `quit`, `reveal`, `reset`, `confirm`, `cancel`, `ambiguous {spoken}`. |
| `normalizeUtterance` | Normalises speech text. | `string` -> `string` | Case, quotes, punctuation, whitespace. |
| `parseWordleCommand` | Parses one utterance. | `(text, {active?})` -> `WordleCommand \| null` | Guess-style intents only while active; confirm/cancel first. |
| `guessRequestId` | Stable idempotency id. | `(scope, puzzleDate, word)` -> `string` | `<scope>-<date>-<WORD>`. |
| `alreadyGuessed` | Duplicate check. | `(guesses, word)` -> `boolean` | Case-insensitive. |

Private helpers: `collapseSpelledLetters`, `guessTail`, `parseGuess`;
constants `INVALID_GUESS_SPOKEN`, `CONVERSATIONAL`, `GUESS_PATTERNS`, `SPELLED`,
`PLAY`, `REMAINING`, `GUESSES`, `QUIT`, `REVEAL`, `RESET`, `RESET_ACTIVE`,
`QUIT_ACTIVE`, `CONFIRM`, `CANCEL`, `AMBIGUOUS_PLAY`, `AMBIGUOUS_ACTION`.
`QUIT_ACTIVE` (contract `quit_active`) adds the looser closes that count only
while the game is open: "close word" / "close word on" / "close world"
(speech-to-text for "close Wordle"), polite lead-ins, "stop playing", "I'm done",
"end the game", a bare "quit" and a bare "close" / "close it". `CONFIRM` and
`CANCEL` accept a yes or no followed by a short acknowledgement ("Yes, great.",
"Yeah, right.", "No, that's wrong."). Spelled letters that come with other words
("Source, s a u c e.") are left to the worker, which records them itself
(fixture field `workerGuess`), so exactly one side acts on each utterance.

## Shared state and the port

Files:
[`wordleGamePort.ts`](../../../../apps/web/src/lib/wordle/wordleGamePort.ts),
[`wordleGameApply.ts`](../../../../apps/web/src/lib/wordle/wordleGameApply.ts),
[`wordleGameReset.ts`](../../../../apps/web/src/lib/wordle/wordleGameReset.ts).

`WordleGameState` is the single shared state: `open`, `view`, `puzzleDate`,
`puzzleTimezone`, terminal-only `answer`, `guesses`, `attemptsRemaining`,
`draft`, `notice`, `announcement`, `stats`, `statsUnavailable`, `busy`,
`revealedRow`, `loaded` and `voiceReply`. `WordleGamePort` is the narrow,
rune-free contract the voice adapter needs; that keeps voice tests usable with a
plain fake.

`remainingFor` returns the server value, or `max(0, 6 - guesses.length)`.
`statusLineFor` turns the view into `statusText` copy. `applyToday` copies the
date, timezone, answer, guesses and attempts, clears the draft and revealed row,
sets `unavailable` (with a friendly notice) or `playing`/`won`/`lost`, marks the
state loaded and announces "Puzzle loaded." plus the status line (the status
line alone at terminal). `applyResult` uses the echoed game when present, else
appends `{word, marks}`; it sets the view, attempts and answer, reveals the last
row, clears the draft and announces the guess description plus the status line.

`resetGame` is a no-op while busy; it POSTs the reset, bumps the load token,
clears any pending confirmation, installs the fresh board, clears stats, the
answer and the voice reply, announces "Game reset. N guesses left." and reloads
stats. It returns true on success and false after a friendly notice; `busy` is
always cleared. `refreshGame` waits for an in-flight load first, loads when
nothing is loaded, returns while busy, keeps the load token to reject a stale
read, applies the result, reveals a row added by the refresh and reloads stats at
terminal. A failed refresh keeps the visible board; the next event retries.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `WordleView` (type) | UI view. | — | `'loading' \| 'playing' \| 'won' \| 'lost' \| 'unavailable' \| 'error'`. |
| `WordleGameState` (interface) | The shared state. | — | Fields listed above. |
| `GuessOutcome` (type) | Result of a guess. | — | `{status:'ok', guess}`, `{status:'busy'}`, `{status:'error', code}`. |
| `WordleGamePort` (interface) | Rune-free game contract. | — | `state`, `open`, `close`, `ensureLoaded`, `load`, `reset`, `refresh`, `guessWord`, `checkWord`. |
| `remainingFor` | Attempts left. | `WordleGameState` -> `number` | Server value first. |
| `statusLineFor` | Status copy. | `WordleGameState` -> `string` | Uses the derived remaining count. |
| `applyToday` | Installs a today payload. | `(state, today)` -> `void` | Clears draft/reveal; announces. |
| `applyResult` | Installs a guess result. | `(state, word, result)` -> `void` | Echoed game preferred; reveals the new row. |
| `resetGame` | Resets the server game. | `(state, client, hooks)` -> `Promise<boolean>` | Busy guard; clears pending; reloads stats. |
| `refreshGame` | Re-reads the board in place. | `(state, client, hooks)` -> `Promise<void>` | Waits for inflight; stale-token guard; keeps the board on failure. |

Private interfaces `ResetHooks` and `RefreshHooks` describe the hooks the game
object supplies (`bump`, `clearPending`, `loadStats`, `inflight`, `load`,
`token`).

## The game object — wordleGame.svelte.ts

File: [`wordleGame.svelte.ts`](../../../../apps/web/src/lib/wordle/wordleGame.svelte.ts).
Runes; the Vitest Svelte plugin compiles it.

`createWordleGame(options?)` starts at `view: 'loading'`, not loaded and not
open. `load()` dedupes concurrent calls through `inflight`; each `performLoad`
bumps `loadToken`, resets the board, fetches today, ignores a stale token,
applies the result and loads stats when the state is loaded without a notice.
Errors map `WORDLE_UNAVAILABLE`, `WORDLE_DISABLED` and
`WORDLE_TIMEZONE_INVALID` to `unavailable` and everything else to `error`.
`ensureLoaded()` shares one request between a stage mount and a voice "play".
`reset()` and `refresh()` delegate to the helpers above.

`submitDraft` requires `playing` and not busy and refuses a draft shorter than
five letters; it reuses the previous request id only when retrying the same
word, and a new word gets a new id. A failure keeps the draft and shows a
friendly notice. `guessWord` (the voice path) returns `busy`, or an error for a
finished game, applies the result and returns the last guess. `checkWord`
returns `null` when the word-list check fails, because the guess itself is still
authoritative. `pressKey` submits on ENTER, deletes on BACKSPACE and appends
A–Z while under five letters, clearing any pending confirmation; it is ignored
unless playing and not busy.

After a guess is recorded, `onGuessed` is called once: `'typed'` from
`submitDraft`, `'voice'` from `guessWord` (a spoken guess the client recorded
after a yes, or spelled letters). A short draft, a refused guess or a failed
request calls nothing. The launcher passes a callback that sends the
`wordle.guessed` notice (`sendGuessed`), so the voice worker reads the stored
game and speaks a reply worded by the model; nothing is spoken by the client.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `GuessSource` (type) | How a recorded guess was made. | — | `'typed' \| 'voice'`. |
| `WordleGameOptions` (interface) | Injection seams. | — | `{client?, newRequestId?, onGuessed?}`; `onGuessed(via)` runs once per recorded guess. |
| `WordleGame` (interface) | Full game object. | — | `WordleGamePort` plus `pressKey`, `submitDraft`, `statusLine`, `remaining`. |
| `createWordleGame` | Builds the one game object. | `WordleGameOptions` -> `WordleGame` | Deduped load, stale-token guards, typed and voice guesses, stats. |

Private helpers: `initialState`, `createGuessActions`, `loadStats`.

## Voice adapter — wordleVoice.ts

File: [`wordleVoice.ts`](../../../../apps/web/src/lib/wordle/wordleVoice.ts).

`createWordleVoice({game, speak, scope, onPending?})` is deterministic and never
touches conversational generation or history. It keeps `pending` (one of
`reset`, `guess`), the `pendingWord` awaiting a yes, and a set of seen
`epoch:segmentId` keys capped at 200.

`handleEvent` accepts only `type === 'transcript'`, `speaker === 'user'` and
`final === true`; anything else is ignored as `unrecognized`, `assistant` or
`partial`. `handleFinalized` dedupes by segment key, then parses. When the text
is not a command, a pending reset is dropped but a spoken guess awaiting
its yes survives noise. A new instruction supersedes a pending confirmation
unless it restates the same kind.

- `play` opens the game, ensures it is loaded, and reports unavailable, finished,
  ready or back-to-game copy.
- A **spoken** guess asks the server word list first; a `false` answer refuses
  without a confirmation turn, otherwise it speaks `C, R, A, N, E. Is that your
  guess?` and arms `pending='guess'` with the word. A **spelled** guess commits
  immediately and replaces any pending guess.
- `confirm` with a pending guess submits it; with reset it resets and re-opens;
  anything else refreshes and reveals only a terminal answer.
- `cancel` speaks the matching decline; a stale guess (game closed or no longer
  playing) is dropped first.
- `reset` only asks a yes/no question. `reveal` (or giving up) refreshes first so
  a terminal result reached elsewhere is honoured, then says the answer once the
  game is over, or otherwise a hint (`game.hint()`) and never the answer; it
  clears any pending yes/no and asks none. `quit` clears pending and closes the
  game; the call stays live.
- A duplicate guess is refused locally, a busy game is reported rather than
  raced, and the reply is `describeGuess` plus the status line. With `showOnly`
  (the launcher always passes it) that line is only shown, not spoken: in a call
  the voice worker speaks the reply to every recorded guess. Read-backs, yes/no
  answers and every other line are still spoken here.
- `releasedAnswer(state)` returns the answer only in `won`/`lost`.
- `speakWordleReply(text, {announce, say?})` always announces, then tries the
  non-LLM `say` RPC; a failure keeps the visible copy.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `WordleVoiceDeps` (interface) | Adapter dependencies. | — | `{game, speak, scope, onPending?, showOnly?}`. |
| `speakWordleReply` | Announces, then speaks. | `(text, {announce, say?})` -> `Promise<void>` | Swallows a `say` failure. |
| `PendingKind` (type) | Confirmation kinds. | — | `'reset' \| 'guess'` (mid-game reveal gets a hint, so nothing to confirm). |
| `VoiceResult` (interface) | Handler result. | — | `{handled, command?, spoken?, ignored?}`. |
| `releasedAnswer` | Terminal-only answer accessor. | `WordleGameState` -> `string \| undefined` | Only `won`/`lost`. |
| `confirmGuessPrompt` | Read-back line. | `string` -> `string` | "C, R, A, N, E. Is that your guess?". |
| `createWordleVoice` | Builds the adapter. | `WordleVoiceDeps` -> adapter | Returns `handleEvent`, `pending`, `pendingWord`, `expectReset`, `clearPending`, `expectGuess`. |
| `WordleVoice` (type) | Adapter type. | — | `ReturnType<typeof createWordleVoice>`. |

Private helpers: `guessesLeft`, `statusLine`, `unavailableText`,
`playCommand`, `guessCommand`, `remainingCommand`, `guessesCommand`,
`confirmResetCommand`, `confirmRevealCommand`; constants `PROMPTS`, `DECLINED`,
`NUMBER_WORDS`, `MAX_SEEN`, `SIX_GUESSES`.

## Cross-component glue

### wordleActive.ts

File: [`wordleActive.ts`](../../../../apps/web/src/lib/wordle/wordleActive.ts).

`createActiveSync(send, isOpen, pending?, finished?)` publishes
`{type:'wordle.active', value}`, `{type:'wordle.pending', value}` and
`{type:'wordle.finished', value}` (today's game won or lost, so the worker offers
to close instead of asking for a guess), swallowing
a synchronous throw and a rejected send. The launcher's effect reads the game
view through `finished`, so a win or loss re-publishes the flags. The room may not exist when the game
opens, so `handleEvent` re-publishes on every `status` event except
`disconnected` and `reconnecting`.

`applyWordleToolEvent(game, event, voice?)` reacts to model tool events:
`confirm_guess` arms the yes/no for `event.word` without speaking;
`confirm_reset` arms reset; `close` closes the game; `open` (the worker recorded
a guess or started the game) clears any pending yes/no, whose read-back is stale
now, opens a closed popup and then refreshes; any other action refreshes in place.

`sendGuessed(send, via)` sends `{type:'wordle.guessed', via}` after a recorded
guess, and nothing when there is no call (`send` undefined); a throw or a
rejected send is swallowed. The notice carries no game state: the worker reads
the stored game (`/internal/agent/wordle/latest`), answers each guess once and
ignores the notice while the popup is closed.

### wordleOpen.svelte.ts

File: [`wordleOpen.svelte.ts`](../../../../apps/web/src/lib/wordle/wordleOpen.svelte.ts).
Module-level runes shared by the rail entry, the shell and the stage.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `requestWordleOpen` | Asks the launcher to open. | `element?` -> `void` | Stores the opener and increments the request counter. |
| `wordleOpener` | Current opener. | — -> `HTMLElement \| null` | The control focus returns to. |
| `clearWordleOpener` | Forgets the opener. | — -> `void` | Called when the game closes. |
| `wordleOpenRequests` | Current request counter. | — -> `number` | Read by the launcher effect. |
| `setWordleDialogOpen` | Records the dialog state. | `boolean` -> `void` | Read by the shell's Escape handler. |
| `wordleDialogOpen` | Current dialog flag. | — -> `boolean` | `AppShell` yields Escape while true. |

`createActiveSync`, `applyWordleToolEvent` and `sendGuessed` are exported from
`wordleActive.ts`; the prose above covers them.

### wordleVoiceSupport.ts

File: [`wordleVoiceSupport.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceSupport.ts).
Production-path source used only by the Wordle unit tests; it is not imported by
runtime components. It provides `ZERO_MARKS` (five absent marks), the
`FakeWordle` interface (fake port plus recorded `spoken`, `calls`, `state`,
`guessResult`, `allowed` and `pendingFlags`), `fakeGame` (a fake port whose
default guess is an all-absent row and whose default word check allows every
word), `setup` (fake game opened, with `createWordleVoice` wired to record
speech and pending flags) and `transcript` (a finalized user `VoiceEvent` at
epoch 1).

## Components

All component files live under
[`apps/web/src/lib/wordle/`](../../../../apps/web/src/lib/wordle/).

| component | props / callbacks | what it renders or does |
| --- | --- | --- |
| [`WordleLauncher.svelte`](../../../../apps/web/src/lib/wordle/WordleLauncher.svelte) | `runtime?: VoiceRuntime` | Creates the one game and voice adapter; reads the per-tab scope from `sessionStorage` (`'sarjy-wordle-voice-scope'`, a random 12-character id or a fallback); subscribes to the runtime; publishes active/pending; handles open requests; portals `WordleStage` into `'shell-dialog-region'`; exposes a DEV-only `window.__sarjyWordleVoice` bridge (`finalize`, `tool`, `spoken`, `state`) and clears pending/opener on close. |
| [`WordleStage.svelte`](../../../../apps/web/src/lib/wordle/WordleStage.svelte) | `game: WordleGame` | Backdrop plus `role="dialog"` stage; header, optional reset confirmation, panel or board/keyboard, stats, status, voice reply, help and a polite live region. Owns global keydown (letters, Enter, Backspace, Escape, ignoring modifiers and text inputs), the one-second countdown tick, initial focus, focus return and backdrop-click close. |
| [`WordleHeader.svelte`](../../../../apps/web/src/lib/wordle/WordleHeader.svelte) | `dateLabel`, `puzzleDate`, `countdown`, `timezone`, `onclose`, `onreset` | Title, `<time>` date, next-puzzle countdown with timezone, reset and close buttons. |
| [`WordleBoard.svelte`](../../../../apps/web/src/lib/wordle/WordleBoard.svelte) | `board: BoardRow[]`, `revealedRow` | A `role="grid"` 6×5 grid with per-cell labels, marks, symbols and a reveal animation class. |
| [`WordleKeyboard.svelte`](../../../../apps/web/src/lib/wordle/WordleKeyboard.svelte) | `keyMarks`, `disabled`, `onpress` | Three key rows with wide Enter/Backspace, per-key marks and accessible names ("Enter guess", "Delete letter", letter plus mark). |
| [`WordleStats.svelte`](../../../../apps/web/src/lib/wordle/WordleStats.svelte) | `stats: WordleStats \| null`, `unavailable` | Definition list Played/Won/Streak/Best, or an honest "Stats unavailable". |
| [`WordleStatus.svelte`](../../../../apps/web/src/lib/wordle/WordleStatus.svelte) | `view`, `notice`, `attempts`, `answer?`, `remaining` | Playing status line (a notice wins) or the terminal result plus the answer. |
| [`WordlePanel.svelte`](../../../../apps/web/src/lib/wordle/WordlePanel.svelte) | `view: 'loading' \| 'unavailable' \| 'error'`, `notice`, `onretry` | Loading panel with `aria-busy`, or an alert panel with Retry and no fabricated board. |
| [`WordleResetConfirm.svelte`](../../../../apps/web/src/lib/wordle/WordleResetConfirm.svelte) | `busy`, `onconfirm`, `oncancel` | `role="alertdialog"` "Reset today's game?"; Escape cancels; the cancel button is focused on mount; confirm disables while busy. |
| [`WordleEntry.svelte`](../../../../apps/web/src/lib/wordle/WordleEntry.svelte) | `onopen(opener?)` | "Daily Wordle" rail button with `aria-haspopup="dialog"`; passes itself as the opener. Rendered by `lib/history/ChatHistorySidebar.svelte`. |

[`wordle.css`](../../../../apps/web/src/lib/wordle/wordle.css) styles the fixed,
blurred, themed backdrop at `z-index: 60`, the stage at `min(560px, 100%)` with
internal scroll inside `100dvh`, the correct/present tiles from tokens and the
derived absent pair, the keyboard, stats, status, confirmation and reveal
animation, with breakpoints at 767 px and 389 px and reduced-motion rules.

## Random rounds

With `WORDLE_RANDOM_ENABLED` the server adds `rounds: true` to the today, play and reset bodies, and
`kind: 'random'` to a round's game ([API side](../../api/platform/wordle-rounds.md)). The client reads both only when
present, so with the switch off every state, request and spoken line is as before.

- **API.** `WordleToday.rounds?`, `WordleGame.kind?: 'random'`, `PlayMode` (`'any' | 'daily' | 'new'`),
  `client.play(mode)` (`POST wordle/play {mode}`) and `client.guess(word, requestId, gameId?)`, which sends
  `game_id` only when given.
- **State.** `WordleGameState` gains `rounds`, `gameId` and `round` (the round's id, absent for the daily);
  `applyGameIdentity` (`state, today`) sets them from a today body (`applyToday` and the reset path call it).
  `game.play(mode)` waits for an in-flight request, clears a pending guess and loads the body `client.play`
  returns. A typed or spoken guess sends `gameId` while rounds are on (`gameFor`), so a guess for a replaced round
  is refused (409 `WORDLE_GAME_CHANGED`) instead of landing on the new one; the guess actions then reload the board
  and say "The game changed. Here's the current board." (a board left open past the puzzle rollover, or a game
  changed in another tab), so a retry never repeats the same refusal. Spoken guess request ids are keyed on
  `state.round ?? state.puzzleDate`, so the same word in two rounds of one day is two guesses.
- **Phrases.** `wordle_commands.json` has a `rounds` object with two rows the web client checks around the earlier
  play row: `play_daily` ("play today's Wordle", "play the daily Wordle") gives `{kind: 'play', mode: 'daily'}`;
  `play_round` ("play another Wordle", "play Wordle again", "start a new Wordle game") gives `mode: 'any'`. Each
  carries `fallback`, what the earlier rows made of the same words (often `ambiguous`), which the adapter uses when
  the server has rounds off. Every text they match is already a worker command, so the worker stays silent for it
  (`test_every_phrase_a_round_row_claims_is_already_a_worker_command`).
- **Voice lines.** [`wordleVoiceLines.ts`](../../../../apps/web/src/lib/wordle/wordleVoiceLines.ts) holds the
  adapter's spoken lines and helpers: `Say` (the speak callback type), `releasedAnswer`, `guessesLeft`,
  `statusLine`, `unavailableText`, `roundsOn` (rounds are on for the loaded game) and `playCommand(game, say,
  mode)`: open, load, and with rounds on `game.play(mode)`, then "Here's a random Wordle." or the daily line. A
  restart in a round asks "Start this round over? Say yes to confirm." (`ROUND_RESET_PROMPT`).
- **Board.** `WordleHeader` titles a round "Random Wordle" (the daily stays "Daily Wordle"), `WordleResetConfirm`
  words a round's restart as "same word", and `WordleStatus` shows a **New word** button on a finished game
  (`onnew`, wired by `WordleStage` only while rounds are on) that calls `game.play('new')`. `.wordle-result` does
  not shrink, so the button stays above the keyboard on a short screen.

## Invariants and gotchas

- The server owns marks and the answer. The UI never derives a mark from the
  answer, and `releasedAnswer`/the normalisers expose the answer only in a
  terminal game.
- A guess request id is reused only for a retry of the same word; a changed
  word, day or scope is a new id, so a replay is idempotent and a new guess is
  not.
- Transcript commands are deduped by `epoch:segmentId`; a new instruction
  supersedes a pending confirmation unless it restates the same kind.
- Wordle is mounted at stage level and portalled into the shell dialog region; a
  rail-mounted launcher would be hidden or inert when the narrow rail is closed.
- Closing the dialog clears pending confirmations and returns focus to the
  opener; a voice-opened game has no opener and keeps the previous active
  element.
- A word-list check failure still confirms a spoken guess, because the guess
  request is authoritative.
- A refresh failure keeps the board the player sees; the next tool event
  retries.
- Stats failure shows "unavailable" rather than failing the puzzle.
- `wordleGame.svelte.ts` and `wordleOpen.svelte.ts` use runes and are therefore
  `.svelte.ts`; the Vitest config includes the Svelte plugin so they compile.
- `wordleVoiceSupport.ts` is test-only despite living under `src`.

## Tests

- `apps/web/src/lib/wordle/wordleApi.test.ts` — normalisation, resume,
  unavailable payloads, answer hiding and release, mark aliases, stats,
  client paths and the reset route.
- `apps/web/src/lib/wordle/wordleState.test.ts` — board rows, keyboard marks,
  labels, spoken description, status copy, dates and countdown formatting.
- `apps/web/src/lib/wordle/wordleCommands.test.ts` — normalisation, empty and
  malformed guesses, unrelated speech, confirm/cancel, stable request ids,
  duplicates and every shared parity fixture.
- `apps/web/src/lib/wordle/wordleVoice.test.ts`,
  `wordleVoiceConfirm.test.ts` and `wordleVoiceReset.test.ts` — the adapter's
  command handling, dedupe, confirmations, spoilers, re-prompting, and a
  recorded guess's line shown but not spoken in a call (`showOnly`).
- `apps/web/src/lib/wordle/wordleGame.test.ts` — the `wordle.guessed` notice:
  sent once for a recorded typed guess (`'voice'` for one recorded after a yes),
  never for a short draft or a refused guess, and nothing without a call.
- `apps/web/src/lib/wordle/wordleActive.test.ts` — active/pending publication
  and tool events.
- `apps/web/test/wordle.spec.ts`, `wordle-narrow.spec.ts`,
  `wordle-reset.spec.ts`, `wordle-runtime-wiring.spec.ts`,
  `wordle-tool.spec.ts` and `wordle-voice.spec.ts` — the browser behaviour,
  described in [`tests-playwright.md`](tests-playwright.md).
