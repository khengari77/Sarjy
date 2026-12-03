# Wordle: source, fetch-once storage and game services

[`apps/api/app/services/wordle.py`](../../../../apps/api/app/services/wordle.py)
is the daily-puzzle slice of the API: a configurable source adapter, a durable
"fetch once per date" protocol built on the `wordle_puzzles` primary key, and the
game services (ensure, guess, view, stats, reset) plus the optional daily refresh
loop. The rule the whole module is built around: a request first inserts a
short-lived claim row and only the caller that inserted it, atomically reclaimed
an expired in-flight claim, or re-claimed a released row once its cooldown has
passed may call the external source; everyone else waits briefly for the stored
answer. The model-facing tools built on top are in
[`wordle-tools.md`](wordle-tools.md); the HTTP surface is
[`../routes/wordle-actions-system-routes.md`](../routes/wordle-actions-system-routes.md).

## Where it sits

Called by:

- `routes/wordle.py` — the player API (`ensure_today`, `ensure_game`,
  `game_view`, `submit_guess`, `reset_game`, `player_stats`, `allowed_words`) and
  the internal `POST /internal/wordle/refresh` endpoint (`ensure_today`);
- `routes/wordle_tools.py` through `services/wordle_tools.py` — the voice tools;
- `main.create_app` / `main.lifespan` — `HttpWordleSource(config.wordle_source_url)`
  and `wordle_refresh_loop`.

Tables: `wordle_puzzles`, `wordle_games`, `wordle_guesses`. Not on the ordinary
turn path; on the Wordle tool path.

## Constants

`MAX_FETCH_ATTEMPTS = 3`, `FETCH_TIMEOUT_SECONDS = 8.0`,
`BACKOFF_SECONDS = (0.1, 0.25)`,
`RETRY_BUDGET_SECONDS = 3 * 8.0 + 0.35`,
`CLAIM_LEASE_SECONDS = RETRY_BUDGET_SECONDS * 2 + 10`, `CLAIM_LEASE`,
`RETRY_COOLDOWN = 60 s`, `CLAIM_WAIT_SECONDS = CLAIM_LEASE_SECONDS + 5`,
`CLAIM_POLL_SECONDS = 0.05`, `CLAIM_POLL_MAX_SECONDS = 1.0`,
`SUBMIT_RETRIES = 4`, `WORDLE_ALLOWED_WORDS_PATH`
(`app/data/wordle_allowed_words.txt`), and the shared failure vocabulary
`WORDLE_NOT_PUBLISHED`, `WORDLE_SOURCE_FAILED`, `WORDLE_UNAVAILABLE`.

`validate_claim_lease(lease, retry_budget)` raises
`ValueError("WORDLE_CLAIM_LEASE_TOO_SHORT")` when the lease does not strictly
exceed the retry budget; it is called at import time on `CLAIM_LEASE`, so a lease
too short to outlive the bounded fetch cannot ship. The comment explains the
consequence it prevents: if a lease could expire mid-fetch, another request would
reclaim the row and call the source twice for one puzzle.

## Types

| Symbol | Shape | Meaning |
|---|---|---|
| `WordleSourceError` | `code` | A failure raised inside the source boundary: `WORDLE_NOT_PUBLISHED`, `WORDLE_SOURCE_FAILED`, `WORDLE_SOURCE_INVALID`, `WORDLE_SOURCE_DATE_MISMATCH`. |
| `WordleServiceError` | `code`, `status` (default 409) | A service failure carrying the HTTP status the routes should use. |
| `FetchedPuzzle` | frozen: `answer`, `source`, `payload_hash` | One validated source answer. |
| `WordleSource` | protocol: `label: str`, `async fetch(puzzle_date)` | The injectable source seam (`HttpWordleSource` in production, a fake in tests). |
| `GuessView` | frozen: `word`, `marks: tuple[str, ...]` | One stored guess. |
| `GameView` | frozen: `id`, `date`, `status`, `guesses`, `answer`, `attempts_remaining` | The projection the routes and tools render. |
| `GuessOutcome` | frozen: `game`, `word`, `marks` | A submitted (or replayed) guess. |
| `WordleStats` | frozen: `played`, `won`, `current_streak`, `max_streak` | The player's record. |

## Walkthrough: fetch once per date

