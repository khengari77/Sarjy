# Domain runtime: restatement, upsert and statement timing

This file covers three small helpers that sit on the turn path and the write
path: the forgotten-fact filter, the dialect-aware upsert boundary, and the
request-scoped SQL statement timer.

## Where these modules sit

| Module | Callers | Hot path | Tables |
|---|---|---|---|
| [`apps/api/app/domain/restatement.py`](../../../../apps/api/app/domain/restatement.py) | `services/context_assembly.py`, `services/turn_context_receipt.py` | Turn start when a conversation has forgotten facts | none |
| [`apps/api/app/infrastructure/upsert.py`](../../../../apps/api/app/infrastructure/upsert.py) | `services/accounts.py`, `services/reviewer_access.py`, `services/memory.py`, `services/memory_capture.py`, `services/tool_operations.py`, `services/intro.py`, `services/wordle.py`, `services/budget.py`, `services/actions.py`, `routes/worker.py` | On every durable claim, reservation and first-row write | the caller's table |
| [`apps/api/app/infrastructure/timing.py`](../../../../apps/api/app/infrastructure/timing.py) | `main.py`, `services/command_classification.py`, `routes/voice.py`, `db_diagnostic.py`, tests | Each internal worker request | none |

## restatement.py — forgotten-fact leak detection

**Purpose.** Given history turns and the facts the user asked to forget, returns
the ids of turns that restate those facts. Hiding a memory removes the stored
row, but the same words can remain in earlier history or in Sarjy's own
confirmation line; this filter keeps them out of the model.

**Walkthrough.** `services/context_assembly.py` passes the turns it is about to
compile and the forgotten fact texts to `restating_turn_ids`. For each fact,
that function keeps only facts with distinctive `content_tokens`, records
`strong_tokens` for weighting, and then blocks a turn when the weighted overlap
reaches `min(fact weight, MATCH_TOKENS)`. `_weight` gives 2 to a strong token
or any digit and 1 to every other token. `services/turn_context_receipt.py`
uses the same results for the read-only receipt view.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `content_tokens` | Distinctive words of a text | `str -> frozenset[str]` | Case-folded; token regex `[0-9a-z؀-ۿ]+` (Arabic included); drops stopwords and one-character words; keeps digits of any length; `lru_cache(4096)` |
| `strong_tokens` | Tokens that carry a fact alone | `str -> frozenset[str]` | Numbers, acronyms and capitalised words that do not start a sentence; read from the original case; `lru_cache(4096)` |
| `_weight` | Weighted overlap | `(tokens, strong) -> int` | 2 for a strong token or digit, otherwise 1 |
| `restating_turn_ids` | Ids of turns that restate any fact | `(turns, facts) -> frozenset[str]` | Blocks when `weight(intersection) >= min(weight(fact), MATCH_TOKENS)`; a fact with no distinctive tokens matches nothing |

**Constants.** `MATCH_TOKENS` is 2, `STRONG_WEIGHT` is 2 and
`MIN_TOKEN_CHARS` is 2. `_STOPWORDS` includes English function words and a
small Arabic set so two function words alone do not match unrelated turns.

**Invariants and gotchas.** The docstring is explicit that the rule errs
towards blocking and applies only inside a conversation where a forget was
requested. It lists the known misses: a lowercase value shared alone, a name
that opens the fact's sentence, spelling variants, and `NYC` versus
`New York`. The stopword list is deliberately small because the overlap
threshold does the work.

**Tests.** `tests/test_restatement.py` (threshold, proper nouns, numbers,
Arabic, property tests) and `tests/test_forget_leak.py` (end-to-end hiding,
unhiding, exclusions and permanent delete).

## upsert.py — dialect-aware `INSERT ... ON CONFLICT`

**Purpose.** Provides one boundary for an insert that ignores a conflict or
increments a bounded counter, hiding the SQLite versus PostgreSQL dialect
import. Callers pass an `AsyncSession`; the helper chooses the dialect from its
bind.

