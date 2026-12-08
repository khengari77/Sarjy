# Application composition, settings and startup diagnostics

This file documents the three modules that decide what the API *is* before it
serves anything: [`main.py`](../../../../apps/api/app/main.py), which validates
configuration, builds the engine and session factory, installs the middleware
stack, registers every route group and owns the lifespan tasks;
[`config.py`](../../../../apps/api/app/config.py), the single typed `Settings`
object whose validators refuse unsafe combinations at startup; and
[`db_diagnostic.py`](../../../../apps/api/app/db_diagnostic.py), an optional
one-off probe that times the pooler against a direct database connection.

---

## `apps/api/app/main.py` — composition root

### Purpose

Builds the one FastAPI application: it rejects invalid configuration before
allocating the engine, creates the async engine and the `AsyncSession` factory,
installs statement timing and three request gates, registers every route group,
and owns the lifespan that bootstraps SQLite, warms and keeps the PostgreSQL
pool, pre-warms Wordle and disposes every long-lived resource.

### Where it sits

Nothing imports `main` inside the application; the ASGI server imports
`create_app` as a factory, and the tests call it directly with injected
collaborators. It is the only place that imports the route registration
functions, and it passes the dependencies returned by `build_dependencies` to
them. No database tables are read directly here, except `session_gate` during
the SQLite bootstrap.

### Walkthrough

`create_app` runs in this order:

1. `config = settings or Settings()` and `now = clock or (lambda: datetime.now(UTC))`.
2. One configuration refusal fires **before** the engine is allocated:
   `development_protected` without `web_service_secret` raises
   `ValueError("WEB_SERVICE_SECRET_REQUIRED")`. The code comment
   states the reason: a failed `create_app` must never leave a connection pool
   behind.
3. `catalog = voice_catalog or DeepgramVoices()` and
   `source = wordle_source or HttpWordleSource(config.wordle_source_url)`.
4. `create_async_engine(config.database_url, **engine_options(...))`, then
   `install_statement_timing(engine.sync_engine)`. For SQLite only, a `connect`
   event runs `PRAGMA foreign_keys=ON` on every new DBAPI connection.
5. `sessions = async_sessionmaker(engine, expire_on_commit=False)` — one factory
   for the whole app, consumed by the `database` dependency and by background
   work.
6. `classifier = _jev_ui_classifier(config, sessions)`; `livekit_clients` starts
   as `None` and is assigned the real `LiveKitClients()` before voice routes are
   registered. The lifespan closure reads the variable at shutdown time, so it
   closes the real client.
7. `lifespan` is defined (below) and passed to `FastAPI(title="Sarjy API",
   lifespan=lifespan, ...)`. When `development_protected` is on, `docs_url`,
   `redoc_url` and `openapi_url` are all `None`, so the documentation endpoints
   are not served.
8. Middleware registration: `add_middleware(InternalTimingMiddleware)` first,
   then `app.middleware("http")` for the context notice (`_context_notice`), the account gate and the
   web-service gate. The context notice sits inside the account gate so the identity the gate stashes is
   visible to it. Starlette runs middleware in reverse registration order, so
   the web-service gate is outermost and timing is innermost; the code comment
   spells this out.
9. State and dependencies: `app.state.settings`, `app.state.ui_classifier`,
   `app.state.classification_store = ClassificationStore()`, then
   `build_dependencies(sessions, settings=config, clock=now)` returns
   `(database, identity, cleanup_user, owned)`.
10. `approved_voice_ids(config.approved_voice_ids, config.default_voice_id, catalog)` is
    computed once and passed to the action, system (`GET /v1/voices`), voice and
    worker registrations, so spoken commands, the Settings path, call start and
    the picker list share one set. An empty `APPROVED_VOICE_IDS` with the static
    `DeepgramVoices` catalogue approves every catalogue voice; the effective
    default is always in the set.
11. Route registration, in order: actions (which also sets
    `app.state.action_handlers = {}`), the four memory routers, system, voice,
    worker, context, exclusions, Wordle, then — only when its flag is on —
    the account routes. `LiveKitClients()` is created just before voice
    registration.
