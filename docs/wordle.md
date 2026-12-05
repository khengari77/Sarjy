# Daily Wordle backend

Server-owned daily Wordle: one answer per date, owner-scoped games, and a
narrow API that withholds the answer until the game is terminal.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `WORDLE_ENABLED` | `false` | Kill switch. Off means no fetch, no game writes and `503` on guess/stats/refresh. |
| `WORDLE_SOURCE_URL` | `https://www.nytimes.com/svc/wordle/v2/{date}.json` | JSON source template; `{date}` is `YYYY-MM-DD`. |
| `WORDLE_TIMEZONE` | `America/New_York` | Publisher's publication schedule used to resolve "today" and the refresh hour. Not the player's local zone. |
| `WORDLE_REFRESH_HOUR` | unset | Optional `0`-`23` local hour for the in-process pre-warm. |
| `WORDLE_RANDOM_ENABLED` | `false` | Random rounds once the daily is won or lost (needs migration `0029_wordle_rounds`). Off: every response is as before and `POST /v1/wordle/play` is `404`. See [codebase/api/platform/wordle-rounds.md](codebase/api/platform/wordle-rounds.md). |

The source must return a JSON object with `solution` (five A-Z letters in any
case; stored canonicalised uppercase) and `print_date` equal to the requested
date. Simulated or
fixture sources are used in tests; CI makes no live network call. Malformed,
missing or mismatched responses produce `WORDLE_UNAVAILABLE`; the service never
falls back to another date or a fabricated answer.

## Fetch-once guarantee

`wordle_puzzles.puzzle_date` is the primary key. `ensure_today()` resolves the
live date from the publisher's schedule zone, with any ingested row acting only
as an upper bound (a future-dated row is never served). The clock is only a
logged fallback when no schedule row exists. `ensure_today()` inserts a
short-lived claim row (`answer` is null) with `INSERT ... ON CONFLICT DO
NOTHING`; only the claimant calls the source. Concurrent requests poll the
stored row with capped exponential backoff, ending the transaction before every
poll on both dialects so the pooled connection is released instead of held
across the wait. Each source attempt is hard-capped by
`asyncio.timeout`, and the lease is asserted at import to exceed the whole
retry budget, so a slow source cannot be reclaimed mid-fetch. An expired
in-flight claim can be reclaimed atomically; a released claim records its
cooldown separately in `retry_after` together with the failure reason in
`last_failure`, so a cooled-down publication delay keeps serving the degraded
fallback instead of flickering to unavailable. The database uniqueness
guarantee, not the scheduler, is authoritative.

A `404` or a response for another date is `NOT_PUBLISHED`: the last ingested
answer is served as an explicitly logged degraded state. A `5xx`, timeout or
network failure is `BROKEN`: the API reports `WORDLE_UNAVAILABLE` instead of
masking the outage with a stale playable puzzle.

Refresh paths:

- Lazy `ensure_today()` on the first game request.
- Optional `WORDLE_REFRESH_HOUR` in-process pre-warm.

## API

All player routes require the demo identity cookie. The answer appears only
when `status` is `won` or `lost`; logs contain date/source metadata only.

- `GET /v1/wordle/today` → `{date, available, game}` (`game` is `null` when unavailable or disabled).
- `POST /v1/wordle/guesses` `{guess, request_id}` → marks plus game state; retries with the same
  `request_id` replay without consuming another attempt.
- `POST /v1/wordle/reset` → `{date, available, game}` for the fresh, empty game. Deletes **today's**
  game and its guesses for the caller (the puzzle and answer are untouched), so the player replays from
  scratch; it is allowed after a win or a loss too. Because the stats are computed from stored games, a
  reset game **disappears from the player's stats**, which is how a daily result can be replayed. No other
  state is touched (no memories, conversations or other days). Idempotent: with no game it is a no-op that
  still returns the fresh game. Rate-limited like guesses; 503 `WORDLE_DISABLED` when the kill switch is off.
- `GET /v1/wordle/stats` → `played`, `won`, `current_streak`, `max_streak` computed from stored games.

A game allows six guesses. Submission validates five A-Z letters. No bundled
dictionary is shipped because no permissively licensed list is vendored here,
so this is weaker than a dictionary check and is documented rather than hidden;
the source answer validation itself is strict.

Guesses are game state, not conversation turns: they do not create memories or
enter compiled context.

Guesses are serialized per game (`SELECT ... FOR UPDATE` on PostgreSQL, writer
lock on SQLite) and the terminal-status update's affected-row count is checked;
if another request finished the game first, the pending insert is rolled back
and the late guess is rejected with `WORDLE_GAME_OVER`. A duplicate
`request_id` still replays the original outcome, including after the game is
terminal.

