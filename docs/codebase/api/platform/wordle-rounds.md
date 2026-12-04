# Wordle: random rounds

[`apps/api/app/services/wordle_rounds.py`](../../../../apps/api/app/services/wordle_rounds.py)
adds random rounds to the daily game, behind `WORDLE_RANDOM_ENABLED` (default off; `Settings.wordle_rounds` is
`wordle_enabled and wordle_random_enabled`). The owner's idea (4 Dec): someone who has finished today's Wordle should
still be able to play. Asking to play gives the daily first; once it is won or lost, another request gives a round
with its own word. Naming the daily ("play today's Wordle") always gives the daily, finished or not. Rounds never
count toward the stats or the streak.

With the switch off every response, the Jev request and the worker bootstrap are what they were before: the
`"rounds"` and `"kind"` keys appear only when it is on, and `POST /v1/wordle/play` answers 404
`WORDLE_RANDOM_DISABLED`.

## The game on screen

There is no "current game" column. The game on screen is the owner's most recently touched game of the current
puzzle day (`updated_at`, then `id`), and today's daily when there is none or when the latest one is a daily.
Opening a game (`_touch`) and every guess update `updated_at`, so the web board, the voice tools and the hint all
follow the same game without any client state. A round left from an earlier puzzle day is never on screen; the next
"new" round deletes it.

## Choosing a game

`choose_game(mode, *, current_in_progress, daily_finished, round_open)` in `domain/wordle.py` is the pure rule:

| `PlayMode` | Rule | `PlayChoice` |
|---|---|---|
| `DAILY` | always | `DAILY` |
| `ANY` | the game on screen is in progress | `CURRENT` |
| `ANY` | today's daily is not won or lost (or not started) | `DAILY` |
| `ANY` | a round of today is open | `OPEN_ROUND` |
| `ANY` | otherwise | `NEW_ROUND` |
| `NEW` | today's daily is not finished | `DAILY` (never skipped) |
| `NEW` | otherwise | `NEW_ROUND`, replacing any unfinished round |

`play(db, *, owner_id, puzzle, mode, rng=None)` gathers the three facts, applies the rule, touches the chosen game and
returns `Played(current, choice)`. The choice lets the voice tool say "Here's a random Wordle" or "Today's Wordle
comes first".

## Rounds

- **Words.** `round_words()` reads `app/data/wordle_round_words.txt` (1,726 words): the everyday hint words with
  plurals, past tenses, names, brands and rare or offensive words removed by
  `scripts/build_wordle_round_words.py` (`round_word`). Cached and sorted.
- **Picking.** `pick_round_answer(words, used, rng)` picks uniformly from the words the owner has not had as a
  round answer, excluding today's daily answer; once every word is used it picks from all of them. An empty list
  raises `WORDLE_ROUND_WORDS_EMPTY`. Production uses `random.SystemRandom`.
- **Storage.** A round is a `wordle_games` row with `kind = 'random'` and its own `answer`, dated with the current
  puzzle day. `wordle_games` has row-level security on and no client access, and `game_view` releases the answer
  only once the game is won or lost, as for the daily.
- **One open round.** The partial unique index `uq_wordle_games_owner_open_round` (`owner_id` WHERE
  `kind = 'random' AND status = 'in_progress'`) allows one unfinished round per owner. `_new_round` deletes the old
  one (`_drop_open_rounds`: its guesses, then the row) and inserts with `insert_ignore(..., index_where=
  WORDLE_OPEN_ROUND_WHERE)`, then reselects, so two requests at once show one round
  (`test_postgres_concurrent_new_rounds_leave_one_open_round`).
- **Restart.** `reset_round(db, game)` keeps the word, deletes the guesses and sets the round back to in progress.
  The daily's reset still deletes the daily game (`reset_game`).

## Types and symbols