```mermaid
flowchart TD
    E["ensure_today"] --> D["scheduled_puzzle_date<br/>resolve_puzzle_date(instant, timezone)"]
    D --> P["ensure_puzzle(day)"]
    P --> R{"row exists with an answer?"}
    R -->|yes| SERVE["return it"]
    R -->|no| I["insert claim row: answer NULL,<br/>claim_id, claim_expires_at, last_attempt_at"]
    I --> W{"insert won?"}
    W -->|yes| F["_fetch_with_retries"]
    W -->|no| C["_contend_for_claim"]
    C -->|"stored answer"| SERVE
    C -->|"expired in-flight lease stolen<br/>or released row re-claimed"| F
    C -->|"released row still cooling<br/>or poll deadline"| ERR["WordleServiceError<br/>NOT_PUBLISHED or UNAVAILABLE"]
    F -->|success| U["UPDATE ... WHERE claim_id = ours"]
    U -->|"rowcount 1"| SERVE
    F -->|failure| REL["_release_claim<br/>retry_after = now + 60 s"]
    REL --> ERR
    P -->|"NOT_PUBLISHED"| FB["_servable_ingested_puzzle<br/>newest stored answer on or before the schedule"]
    FB -->|found| SERVE2["serve stored date, log a warning"]
    FB -->|none| UNAVAIL["WORDLE_UNAVAILABLE 503"]
```

Reading the flow:

- `ensure_today` decides the *schedule* date from the publisher's timezone
  (`domain.wordle.resolve_puzzle_date`), then calls `ensure_puzzle`. Only a
  `WORDLE_NOT_PUBLISHED` failure triggers the degraded fallback; a broken source
  (5xx, transport failure, timeout) re-raises, because "a stale answer must never
  mask an outage".
- `ensure_puzzle` treats the `puzzle_date` primary key as the lock. The loser of
  the insert race does not fetch; it calls `_contend_for_claim`, which may steal
  only an in-flight lease whose expiry has passed, and otherwise honours the
  separate `retry_after` cooldown.
- The winner's completion update is fenced by `claim_id`, so a request that lost
  its lease cannot overwrite a newer claim or an answer stored by someone else.
- A failed fetch releases the claim with a 60 s `retry_after` and records
  `last_failure`, so a cooled-down row keeps reporting *why* it is cooling: the
  contender distinguishes `WORDLE_NOT_PUBLISHED` (serve the fallback) from
  `WORDLE_UNAVAILABLE` (report an outage).

## Walkthrough: a guess

`submit_guess` normalizes the word (`422 WORDLE_GUESS_INVALID` on a bad shape),
then loops up to `SUBMIT_RETRIES` times:

1. `_locked_game` selects the owner's game `FOR UPDATE`, creating it through
   `ensure_game` and re-selecting when it is the first guess of the day.
2. `_replay_guess` returns the stored outcome for a duplicate
   `(owner_id, request_id)`; a *different* game or word for the same id rolls back
   and raises `WORDLE_REQUEST_CONFLICT` 409.
3. A terminal game rolls back and raises `WORDLE_GAME_OVER` 409.
4. `guess_allowed` (a listed word, or today's answer even when it is not in the
   list) fails with `WORDLE_NOT_IN_LIST` 422, after the replay and game-over
   checks, so a committed request still replays and a finished game still says so
   without spending an attempt.
5. The test-only `_race_hook` fires, then the attempt number is
   `len(existing guesses) + 1`; more than six → `WORDLE_GAME_OVER`.
6. The guess is insert-ignored on `(game_id, attempt)`; a conflict or
   `IntegrityError` rolls back and retries the loop with a fresh snapshot.
7. The game row is closed with `UPDATE … WHERE status = 'in_progress'`. A
   `rowcount != 1` means someone else finished the game meanwhile: roll back so
   the unsanctioned guess does not survive, and raise `WORDLE_GAME_OVER`.
8. Insert and status update share one transaction, so a crash cannot leave a
   terminal guess on an in-progress game; after the commit the game is re-read and
   returned with a fresh `game_view`.

Exhausting the retries raises `WORDLE_GUESS_CONFLICT` 409.

## Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `validate_claim_lease` | Fails fast when a claim lease can expire before its retry budget closes. | `timedelta` lease, `timedelta` budget -> `None` | `ValueError("WORDLE_CLAIM_LEASE_TOO_SHORT")` unless the lease is strictly longer. |
| `allowed_words` | Reads the allowed-guess file once into an upper-case `frozenset`. | -> `frozenset[str]` | `functools.cache`, so the file is read once per process; blank lines are skipped. |
| `hint_words` | Reads `app/data/wordle_hint_words.txt` (`WORDLE_HINT_WORDS_PATH`): the 2,846 everyday words of the allowed list, built by `scripts/build_wordle_hint_words.py`. | -> `frozenset[str]` | Cached like `allowed_words`; a subset of it (tested). Used only for give-up hints, so a rare word (AEGER) is never suggested. |
| `parse_source_payload` | Validates one source answer, requires the payload's date to equal the requested date, and hashes the canonical JSON. | payload, `puzzle_date`, keyword `source` -> `FetchedPuzzle` | Non-dict → `WORDLE_SOURCE_INVALID`; an invalid answer → `WORDLE_SOURCE_INVALID`; `print_date`/`date` differing from the request → `WORDLE_SOURCE_DATE_MISMATCH`. The hash is SHA-256 over sorted, compact, UTF-8 JSON. |
| `HttpWordleSource` | Configurable JSON source; the only external call in the slice. | `url_template`, keyword `transport` -> instance | `label = url_template[:200]` is what gets persisted as `source`; the template receives `{date}`. |
| `HttpWordleSource.fetch` | Formats the date, GETs with an 8 s timeout and classifies the response. | `date` -> `FetchedPuzzle` | 404 → `WORDLE_NOT_PUBLISHED`; any other HTTP status, transport error or invalid JSON → `WORDLE_SOURCE_FAILED`; a non-dict body or a missing/non-string date → `SOURCE_FAILED`; a valid but different date → `NOT_PUBLISHED`; otherwise `parse_source_payload`. Comment: "A malformed body is a broken source, never a reason to serve yesterday's puzzle indefinitely." |
| `_iso` | Converts a datetime to a fixed-width UTC ISO string. | `datetime` -> `str` | Naive input raises `ValueError("WORDLE_TIMESTAMP_NAIVE")`; `timespec="microseconds"` keeps string lease/cooldown comparisons monotonic. |
| `_load_puzzle` | Selects one puzzle row with `populate_existing=True`. | session, date key -> `WordlePuzzle` or `None` | Bypasses the identity-map cache so a poll sees another request's commit. |
| `_latest_ingested_puzzle` | Newest row with a non-null answer, optionally bounded in SQL. | session, keyword `on_or_before` -> row or `None` | Used only for the degraded fallback. |
| `_servable_date` | Clamps a stored date to the wall date. | latest date or `None`, wall date -> `date` | The schedule is an upper bound; never returns a future date. |
| `scheduled_puzzle_date` | The date to fetch/advance to, per the publisher schedule. | instant, timezone -> `date` | Async delegation to `resolve_puzzle_date`; a bad zone raises `WordleValidationError("WORDLE_TIMEZONE_INVALID")`, which `ensure_today` turns into a 503. |
| `_servable_ingested_puzzle` | Newest stored answer that is not in the future relative to the schedule. | session, wall date -> row or `None` | A corrupt stored date or a future-dated row is logged and ignored (returns `None`). |
| `ensure_today` | Returns the live stored puzzle, falling back to the newest servable answer only when the wanted date is not published. | session, keyword `source`, `timezone`, `now`, `sleep` -> `WordlePuzzle` | Not published with no fallback → `WORDLE_UNAVAILABLE` 503. A source error or timeout re-raises rather than serving stale data. The fallback logs a warning with both dates. |
| `ensure_puzzle` | Returns an answered row, or claims the date, fetches, and stores the answer. | session, `date`, keyword `source`, `now`, `sleep` -> `WordlePuzzle` | At most one **concurrent (in-flight)** source call per puzzle: the claim lease (`CLAIM_LEASE`) outlives the bounded fetch so no second caller can steal the row mid-fetch, and the `claim_id` fence stops a stale caller from storing. That is not a permanent single fetch: `_release_claim` sets `retry_after = instant + 60 s`, and once that cooldown passes `_contend_for_claim` may re-claim the released row and call `_fetch_with_retries`, which makes up to three attempts. Losers contend or wait. On failure releases the claim into the 60 s cooldown and raises `WORDLE_NOT_PUBLISHED` 503 or `WORDLE_UNAVAILABLE` 503. A stored answer is returned even when this caller's fenced update lost, as long as the row now has one. |
| `_contend_for_claim` | Resolves an existing row after losing the insert race. | session, key, keyword `claim_id`, `now_iso`, `claim_expires_at`, `sleep` -> row or `None` | `None` means "you now own the claim, fetch". Only a lapsed in-flight lease is stolen; a released row is governed by `retry_after`, and while the cooldown is in the future the stored `last_failure` decides which coded error to raise. Once `retry_after` has passed, the released row is re-claimed and the caller fetches. If nothing can be claimed it polls for the answer and raises `WORDLE_UNAVAILABLE` at the deadline. |
| `_fetch_with_retries` | Fetches up to three times, each attempt under an 8 s `asyncio.timeout`. | source, date, sleep -> `(FetchedPuzzle, None)` or `(None, failure code)` | `WORDLE_NOT_PUBLISHED` is terminal and not retried; timeouts, source errors and any other boundary exception become `WORDLE_SOURCE_FAILED` after the backoffs. The total budget is bounded independently of httpx's per-operation timeout. |
| `_release_claim` | Fenced release of *our* claim: clears the claim fields, sets `retry_after = instant + 60 s`, `last_failure` and `last_attempt_at`. | session, key, keyword `claim_id`, `instant`, `now_iso`, `failure` -> `None` | Only while `answer IS NULL` and the claim is still ours. Commits. |
| `poll_delays` | Generates exponentially capped poll delays until the deadline. | deadline, keyword `initial`, `maximum` -> iterator of floats | Stops once the accumulated delay reaches the deadline, so total sleep is `CLAIM_WAIT_SECONDS` plus at most one final delay; the delay doubles up to `maximum`. |
| `_wait_for_answer` | Reads the row, ends the transaction, sleeps and repeats. | session, key, sleep -> row or `None` | The commit before the sleep makes the winner's commit visible past a SQLite snapshot and returns the pooled connection on PostgreSQL instead of pinning it across the backoff. |
| `ensure_game` | Insert-ignores the owner's game for the date, commits, then selects it fresh. | session, keyword `owner_id`, `day`, `now` -> `WordleGame` | Missing after the insert → `WORDLE_UNAVAILABLE` 503. `populate_existing` avoids a stale identity-map row. |
| `reset_game` | Deletes the owner's guesses and then the game for the date. | session, keyword `owner_id`, `day` -> `bool` | Idempotent: no game returns `False` without writing. The puzzle and answer are untouched. Deleting the game also removes it from stats, so a finished daily result can be replayed. |
| `game_view` | Loads guesses ordered by attempt and builds the projection. | session, game, keyword `answer` -> `GameView` | The answer is exposed only when the status is not `in_progress`; `attempts_remaining = max(0, 6 - len(guesses))`. |
| `_replay_guess` | Returns the stored outcome for a duplicate `(owner_id, request_id)`. | session, keyword `game`, `owner_id`, `request_id`, `word`, `answer` -> `GuessOutcome` or `None` | A different game or word rolls back and raises `WORDLE_REQUEST_CONFLICT` 409. |
| `_locked_game` | Locks the owner's game row for the date, creating it first when absent and re-selecting under the lock. | session, keyword `owner_id`, `day`, `key`, `instant` -> `WordleGame` | Comment: "Every guess path therefore takes the game-row lock before touching guess rows; a mixed lock order deadlocks PostgreSQL (40P01) against the unique guess index." Still missing → `WORDLE_UNAVAILABLE` 503. |
| `submit_guess` | Scores one guess atomically, replaying a duplicate request id. | session, keyword `owner_id`, `day`, `answer`, `guess`, `request_id`, `now`, `_race_hook` -> `GuessOutcome` | Four attempts at the lock/insert loop; on exhaustion `WORDLE_GUESS_CONFLICT` 409. Errors: `WORDLE_GUESS_INVALID` 422, `WORDLE_NOT_IN_LIST` 422, `WORDLE_GAME_OVER` 409, `WORDLE_REQUEST_CONFLICT` 409, `WORDLE_UNAVAILABLE` 503. `_race_hook` is a test seam fired after the status read and before the insert; production never passes it. |
| `_next_day` | True when the stored date parses to exactly one day after the previous one. | previous `date`, current string -> `bool` | A bad stored date returns `False` and breaks the streak. |
| `player_stats` | Reads terminal games ordered by date and computes played, won, current and max streak. | session, keyword `owner_id` -> `WordleStats` | A loss resets the current streak; a gap or unparsable date also restarts it. |
| `seconds_until_hour` | Seconds until the next local `hour:00` in the configured zone. | timezone, hour, `now` -> `float` | When the target is at or before the local time it adds a day. An unknown zone raises `ZoneInfoNotFoundError`; it is not translated. |
| `wordle_refresh_loop` | Daily pre-warm: sleep to the configured hour, open a session, `ensure_today`, log failures. | session factory, source, keyword `timezone`, `hour` -> never returns normally | `CancelledError` re-raises. A `WordleValidationError` raised by the sleep path (`seconds_until_hour`) is logged and the loop **returns**. Errors from `ensure_today` (`WordleServiceError` or `WordleValidationError`) are logged and the loop continues to the next day. Any other exception logs "wordle refresh loop died" and re-raises ("log the death where it happens"). |