## Migration

`migrations/versions/0011_wordle.py` adds `wordle_puzzles`, `wordle_games` and
`wordle_guesses` with owner/date indexes, the unique `(owner_id, puzzle_date)`
game key, the unique `(game_id, attempt)` guess order and the per-owner unique
`(owner_id, request_id)` idempotency key. `wordle_puzzles` carries the claim
lease plus a separate `retry_after` cooldown. Downgrade drops only the Wordle
tables. PostgreSQL deployments also get RLS and revoked `anon`/`authenticated`
grants on the new tables.

## Voice play (#110)

The web client adds a deterministic command adapter that consumes **finalized
user transcripts only** (`apps/web/src/lib/wordle/wordleVoice.ts`). Partials and
assistant segments never dispatch. Commands are parsed by
`wordleCommands.ts`; there is no second board and no second game state — the
adapter drives the same `createWordleGame` store the stage renders.

| Utterance | Behavior |
|---|---|
| "Play Wordle" / "Play today's Wordle" | Opens the stage and resumes today's game once (`GET /v1/wordle/today`). |
| "Play the daily Wordle" (random rounds on) | Always today's puzzle, finished or not (`POST /v1/wordle/play {mode: "daily"}`). |
| "Play another Wordle" / "Play Wordle again" (random rounds on) | Today's puzzle until it is won or lost, then a random round (`mode: "any"`). "Give me another word" in a game (Jev) or **New word** on a finished board asks for a new word (`mode: "new"`). |
| "Guess CRANE" / "C R A N E" | Normalizes to five A–Z letters and posts once with a replay-safe `request_id`. |
| "How many guesses left?" | Reads the shared server state. |
| "What did I guess?" | Reads the stored guesses; never the answer. |
| "Quit Wordle" / "Back to chat" | Closes the stage; the voice session, mic and transcript are untouched. |
| "Reveal the answer" (or "I give up", heard by Jev) | No question is asked. Once the game is over the stored answer is spoken. While the game is live the player gets a hint instead (owner, 3 Dec): a letter of the answer they have not tried and an everyday word that fits their past marks but is not the answer, e.g. "Don't give up yet. You haven't tried C. How about Brace?" (`GET /v1/wordle/hint`; the worker's `wordle-hint` tool). The answer never reaches the client mid-game. |

Design notes:

- A `request_id` is `scope-date-WORD`, where `scope` is a per-tab random id in
  `sessionStorage`. Retrying the same word (network failure or a repeated
  segment) replays the server row; an already-guessed word is rejected locally
  without a request.
- Segment ids are deduplicated per epoch, so a replayed finalized event cannot
  create a second guess or transition.
- Ambiguous or malformed speech is spoken back as a clarification and mutates
  nothing. Exact commands never generate a conversational turn, and the adapter
  has no `sendText` dependency.
- The answer lives only in the shared store's terminal state. The adapter's
  `releasedAnswer()` helper returns it only for `won`/`lost`, and the stage and
  voice reply read from that helper; an answer supplied early by a buggy server
  is dropped by `normalizeToday`.
- Replies are delivered twice from one string: the stage's single polite live
  region for sighted/screen-reader users, and `runtime.say(text)` which invokes
  the worker's `sarjy.say` RPC. The worker validates the caller is a human room
  participant, caps the payload at 300 characters, and calls
  `session.say(text, allow_interruptions=True, add_to_chat_ctx=False)`. The
  audible reply is therefore the exact command result, produced by TTS only,
  and never becomes a conversation-history turn.
- The worker suppresses the conversational reply for recognized commands. It
  loads the **same** allowlist from `packages/contracts/wordle_commands.json`
  (the web parser imports that file), and both `wordleCommands.test.ts` and
  `test_wordle_voice_worker.py` execute
  `packages/contracts/wordle_command_fixtures.json`. A recognized finalized
  transcript is neither compiled (`/internal/agent/turn/start`) nor streamed to
  the LLM. Contextual confirmation ("yes"/"no") is suppressed only while the
  client has published a pending question (`wordle.pending`: a reset or a spoken
  guess) on the existing `sarjy.control` data channel; ordinary "yes" stays
  conversational.

The command path is covered by `apps/web/src/lib/wordle/wordleCommands.test.ts`,
`wordleVoice.test.ts`, `apps/web/src/lib/audio/voice-runtime.test.ts`,
`tests/test_wordle_voice_worker.py` and the mocked-contract Playwright spec
`apps/web/test/wordle-voice.spec.ts`. A DEV-only `window.__sarjyWordleVoice`
seam injects finalized/partial transcript events in browser tests without a
LiveKit room; it is compiled out of production builds. Those tests also inject
a fake runtime through `window.__SARJY_VOICE_RUNTIME_FACTORY__` to observe the
exact `say`/`sendControl` payloads.

### Wordle mode and spoken-guess confirmation

While the popup is open the worker reports `wordle_open` on every `turn/start` and the call is in
**Wordle mode**:

- The model gets a short game prompt (`WORDLE_MODE_INSTRUCTIONS`) instead of the assistant persona,
  the shortest reply length, and only the Wordle tools; memory proposals are paused.
- App commands (theme, speed, captions, voice) and the exact Wordle commands still run first.
- Close phrases work only while the game is open, besides the exact "close Wordle": "close word" /
  "close word on" / "close world" (how speech-to-text hears "close Wordle"), polite lead-ins ("can you",
  "please", "let's", "I want to"), "stop playing", "I'm done (playing)", "end the game", a bare "quit"
  and a bare "close" / "close it" (contract `quit_active`; owner, 3 Dec: a bare "close" was read back as
  a guess once everyday words stopped being refused).
- A yes or no may carry a short acknowledgement: "yes, great", "yeah, right", "yes, that's it",
  "correct", "no, that's wrong" (contract `exact.confirm` / `exact.cancel`), so answering a read-back
  with "Yes, great." confirms it instead of starting a GREAT read-back.
- A bare yes or no with nothing waiting gets "There's no guess waiting — say or spell a five-letter
  word." with no model call. Once today's game is won or lost (the client sends `wordle.finished`), that
  line and any line asking for a guess become "Today's Wordle is finished. Say close Wordle to go back
  to chat."
- Everything else (questions, "I want to stop", "can we end the call") goes to the model under the
  strict game prompt, with the Wordle tools only (including `close_wordle`). Its prose may not play the
  game: without a tool call, a read-back ("S, A, U, C, E. Is that your guess?") becomes the real submit
  when the user said those letters, otherwise the nudge ("We're playing Wordle. Say a five-letter guess,
  or say close Wordle to chat."); a claimed mark, count or outcome becomes the server's real status.
- A guess that was **spelled** ("C R A N E", "guess c-r-a-n-e") counts at once, also when one or two
  words that could be its spoken form come with the letters ("Source, s a u c e." is speech-to-text for
  "Sauce, S A U C E"): the worker records those itself, since the client grammar leaves them alone.
  Letters with a negation or a question ("No, not S A U C E", "is it s a u c e") are never recorded
  without a yes: they are read back, or left to the model.
- A **spoken** word ("crane", "guess crane", "I think it's crane") is read back
  ("C, R, A, N, E. Is that your guess?") and counts only after "yes". "No" drops it, and a new
  spelled or spoken guess replaces it. The pending word lives in the web client
  (`wordle.pending` = `guess`), so yes/no never reach the model.
- Guesses must be in the Wordle allowed list (`apps/api/app/data/wordle_allowed_words.txt`) or be today's
  answer. Other words get `WORDLE_NOT_IN_LIST` and use no attempt; the client checks spoken words with
  `POST /v1/wordle/guesses/check` before asking for a confirmation.

With the popup closed no Wordle tool is sent, and the closed-state rule tells the model the popup is closed
(so it never repeats an earlier nudge as if the game were still open); asking to play goes through the
exact grammar or the Jev UI `wordle` family.

### Reset

The popup header has a reset button (confirmation dialog first). By voice, "reset wordle", "restart wordle"
and "start Wordle over" always work; "reset the game", "start over" and "start the game over" count only
while a game is open (`wordle.active`). The worker suppresses these turns (no model call); the client asks
"Reset today's game? Say yes to confirm." and publishes `{type: "wordle.pending", value: "reset"}`
(`"guess"` for a spoken guess's read-back, `null` to clear; giving up is answered with a hint, so there is no
reveal yes/no).
"yes" confirms, "no"/"cancel" declines, anything else cancels and is processed normally. The model tool
`reset_wordle` (`POST /internal/agent/tool/wordle-reset`, same tool-operation ledger) never resets: it
returns `confirm_required` and the worker signals `sarjy.wordle` `confirm_reset` so the client arms the same
spoken confirmation. The result is spoken as "Game reset. Six guesses left." and the popup refreshes
without a reload.

### Merge overlap

This change adds `say`/`sendControl` to `apps/web/src/lib/audio/voice-runtime.ts`;
the remote-audio analyser bookkeeping stays inline in that file. #115/#116 also
touch the runtime's teardown and transcription paths: keep their teardown ordering
when resolving conflicts.
`voice/connection.ts`, `voice/sessionAttempt.ts`, `orb/*` and the shell are not
changed by this slice.