| Symbol | What it does | Notes |
|---|---|---|
| `WordleKind` | `daily` or `random` | `domain/wordle.py`; `wordle_games.kind`, server default `daily` |
| `PlayMode` | `any`, `daily`, `new` | what the request asked for |
| `PlayChoice` | `CURRENT`, `DAILY`, `OPEN_ROUND`, `NEW_ROUND` | what was shown |
| `choose_game` | the table above | pure |
| `pick_round_answer` | a fresh round word | `WORDLE_ROUND_WORDS_EMPTY` on an empty list |
| `round_words` | the round word list | `functools.cache` |
| `CurrentGame` | a game and its answer; `is_round` | the answer is passed to scoring, never sent while in progress |
| `Played` | `CurrentGame` plus the `PlayChoice` | |
| `current_game` | the game on screen | today's daily (created through `ensure_game`) when none |
| `_with_answer` | pairs a game with the round's or the puzzle's answer | a round without an answer is 503 `WORDLE_UNAVAILABLE` |
| `_daily` | today's daily as a `CurrentGame` | |
| `_daily_if_started` | today's daily, if the owner has one, while a round is on screen | `None` means the daily was never started, so it is not finished |
| `_touch` | puts a game on screen | updates `updated_at` and commits |
| `_open_round` | the owner's unfinished round, any day | at most one, by the index |
| `_drop_open_rounds` | deletes unfinished rounds except `keep` | an unfinished round is not scored |
| `_new_round` | replaces the open round with a new word | see above |
| `play` | the choice rule against the database | |
| `reset_round` | restart a round with the same word | |

`services/wordle.py` gained `_daily_game` (the owner's daily for a date, filtered to `kind = 'daily'`, used by
`ensure_game` and `reset_game`), a `game_id` argument on `_locked_game` and `submit_guess` (lock that game by id and
owner; a game that is gone is 409 `WORDLE_GAME_CHANGED`), `GameView.kind`, and `player_stats` counts dailies only.

## Routes and tools

- `POST /v1/wordle/play` (`PlayInput.mode`, default `any`) returns the shown game as `{date, available, game,
  rounds: true}`; 503 `WORDLE_DISABLED`, 404 `WORDLE_RANDOM_DISABLED`, 429 `WORDLE_RATE_LIMITED`. See
  [`../routes/wordle-actions-system-routes.md`](../routes/wordle-actions-system-routes.md).
- `GET /v1/wordle/today`, `GET /v1/wordle/hint`, `POST /v1/wordle/reset` and `POST /v1/wordle/guesses` act on the
  game on screen. A guess may carry `game_id`; when it is not the game on screen the guess is refused with 409
  `WORDLE_GAME_CHANGED`, never moved to another game. The web board reloads on that code; the voice tool says
  "The game changed, so that guess wasn't counted. Say it again."
- The voice tools (`wordle-play` with `mode`, `wordle-guess`, `wordle-status`, `wordle-reset`, `wordle-hint` and
  `/internal/agent/wordle/latest`) follow the same game: [`wordle-tools.md`](wordle-tools.md).
- Jev: with rounds on, the family question gains `wordle_daily` (naming today's puzzle) and the in-game question
  gains `another` (a new word): [`../commands-and-budget/command-classification-and-jev-ui.md`](../commands-and-budget/command-classification-and-jev-ui.md).

## Migration

`0029_wordle_rounds` adds `kind` (server default `daily`, so every existing game stays a daily) and `answer`, and
replaces the unique constraint `uq_wordle_games_owner_date` with two partial unique indexes:
`uq_wordle_games_owner_daily` (`owner_id, puzzle_date` WHERE `kind = 'daily'`) and
`uq_wordle_games_owner_open_round`. The downgrade deletes the rounds and their guesses first, then restores the
constraint. `WORDLE_DAILY_WHERE` and `WORDLE_OPEN_ROUND_WHERE` in `infrastructure/database.py` are the two
predicates, shared by the model and the inserts.

## Tests

`tests/test_wordle_rounds.py` (the rule, the word list against the script, the routes, secrecy, stats, stale
`game_id`, restart, off), `tests/test_wordle_postgres.py` (concurrent new rounds), `tests/test_wordle_migrations.py`
(upgrade keeps dailies and allows rounds), `tests/test_wordle_tool_routes.py`
(`test_with_rounds_play_tools_follow_the_game_on_screen`), `tests/test_jev_wordle_rounds.py`,
`tests/test_wordle_worker_tools.py`, `apps/web/src/lib/wordle/wordleRounds.test.ts` and
`apps/web/test/wordle-rounds.spec.ts`.