12. `embedder = embedding_adapter or OpenAIEmbedder(config.openai_api_key)`; the
    local `semantic_search` wraps `MemoryService.search_memories`, mapping
    `DAILY_BUDGET_EXHAUSTED` to 429 and any other `ValueError` to 422.
13. `build_context_action_handlers(secret=config.context_proposal_secret or
    config.agent_service_secret, search=semantic_search)` is merged into
    `app.state.action_handlers`. Since the public `/v1/actions` route was removed
    (3 Dec) nothing in the app dispatches these context actions; the dispatcher
    tests still drive them directly.

### Lifespan

Startup, in order:

1. `refresh_task = _wordle_refresh_task(config, sessions, source)` — created
   before the `try`, so shutdown always has the handle.
2. SQLite: `Base.metadata.create_all` inside one `engine.begin()`, then insert
   `SessionGate(id=1, marker=1)` if the row is absent. The comment calls this
   "local bootstrap only; production uses Alembic before application startup".
3. Anything else: `await _warm_pool(engine)`, start
   `_pool_keepalive_task(config, engine)` and `diagnostic_task(engine)`.
4. Either database: `latency_watch = _latency_watch_task(config, sessions)`.
5. `yield` to serve requests.

Shutdown (`finally`): `_stop_refresh_task(diagnostic)`,
`_stop_refresh_task(latency_watch)` and then
`_shutdown(refresh_task, engine, classifier, keepalive_task, livekit_clients)`,
which stops both tasks and closes the classifier, the LiveKit clients, the
weather client and finally the engine.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_wordle_refresh_task` | Starts the optional daily Wordle pre-warm task. | `Settings`, session factory, source -> `asyncio.Task` or `None` | Returns `None` unless `wordle_enabled` and `wordle_refresh_hour is not None`. |
| `_latency_watch_task` | Starts the daily latency drift check ([latency-watch.md](latency-watch.md)). | `Settings`, session factory -> `asyncio.Task` or `None` | Returns `None` unless `latency_watch_enabled`. |
| `_stop_refresh_task` | Cancels and awaits one background task under a 5 s bound. | task or `None` -> `None` | No-op for `None`. Swallows `CancelledError` and `TimeoutError`; logs and swallows any other exception ("a failed refresh task must not block shutdown"). |
| `_shutdown` | Stops both background tasks and closes every long-lived resource in nested `finally` blocks. | refresh task, engine, classifier, keep-alive task, LiveKit clients -> `None` | Order: refresh, keep-alive, classifier `aclose`, LiveKit `aclose`, `close_weather_client`, `engine.dispose`. The engine is always disposed. |
| `_route_path` | Returns the router-relative path by stripping an ASGI `root_path`. | scope -> `str` | Middleware sees `root_path + path` while routing matches the relative path; without this a `--root-path` deployment would skip both gates. Returns `"/"` when stripping leaves nothing. |
| `InternalTimingMiddleware` | ASGI middleware that adds timing headers to `/internal/*` responses. | app -> instance | Non-HTTP and non-`/internal/` requests pass straight through. |
| `InternalTimingMiddleware.__call__` | Sets a `StatementTiming` for the request, appends `x-server-ms`, `x-db-ms` and `x-db-statements` at `http.response.start`, resets the context token in `finally`. | ASGI triple -> `None` | Headers are integer milliseconds (server and DB) and a statement count; the DB figure is truncated, not rounded. |
| `_account_gate` | Returns the HTTP middleware that requires an account session. | `Settings`, session factory, clock -> middleware | "Deny by default: a route added without its own dependency is still closed." Skips when account access is off, outside `/v1/`, or for `ACCOUNT_PUBLIC_PATHS`. `AccountSessionRequired` → 401 `ACCOUNT_SESSION_REQUIRED`; any other exception → 503 `ACCOUNT_SERVICE_UNAVAILABLE`. On success stores the `Identity` on `request.state._account_identity` so the dependency does not query twice. |
| `_web_service_gate` | Returns the outermost `/v1/` gate that requires the proxy secret. | `Settings` -> middleware | Only when `development_protected` and the path starts with `/v1/`; compares `x-web-service-secret` with `secret_matches` (constant-time) and returns 401 `WEB_AUTH_REQUIRED` on mismatch. `/internal/` and `/healthz` are outside it. |
| `_context_notice` | Returns the HTTP middleware that, after a successful app request that can change what a prompt is built from (`changes_context`), tells the owner's live calls in the background (#264). | `Settings`, session factory, LiveKit client factory, `NoticeTasks` -> middleware | Skipped when LiveKit is not configured; the owner is the stashed account identity or, in demo mode, the demo cookie's identity. Never delays or fails the response. |
| `_notify_live_calls` | Finds the owner's live rooms and sends the notice. | session factory, owner id or `None`, demo token, client factory -> `None` | Every failure only logs. |
| `_jev_ui_classifier` | Builds the in-process Jev UI-command classifier. | `Settings`, session factory -> `JevUiClient` or `None` | `None` when `jev_commands_enabled` is false or `jev_api_key` is blank after `strip()`. The reserve callback calls `reserve_jev_request(sessions, limit=config.jev_daily_requests)`. |
| `engine_options` | Engine keyword arguments chosen by URL scheme. | url `str` -> `dict` | SQLite -> `{}`; otherwise `{"pool_recycle": 240, "pool_size": 5, "pool_use_lifo": True}`. The comment requires the session-mode pooler (its client limit respects pool size 5 plus the default 10 overflow), recycles before the pooler or network drops an idle connection, and uses LIFO so idle connections are the first to age out. |
| `_warm_pool` | Opens three connections concurrently and runs `SELECT 1` on each. | engine, `log_level` -> `None` | The whole warm-up is bounded by 3 s; a timeout or any failed outcome is logged at `log_level` and never raised — "best effort and bounded, never a reason to start late". |
| `_pool_keepalive_tick` | One keep-alive iteration. | engine -> `None` | Delegates to `_warm_pool` at `DEBUG`. |
| `_keep_pool_warm` | Sleeps, ticks, and repeats forever. | engine, interval (default 120 s) -> never returns | Catches and debug-logs any failure "so a keep-alive failure must never stop the loop". |
| `_pool_keepalive_task` | Starts the keep-alive loop for non-SQLite databases. | `Settings`, engine -> task or `None` | `None` for SQLite URLs. |
| `create_app` | Composition root described above. | optional `Settings` plus keyword-only `voice_catalog`, `embedding_adapter`, `clock`, `wordle_source`, `ui_classifier`, `credentials` -> `FastAPI` | Configuration failures raise before the engine exists; all collaborators are test seams. Registering the account router is conditional on its flag. |

### Module constants

`REFRESH_TASK_SHUTDOWN_TIMEOUT_SECONDS = 5`, `POOL_WARM_TIMEOUT_SECONDS = 3`,
(The pool size is the `DB_POOL_SIZE` setting, default 15, passed to `engine_options(url, pool_size=)`.) `POOL_KEEPALIVE_INTERVAL_SECONDS = 120`,
and `ACCOUNT_PUBLIC_PATHS` (`/v1/auth/sign-up`,
`/v1/auth/sign-in`, `/v1/auth/sign-out`, `/v1/auth/oauth/exchange`).

### Invariants and gotchas

- Configuration is checked before the engine exists: `create_app` refuses
  `development_protected` without a web-service secret so a hand-built or patched
  `Settings` cannot create an engine it should not. Pinned by
  `tests/test_resource_lifetimes.py::test_invalid_configuration_is_rejected_before_engine_creation`.
- Middleware order is reverse-registration order; changing the registration
  order changes which gate sees a request first.
- The account gate's identity stash is what makes account mode one query per
  request rather than two; a route reached without the gate (a public path)
  still authorizes in the dependency.
- `_route_path` is the anti-bypass measure for `--root-path` deployments; the
  account gate uses it.
- The engine is disposed exactly once on every exit path; pinned by
  `tests/test_resource_lifetimes.py` (startup failure, normal shutdown,
  shutdown exception, shared lifespan).
- The Wordle refresh task and keep-alive task are cancelled, not merely
  abandoned: `_stop_refresh_task` awaits each with a 5 s bound.

### Tests

`tests/test_development_access.py`, `tests/test_resource_lifetimes.py`,
`tests/test_server_timing.py`, `tests/test_wordle_lifecycle.py`,
`tests/test_accounts.py`,
`tests/test_web_accounts.py`, `tests/test_worker_warm.py`,
`tests/test_intro_delivery.py`.

---

## `apps/api/app/config.py` — `Settings`

### Purpose

One Pydantic Settings object loaded from the environment (and `.env` if
present). It types every deployment knob and refuses unsafe combinations while
the object is built, so a broken configuration fails before the engine exists.

### Where it sits

Constructed by `create_app` when no settings are injected, or by the tests.
Imported by every route registration that needs a flag, by `dependencies.py` and
by services that accept a `Settings` argument (`session_cleanup`). Reads no
database and performs no network I/O.

### Fields

| Field | Type / default | Meaning |
|---|---|---|
| `database_url` | `str`, SQLite file URL | SQLAlchemy async URL; the scheme selects SQLite bootstrap or PostgreSQL pool options. |
| `cookie_secure` | `bool`, `False` | Marks the identity cookies `Secure`. |
| `development_protected` | `bool`, `False` | Turns on the `/v1/` web-service gate and hides the docs endpoints. |
| `web_service_secret` | `str`, `""` | Expected `x-web-service-secret` value. |
| `context_proposal_secret` | `str`, `""` | Secret for context proposals; falls back to `agent_service_secret` in `create_app`. |
| `demo_ttl_hours` | `int`, `24` | Lifetime of a demo identity. |
| `deepgram_api_key`, `deepseek_api_key`, `openai_api_key` | `str`, `""` | Provider keys; blank disables the dependent feature. |
| `deepseek_budget_enabled` | `bool`, `True` | Enables the durable DeepSeek reservation. |
| `deepseek_daily_micro_usd` | `int`, `250_000` | Daily ceiling on real DeepSeek spend, checked at turn start; also the limit for the title generator's reservation. |
| `deepseek_request_micro_usd` | `int`, `7_000` | Fixed estimate the title generator reserves per request; voice turns count real spend instead. |
| `deepgram_daily_characters` | `int`, `50_000`, `ge=1` | Shared daily Aura-2 character reservation (an application guard, not a provider quota). |
| `jev_api_key`, `jev_commands_enabled`, `jev_daily_requests` | `str ""`, `bool True`, `int 2000` (`ge=1`) | Jev UI-command classifier; blank key or false flag disables it. |
| `temporary_memory_producer_enabled`, `memory_observer_enabled`, `memory_producer_daily_units` | `bool False`, `bool False`, `int` (`ge=1`) | Automatic conversation-scoped facts after a reply and the background Jev observer for Automatic mode. |
| `latency_watch_enabled` | `bool`, `False` | Daily latency drift check at 04:00 UTC ([latency-watch.md](latency-watch.md)); off starts no task and reads nothing. |
| `approved_voice_ids` | `str`, `""` | Comma-separated allow-list; empty approves the whole static Aura-2 catalogue. |
| `default_voice_id` | `str`, `""`, pattern `^$\|^[A-Za-z0-9_-]{1,100}$` | Fallback voice for call admission. |
| `livekit_url`, `livekit_api_key`, `livekit_api_secret` | `str`, `""` | LiveKit control-plane credentials for dispatch and room cleanup. |
| `livekit_agent_name` | `str`, `sarjy` | Worker name the API dispatches to. |
| `agent_service_secret` | `str`, `""` | Shared secret for `/internal/agent/*`. |
| `account_access_enabled` | `bool`, `False` | Account mode. |
| `supabase_url`, `supabase_publishable_key` | `str`, `""` | Supabase Auth endpoint and publishable key. |
| `wordle_enabled` | `bool`, `False` | Daily Wordle kill switch. |
| `wordle_source_url` | `str` with a `{date}` placeholder | Puzzle JSON source. |
| `wordle_timezone` | `str`, `America/New_York` | The *publisher's* publication schedule, not the player's zone. |
| `wordle_refresh_hour` | `int \| None`, `None`, `0..23` | Optional daily pre-warm hour in `wordle_timezone`. |

`model_config = SettingsConfigDict(env_file=".env", extra="ignore")`.

### Validators

| Symbol | Behaviour | Failure |
|---|---|---|
| `Settings.validate_approved_voice_ids` | Runs `parse_voice_ids(value)` on the configured allow-list. | Raises `ValueError("VOICE_IDS_INVALID")` from the domain parser. Comment: "Fail at startup rather than admitting a malformed allow-list later." |
| `Settings.default_deepgram_voice` | Replaces a `default_voice_id` that is not an Aura-2 voice with `DEFAULT_DEEPGRAM_VOICE_ID`; an empty value is replaced silently, a non-empty one logs a warning first. | Never raises. The comment: Aura-2 is the only TTS, so its model string is the only valid default. |
| `Settings.validate_wordle_timezone` | When Wordle is enabled, resolves `wordle_timezone` with `ZoneInfo`. | `ValueError("WORDLE_TIMEZONE_INVALID")`. Returns immediately when the feature is off, so a disabled feature or an empty compose interpolation cannot block boot. |
| `Settings.validate_deepseek_budget` | When the budget is enabled, requires `DEEPSEEK_MINIMUM_REQUEST_MICRO_USD <= deepseek_request_micro_usd <= deepseek_daily_micro_usd`. | `ValueError("DEEPSEEK_BUDGET_CONFIGURATION_INVALID")`. |
| `Settings.validate_account_access` | When account access is on: requires secure cookies, API protection (`development_protected` and a secret), an `https://` Supabase URL and a publishable key with the `sb_publishable_` prefix. | `ACCOUNT_ACCESS_REQUIRES_SECURE_COOKIES`, `ACCOUNT_ACCESS_REQUIRES_API_PROTECTION`, `ACCOUNT_ACCESS_REQUIRES_SUPABASE`, `ACCOUNT_ACCESS_REQUIRES_PUBLISHABLE_KEY`. The prefix check is explicitly there to refuse secret keys and legacy JWT keys, "which may carry the service role". |

`Settings` is the class; the validators above are field and model validators
that run during model construction, in definition order.

### Invariants and gotchas

- Account mode needs secure cookies, API protection and Supabase settings, and this
  is enforced here, not in the gates. `Settings` does not itself refuse
  `development_protected` without account access; the web app does that at boot.
- Validators run for every `Settings()` call, including tests and scripts, so a
  malformed allow-list or budget ratio fails everywhere the object is built.
- The Wordle timezone check is skipped entirely when the feature is off, so an
  invalid zone in the environment is harmless until someone enables Wordle.
- Validation order means `default_deepgram_voice` may rewrite `default_voice_id`
  before the access-mode validators run; the access validators do not read it.

### Tests

`tests/test_voices.py`, `tests/test_wordle_lifecycle.py`,
`tests/test_accounts.py`, `tests/test_web_accounts.py`,
`tests/test_deepseek_budget.py`,
`tests/test_development_access.py`.

---

## `apps/api/app/db_diagnostic.py` — optional latency probe

### Purpose

Times a fresh connection and ten `SELECT 1` round trips against the pooler URL,
then the direct URL, then the pooler again, so pooler latency can be separated
from direct-database latency and a warm-up effect becomes visible.

### Where it sits

Started from the `main.py` lifespan (`diagnostic_task(engine)`) only for
non-SQLite databases when `DIAG_DIRECT_DATABASE_URL` is set. It reads no tables,
uses its own throw-away `NullPool` AUTOCOMMIT engines rather than the app engine,
and writes only to the `sarjy.db_diag` logger.

### Symbol table

| Symbol | Behaviour | Inputs -> outputs | Invariants / errors / side effects |
|---|---|---|---|
| `_summary` | Sorts the samples and renders `p50=… min=… max=…` with one decimal. | `list[float]` -> `str` | Requires a non-empty list; `statistics.median` and indexing would fail otherwise. |
| `measure` | Creates a `NullPool` AUTOCOMMIT engine, times `connect()` under a 15 s `asyncio.timeout`, then times ten `select 1` executions, logs `connect_ms` and the `select1_ms` summary, and always disposes the engine. | label, url -> `None` | On any exception logs only `type(exc).__name__`; the comment says the message "can carry the host". Pinned by `tests/test_db_diagnostic.py` (no path, host or password in logs). |
| `run_diagnostic` | Runs `measure("pooler")`, `measure("direct")`, `measure("pooler_again")`. | pooler url, direct url -> `None` | Order is deliberate: the second pooler run shows a warm-up effect. |
| `diagnostic_task` | Returns a task for `run_diagnostic` or `None`. | engine, environ -> `asyncio.Task` or `None` | `None` when the variable is missing/blank, when the engine backend is SQLite, or when the value fails `make_url` (logs "skipped"). The pooler URL is rendered with `hide_password=False` only to hand it to `measure`; it is never logged. |

Constants: `DIRECT_URL_VARIABLE = "DIAG_DIRECT_DATABASE_URL"`, `SELECTS = 10`,
`CONNECT_TIMEOUT_SECONDS = 15`; `logger = timing_logger("sarjy.db_diag")`, a
dedicated INFO logger because uvicorn leaves ordinary app loggers at WARNING.

### Invariants and gotchas

- The probe never touches the app engine or pool, so it cannot warm or drain the
  pool whose latency it is trying to observe.
- Nothing secret is logged: failures print the exception class only, and the URL
  string exists only in memory for the duration of a measurement.
- The task is a plain `asyncio.create_task`; `main._shutdown` stops it through
  `_stop_refresh_task` on the same 5 s bound as the other background tasks.

### Tests

`tests/test_db_diagnostic.py` (off without the variable, off for SQLite, a
non-URL value is skipped, timings logged with nothing secret, failure logs only
the class, pooler → direct → pooler order).

## `apps/api/app/services/context_notice.py` — live-call context notices

### Purpose

The voice worker may start the model from a context it predicts from the previous turn (#264). An app request that
changes what a prompt is built from, such as a memory hidden, deleted or edited in the app or a setting changed
there, would not be in that prediction. After such a request succeeds, `_context_notice` sends a `sarjy.context` data
message into each of the owner's live calls, and the worker predicts nothing for the next turn.

### Symbols

| Symbol | Behaviour |
|---|---|
| `CONTEXT_TOPIC`, `NOTICE` | `sarjy.context`; the payload `{"type": "context_changed"}`. |
| `changes_context` | True for a `POST`/`PUT`/`PATCH`/`DELETE` with status below 400 under `/v1/changes/`, `/v1/conversations/`, `/v1/memories/`, `/v1/settings/` or `/v1/wordle/`, except the read-only `/v1/memories/search`. |
| `live_rooms` | The owner's voice-session room names for which `call_is_live` holds now. |
| `send_notices` | One reliable `SendDataRequest` per room through the shared `LiveKitClients` client; a failed send only logs. |
| `NoticeTasks` | Holds running notice tasks; the lifespan drains them before the LiveKit clients close. |

### Invariants

- Off the request path: the response is returned first; notices run as tasks.
- Server-sent only. The worker accepts this topic only from a packet with no participant, which only a server SDK
  can send.
- Conservative by design: a request that changed nothing relevant only costs the next turn its prediction.

### Tests

`tests/test_context_notice.py`: which requests count, only the owner's live call is told, expired or ended calls
and an unconfigured LiveKit send nothing, a failed notice never fails the request.
