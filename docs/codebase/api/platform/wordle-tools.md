# Wordle tools for the model

[`apps/api/app/services/wordle_tools.py`](../../../../apps/api/app/services/wordle_tools.py)
turns the Wordle game services into the five tools the voice model can call
(`play`, `guess`, `status`, `close`, `reset`). Every call returns a plain dict
with `message` (facts for the model to word), `spoken` (the exact line the voice
worker speaks) and `ui` (how the worker syncs the web popup). A recorded guess
also carries its facts as data (`guess_facts`), so the worker can check the reply
the model words for it. Results never carry the answer until the server has
released it for a finished game. `wordle_latest` serves the same facts to the
worker after a guess typed on the board, without a turn.

## Where it sits

Called by `routes/wordle_tools.py`, which registers
`/internal/agent/tool/wordle-{play,guess,status,close,reset}` behind the worker
secret and the durable tool-operation ledger (`run_tool` in `routes/worker.py`),
so a retried tool call replays one result. The same module's
`register_wordle_latest_route` registers `/internal/agent/wordle/latest` behind
the worker session guard (and the live-conversation check, so a deleted
conversation 404s); it needs no turn because the worker reads it before it opens
the turn that answers a board guess. It calls `wordle.ensure_today`,
`ensure_game`, `game_view`, `submit_guess` and `allowed_words`, plus
`domain.wordle` validation (`normalize_guess`, `guess_allowed`). Tables: the
three Wordle tables. On the Wordle tool path only.

## Constants

- `DISABLED` — `{status: "disabled", spoken, message}` used when the feature
  flag is off.
- `REVEAL_HINT` — the instruction that the model must state only stored facts and
  must not reveal the answer (giving up gets a hint instead).
- `FIXED_RESULTS` — the `reset` and `close` results, which never read the game.
- `ERROR_MESSAGES` — model-facing text for `WORDLE_GUESS_INVALID`,
  `WORDLE_NOT_IN_LIST`, `WORDLE_GAME_OVER`, `WORDLE_GUESS_CONFLICT` and
  `WORDLE_REQUEST_CONFLICT`.
- `UNAVAILABLE` — the fallback sentence for an unknown code.

## Walkthrough

`wordle_tool` handles the actions in this order:

