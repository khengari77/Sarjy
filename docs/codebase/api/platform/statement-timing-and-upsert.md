# Statement timing and the upsert boundary

Two small infrastructure modules. [`timing.py`](../../../../apps/api/app/infrastructure/timing.py)
measures how long each SQL statement spends on the wire during an `/internal/*`
request and logs the slow ones, so a pause can be attributed to the database or
the pooler rather than to application work. [`upsert.py`](../../../../apps/api/app/infrastructure/upsert.py)
keeps every `INSERT … ON CONFLICT` in one dialect-aware place, so services work
unchanged on SQLite and PostgreSQL and a counter increment is atomic. Both sit
under every write the API makes; `timing.py` is explicitly HOT because the voice
worker calls `/internal/*` on every turn and tool request.

---

## `apps/api/app/infrastructure/timing.py` — statement timing (HOT)

### Purpose

Accumulates per-request database time in a `ContextVar` and emits a log line for
each slow statement, or for every statement when an environment flag is on. The
accumulator feeds the `x-db-ms` and `x-db-statements` response headers that
`InternalTimingMiddleware` adds to worker responses.

### Where it sits

`install_statement_timing(engine.sync_engine)` is called once by
`main.create_app` right after the engine is created. `InternalTimingMiddleware`
in [`main.py`](composition-and-lifecycle.md) sets and resets
`current_statement_timing` around each `/internal/*` request. The same
`timing_logger` helper produces the `sarjy.db_diag` logger used by
[`db_diagnostic.py`](composition-and-lifecycle.md) and the `sarjy.voice` logger
in `routes/voice.py`. No tables.

### How a request is timed

```mermaid
sequenceDiagram
    participant W as voice worker
    participant M as InternalTimingMiddleware
    participant R as /internal route
    participant E as SQLAlchemy engine
    participant X as statement listeners
    participant L as sarjy.statements logger
    W->>M: POST /internal/agent/...
    M->>M: started = perf_counter(); timing = StatementTiming()
    M->>M: token = current_statement_timing.set(timing)
    M->>R: app(scope, receive, send_with_timing)
    R->>E: session.execute(statement)
    E->>X: before_cursor_execute
    X->>X: context._sarjy_timing_started = perf_counter() (only when timing is active)
    E->>X: after_cursor_execute
    X->>X: elapsed = (now - started) * 1000; timing.ms += elapsed; timing.count += 1
    alt elapsed >= 250 ms
        X->>L: WARNING statement N: ... ms SQL
    else SARJY_LOG_STATEMENTS == "1"
        X->>L: INFO statement N: ... ms SQL
    end
    E-->>R: result rows
    R-->>M: http.response.start
    M->>M: append x-server-ms, x-db-ms, x-db-statements
    M-->>W: response
    M->>M: finally current_statement_timing.reset(token)
```

Only `/internal/*` responses carry the headers. A `/v1/` request passes through
the middleware untouched, and because no timing object is active, the listeners
record nothing (they check the `ContextVar` before touching the execution
context).

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `timing_logger` | Returns a dedicated INFO logger with its own `StreamHandler`, formatter `%(levelname)s {name} %(message)s`, `propagate=False`. | logger name -> `logging.Logger` | A handler is added only when the logger has none, so repeated calls are safe. The docstring explains why a dedicated logger is needed: "uvicorn leaves app loggers at WARNING and prints only the message". |
| `StatementTiming` | Mutable per-request accumulator (`ms: float = 0.0`, `count: int = 0`). | — | One instance per request; `install_statement_timing` mutates it in place from the engine's event thread. |
| `current_statement_timing` | `ContextVar[StatementTiming \| None]` with `default=None`. | — | Set by the middleware (or directly by tests); reset in the middleware's `finally`. |
| `install_statement_timing` | Registers `before_cursor_execute` and `after_cursor_execute` listeners on the given `Engine`. | engine -> `None` | Called once per process on the sync engine behind the async engine. Safe to call only before traffic. |
| `before_cursor_execute` (nested) | Records `time.perf_counter()` on the execution context. | connection, cursor, statement, parameters, context, executemany -> `None` | Does nothing when no timing object is active, so non-internal traffic allocates nothing. |
| `after_cursor_execute` (nested) | Computes the elapsed milliseconds, adds it to the accumulator, increments the count, and logs. | same arguments -> `None` | Returns when either the timing object or the start mark is missing. Logged at WARNING when `elapsed >= SLOW_STATEMENT_MS` (250.0), at INFO when `SARJY_LOG_STATEMENTS == "1"`. Message: `statement %d: %.1f ms %s` with the SQL whitespace-collapsed and truncated to 120 characters. SQL text only, never parameters. |