## Invariants and gotchas

- The database row keyed by the primary key, not a process lock, serializes the
  fetch: two API processes, two tabs and the refresh loop all go through the same
  claim row.
- `RETRY_BUDGET_SECONDS` is derived from `MAX_FETCH_ATTEMPTS * FETCH_TIMEOUT_SECONDS
  + sum(BACKOFF_SECONDS)`; `CLAIM_LEASE_SECONDS` is about twice that, and
  `validate_claim_lease` runs at import time so the relationship cannot drift.
- A loser waits out the full lease (`CLAIM_WAIT_SECONDS`) before returning 503, so
  a slow-but-bounded winner is not reported as an outage.
- `_wait_for_answer` commits before sleeping but continues to use the same
  session; that is safe because each read re-selects with `populate_existing`.
- `_fetch_with_retries` catches bare `Exception` at the boundary on purpose
  (comment: injected test doubles can fail in other ways; treat any boundary
  failure as unavailable instead of propagating an internal 500).
- Words are canonicalised to uppercase by `normalize_guess`; stored `marks` are
  the `WordleMark` enum values as strings.
- `ensure_today` uses the puzzle's stored date (`_today` in `wordle_tools` parses
  `puzzle.puzzle_date`), not the wall clock, so a degraded fallback keeps the
  player on the stored puzzle for the whole request.