1. `enabled` false → a copy of `DISABLED`; nothing is read or written.
2. `reset` and `close` → a copy of their `FIXED_RESULTS` entry. `reset` is
   `confirm_required` with `ui="confirm_reset"` and records nothing ("The model
   never resets directly: this only asks the client to run the spoken
   confirmation."); `close` is `closed` with `ui="close"`; the game is untouched.
3. `hint` (the worker's give-up path, `wordle-hint`) → after `_today`,
   `{status: "hint", ui: "open", spoken: give_up_speech(view, answer)}`; nothing
   is recorded and no attempt is spent.
4. Otherwise `_today` ensures today's puzzle and the owner's game and builds a
   `GameView` with the answer.
5. For `guess` on a terminal game: a game-over payload with `ui="open"`, the
   factual description and the spoken guess count.
6. For an exact repeat of a tried word: `status: "repeat"` with `ui="refresh"`
   and no attempt spent.
7. For `confirm=True`: normalize and list-check, then a `confirm_guess` payload
   with the letters spoken and nothing recorded.
8. Otherwise `submit_guess` with `request_id=f"tool-{request_id}"` and the
   refreshed view.
9. Finally build `{status, ui, spoken, message}` (a recorded `guess` adds
   `guess_facts(view)`); `play` prepends the instruction
   that every later five-letter word is a guess and the model must not call
   `play_wordle` again, `status` uses `ui="refresh"`, every other action
   `ui="open"`.

A `WordleServiceError` anywhere inside becomes `_error(exc.code, word=…)`, so the
worker receives a coded, honest failure instead of an exception.

## Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_marks_text` | Renders one guess as `"WORD: A green, B gray, …"`. | word, marks -> `str` | `zip(..., strict=True)` requires exactly five marks; a shorter mark tuple raises. |
| `_spoken_board` | Renders every guess as one spoken line. | view -> `str` | Each guess ends with a period; an empty board yields `""`. |
| `_spoken_guess` | Renders the newest guess in spoken form. | guess -> `str` | Same `strict` zip requirement. |
| `spoken_for` | The exact line the voice speaks, derived only from the stored game. | view, keyword `prefix`, `scope` (`latest`/`board`/`count`) -> `str` | Won → "You got it in N guesses. Well done."; lost → "Out of guesses. The answer was X."; in progress → guesses left, plus the latest guess (`latest`), the whole board (`board`) or only the count (`count`). Never model prose. |
| `guess_facts` | The newest guess and the game's state as data. | view -> `{game_id, word, marks, guesses, attempts_remaining, answer}` | `word` is `None` and `marks` empty before the first guess; `answer` is the view's own field, so it stays `None` until the game is won or lost. The voice worker's `wordle_reply.guess_result` accepts only a body carrying all of them. |
| `wordle_latest` | Today's game for the voice worker after a guess recorded outside the call's speech (typed on the board, or a spoken guess the web client recorded after a yes). | session, keyword `owner_id`, `enabled`, `source`, `timezone` -> `{**guess_facts, status, spoken}` | Read-only apart from `_today` creating the day's game if missing; no turn and no tool ledger. Disabled → `{status: "disabled"}`; a `WordleServiceError` → `{status: "error", code}`. `spoken` is `spoken_for(view)`, the worker's fallback line. |
| `describe_game` | A factual paragraph for the model: the board, the status, the guesses remaining, and `REVEAL_HINT` while in progress. | view -> `str` | A lost game states the answer; a won game states the win and the board but not the answer; an in-progress game has neither. |
| `give_up_speech` | What "I give up" or "reveal the answer" says (owner, 3 Dec). | view, answer -> `str` | A finished game: "The answer was X.". In progress: "Don't give up yet." plus "You haven't tried A." and "How about Aster?" from `domain.wordle.hint` over `hint_words()`, either part left out when missing; never the answer. Shared by `GET /v1/wordle/hint` and the `hint` tool action. |
| `_today` | Ensures today's puzzle and the owner's game, then builds the view with the answer. | session, owner id, source, timezone -> `(puzzle, day, GameView)` | Uses the puzzle's stored date, not the wall clock, so a degraded fallback keeps the whole request on the same day. |
| `_Shown`, `_shown` | With rounds on, the game on screen (or the one `mode` asks for, through `wordle_rounds.play`) as day, view, answer, round id and choice; with rounds off, `_today`. | session, owner id, source, timezone, keyword `rounds`, `mode` -> `_Shown` | A guess is scored against `answer` and sent with `round_id`, so it lands on the round the user sees. |
| `_game_name` | "this random Wordle round" or "today's Wordle", used by `describe_game` and the play message. | view -> `str` | |
| `_reset_or_hint` | The `reset` confirmation and the `hint` line; a round's reset asks "Start this round over? Say yes to confirm." | action, shown -> `dict` | Records nothing. |
| `_play_opening` | The play line's opening: "Here's a random Wordle.", "Back to your random Wordle.", "Today's Wordle comes first." (a new word asked for while the daily is unfinished) or "Today's Wordle is ready.". | shown, mode -> `str` | |
| `_error` | Builds `{status: "error", code, message, spoken}` from the code maps. | code, keyword `word` -> `dict` | Special-cases `WORDLE_NOT_IN_LIST` with the attempted word; unknown codes fall back to `UNAVAILABLE` and a generic spoken line. |
| `wordle_tool` | Runs `play`, `guess`, `status`, `close`, `hint` (and the `reset` confirmation request) for the conversation owner. | session, keyword `action`, `owner_id`, `enabled`, `source`, `timezone`, `word`, `request_id`, `confirm`, `rounds`, `mode` -> `dict` | `WordleServiceError` → `_error(exc.code, word=...)`. The answer is present only if `game_view` released it. `reset`, `close` and a `confirm=True` guess record nothing. The `tool-` prefix on `request_id` makes a retried tool call replay through `(owner_id, request_id)`. |

## Invariants and gotchas

- The spoken line is authoritative and is built only from stored state, so the
  worker never has to paraphrase marks or outcomes from model text (pinned by
  `tests/test_wordle_worker_tools.py`).
- `reset` asks the client to run a spoken confirmation; the confirmed effect is a
  separate call (`confirm=True` on the guess, or the client's reset call). The
  tool itself never mutates on `reset`, `close` or `confirm`.
- An exact repeat of a word already tried returns `repeat` without an attempt even
  when `confirm` is false, so voice echo cannot burn a guess.
- `confirm=True` checks the list *before* asking, so a confirmed-but-invalid word
  fails immediately instead of after the user says yes.
- `ui` never carries the answer; the client refetches the authoritative game.
- The game view is built with `answer=puzzle.answer`, but `game_view` hides it
  while the status is `in_progress`, so a leak requires a status bug in that
  projection rather than a mistake here.

## Tests

`tests/test_wordle_tool_routes.py` (owner game reuse, latest-versus-board spoken
reply, idempotent guess, invalid and not-in-list words, the answer accepted when
absent from the list, confirm records nothing, close and disabled, worker secret,
reset only asks, the latest read without a turn and the facts on a recorded tool
guess), `tests/test_wordle_guess_reply.py` (the next turn's context after a board
guess), `tests/test_wordle_worker_tools.py` (worker side: registration,
popup sync, honest failure, disabled, topic, guess extraction, state claims, reset
confirmation, turn-start popup state, Jev open command, spoken readback,
worker/API agreement), `tests/test_select_tests.py`.