Module values: `logger = timing_logger("sarjy.statements")` and
`SLOW_STATEMENT_MS = 250.0`. The code comment behind the threshold: "A statement
this slow is a network or pooler stall: Postgres itself executes ours in about a
millisecond."

### Invariants and gotchas

- Slow statements are always logged; the environment flag only widens logging to
  every statement. The WARNING path is pinned by
  `tests/test_server_timing.py::test_slow_statements_are_always_logged`; the
  opt-in INFO path is pinned by
  `tests/test_turn_start_statements.py::test_statement_log_is_opt_in`.
- Timing is accumulated, not measured per request twice: the same
  `StatementTiming` object is mutated by every listener call and read once when
  the response starts, so `x-db-ms` is a truncated total and
  `x-db-statements` the number of executions.
- Statements executed outside an `/internal/*` request (the `/v1/` surface,
  background tasks, lifespan bootstrap) are never counted; the listeners are
  installed globally but inert.
- The logged SQL has whitespace collapsed and is cut to 120 characters, and
  parameters are never included, so the log line cannot leak a stored value.
- `context._sarjy_timing_started` is an attribute on SQLAlchemy's execution
  context; the code uses `getattr(..., None)` so a context that never saw the
  "before" event cannot raise.

### Tests

`tests/test_server_timing.py` (headers on `/internal/`, no headers on `/v1/`,
slow statement always logged with collapsed whitespace),
`tests/test_turn_start_statements.py`, `tests/test_early_classification.py`,
`tests/test_voices.py` (the voice timing logger), `tests/test_db_diagnostic.py`
(the shared `timing_logger`).

---

## `apps/api/app/infrastructure/upsert.py` — dialect-aware `INSERT … ON CONFLICT`

### Purpose

Keeps every conditional insert in one place so services can express "insert once"
and "increment but never past a limit" without dialect imports. Each helper
compiles to a single statement, so concurrent writers cannot lose an increment.

### Where it sits

Used by `accounts.py`, `reviewer_access.py`, `intro.py`, `wordle.py`, the turn
and tool routes, budget reservations and several memory services. It has no
tables of its own; it writes whatever model it is given. Callers must be inside a
transaction that they commit.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_insert_for` | Chooses `sqlalchemy.dialects.sqlite.insert` or `sqlalchemy.dialects.postgresql.insert` from `db.bind.dialect.name`. | session -> dialect `insert` callable | Any other dialect raises `ValueError("Unsupported upsert database: …")`. The imports are inside the branches, so the dialect modules load only where needed. |
| `insert_ignore` | Executes `INSERT … ON CONFLICT DO NOTHING`, optionally on named index elements, and returns the execution result. | session, model, values dict, keyword `index_elements` -> `CursorResult` | The caller inspects `.rowcount` to learn whether it inserted (`1`) or a conflicting row existed (`0`). Does not commit. |
| `insert_or_increment` | Inserts a row, or adds `amount` to `column` only while `column <= limit - amount`, returning the new value. | session, model, values, keyword `index_elements`, `column`, `amount`, `limit` -> new value or `None` | Returns `None` without touching the database when `amount <= 0` or `amount > limit`: it refuses bad arithmetic itself "rather than trusting callers". The insert and the conditional increment are one statement, so a concurrent writer can neither lose an increment nor exceed the limit on the conflict path. Uses `RETURNING`, so it requires a backend that supports it (SQLite 3.35+ and PostgreSQL both do). |

### Invariants and gotchas

- A brand-new row has no existing total to compare, so the `WHERE` bound applies
  only to the conflict path; callers must pre-check the initial value against the
  limit. Both the account and reviewer services do this by construction (their
  limits are positive and their first increment is `1`).
- `None` means "refused", not "error": the caller is expected to translate it into
  its own coded exception.
- `tests/test_architecture.py::test_dialect_specific_imports_live_in_infrastructure`
  fails if any module outside `app/infrastructure` imports `sqlalchemy.dialects`,
  which is what keeps this the only dialect-aware place.
- `insert_ignore` with `index_elements` names the conflict target explicitly;
  without it, any conflict is ignored. Callers that own an idempotency key pass
  the key's columns so an unrelated constraint violation still surfaces as an
  `IntegrityError`.

### Tests

`tests/test_accounts.py`, `tests/test_reviewer_access.py`,
`tests/test_wordle_source.py` (claim insert race), `tests/test_wordle_api.py`
(idempotent guesses), `tests/test_intro_delivery.py`,
`tests/test_budget_transactions.py`, `tests/test_architecture.py`.