**Walkthrough.** `_insert_for` reads `db.bind.dialect.name` and imports the
matching dialect `insert` inside the function; any other dialect raises
`ValueError("Unsupported upsert database: ...")`. `insert_ignore` builds
`.on_conflict_do_nothing()` and optionally names the conflict columns.
`insert_or_increment` refuses an amount that is non-positive or larger than the
limit, then builds one `.on_conflict_do_update()` with
`column = column + amount WHERE column <= limit - amount` and `.returning()`;
the returned scalar is the new total or `None` when the update was refused.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `_insert_for` | Import the dialect `insert` for the session's bind | `AsyncSession -> insert` | Only `sqlite` and `postgresql`; other dialects raise `ValueError`; the function-local import loads only the dialect module the bind needs |
| `insert_ignore` | Insert one row and ignore a conflict | `(db, model, values, index_elements=None) -> Result` | `on_conflict_do_nothing()`; optional `index_elements` |
| `insert_for` | Public wrapper over `_insert_for` | `AsyncSession -> insert` | For a caller that builds its own `ON CONFLICT` clause; `services/usage.charge` uses it |
| `insert_or_increment` | Insert a row or add to a column within a limit | `(db, model, values, index_elements, column, amount, limit) -> int \| None` | Refuses `amount <= 0` or `amount > limit`; the insert and conditional increment are one statement, so a concurrent writer cannot lose an increment or exceed the limit on the conflict path |

**Invariants.** A brand-new row has no existing total to compare, so the
explicit amount bounds are part of the contract rather than a caller
convention.

**Tests.** `tests/test_architecture.py` (dialect import rule),
`tests/test_budget_transactions.py`, `tests/test_memory_claims.py`,
`tests/test_accounts.py` (`test_concurrent_first_sign_ins_share_one_account`),
`tests/test_wordle_source.py` (concurrent claim) and
`tests/test_tool_operations.py`.

## timing.py — request-scoped statement timing

**Purpose.** Measures the SQL statements of one internal request and logs slow
ones without their parameters. The accumulated milliseconds and count feed the
internal route headers.

**Walkthrough.** `main.py` calls `install_statement_timing` on the sync engine
at app creation and wraps `/internal/` requests in `InternalTimingMiddleware`,
which creates a `StatementTiming`, stores it in `current_statement_timing` and
emits `x-server-ms`, `x-db-ms` and `x-db-statements`. The SQLAlchemy
`before_cursor_execute` listener stores `time.perf_counter()` on the execution
context; `after_cursor_execute` adds the elapsed milliseconds and count to the
current `StatementTiming`, and logs the collapsed SQL text when the statement
is slow or when `SARJY_LOG_STATEMENTS=1`. `services/command_classification.py`
copies the context and clears the timer before a background classification task
so its budget writes do not count toward the request that started it.
`timing_logger` is also used by `routes/voice.py` and `db_diagnostic.py` for
their own loggers.

**Symbols.**

| Symbol | What it does | Inputs -> outputs | Invariants, errors, side effects |
|---|---|---|---|
| `timing_logger` | Logger with a dedicated INFO handler | `str -> logging.Logger` | Adds a handler only when none exists; sets `propagate = False` and level INFO |
| `StatementTiming` | Mutable accumulator | `ms`, `count` | Lives in a `ContextVar`; no locking because one request owns one instance |
| `install_statement_timing` | Register the cursor listeners | `Engine -> None` | Stores `_sarjy_timing_started` on the execution context; SQL text is collapsed to one line and truncated to 120 characters, never parameters |

**Constants.** `logger` is named `sarjy.statements`; `SLOW_STATEMENT_MS` is
`250.0`; `current_statement_timing` is a `ContextVar[StatementTiming | None]`
with default `None`.

**Invariants and gotchas.** Only statements executed while a timer is set are
measured, which is why the public routes carry no timing headers. Slow
statements are always logged at WARNING; the environment flag only raises the
level of ordinary statements to INFO. The listener never logs bind parameters.

**Tests.** `tests/test_server_timing.py` (headers on internal routes, none on
public routes, slow statements logged), `tests/test_turn_start_statements.py`,
`tests/test_early_classification.py` and `tests/test_architecture.py`.

## Tests for this file

`tests/test_restatement.py`, `tests/test_forget_leak.py`,
`tests/test_budget_transactions.py`, `tests/test_memory_claims.py`,
`tests/test_accounts.py`, `tests/test_wordle_source.py`,
`tests/test_tool_operations.py`, `tests/test_server_timing.py`,
`tests/test_turn_start_statements.py`, `tests/test_early_classification.py`.