- The refresh loop is an optimisation, never the guarantee: "the DB remains the
  real guarantee". Disabling it only means the first request of the day pays for
  the fetch.
- The loop's `WordleValidationError` branch around the sleep protects against a
  raise from a patched `seconds_until_hour`; the real function raises
  `ZoneInfoNotFoundError`, and `Settings.validate_wordle_timezone` has already
  rejected an invalid zone when Wordle is enabled.

## Error mapping

`routes/wordle.py` converts `WordleServiceError.status` and `.code` into an
`HTTPException`; a disabled feature is 503 `WORDLE_DISABLED`; the process-local
`GuessRateLimiter` (30 guesses per 60 s per owner, `time.monotonic`) returns 429
`WORDLE_RATE_LIMITED`; invalid input is 422. The internal refresh endpoint
requires a matching `x-agent-secret`. The answer never appears in a response
while the game is in progress; logs carry codes and dates only.

## Tests

`tests/test_wordle_source.py` (one fetch under concurrency, cooldown, lease
versus retry budget, polling backoff, connection released across the sleep,
missing versus broken classification, no reclaim before the cooldown, a future
row ignored, degraded fallback only for not-published, a broken source never
serves stale, bounded total timeout), `tests/test_wordle_api.py` (answer secrecy,
idempotency, owner isolation, stats, invalid or unlisted words consume no
attempt, the answer is accepted when not in the list, six attempts, win, late
guess, concurrent tabs, same request id, reset), `tests/test_wordle_postgres.py`,
`tests/test_wordle_migrations.py`, `tests/test_wordle_lifecycle.py`,
`tests/test_select_tests.py`.
