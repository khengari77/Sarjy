# API platform: composition, admission, schema and shared infrastructure

This area is the part of the API that every other part stands on. It owns the
FastAPI application object and its lifespan, the typed `Settings` object, the
three request gates and the four request dependencies, the SQLAlchemy schema
(`Base` and every ORM model), the per-request session factory, the dialect-aware
upsert helpers, the statement-timing instrumentation, and the platform services
those gates and routes call: accounts and their credential provider, reviewer
invitations, owner-scoped reads, fenced leases, voice-session room cleanup, the
introduction acknowledgement, the voice catalogue, conversation titles, the
weather tool and Wordle. Route handlers, the voice worker and the domain rules
they enforce are documented in their own areas; this area explains how a request
is admitted, how it gets a session and an owner, and what the durable schema
guarantees.

## Hot-path verdict

"HOT" here means the code runs on the path to the first audio of a voice turn,
or on every request.

| Module | HOT? | Why |
|---|---|---|
| [`infrastructure/database.py`](../../../../apps/api/app/infrastructure/database.py) | Yes | Defines `Base` and every ORM class the session factory hands back. Every turn, tool and session write maps to one of these tables. |
| [`infrastructure/timing.py`](../../../../apps/api/app/infrastructure/timing.py) | Yes | Installed on the engine at startup; `InternalTimingMiddleware` activates its `ContextVar` on every `/internal/*` call, i.e. every worker turn and tool request. |
| [`infrastructure/upsert.py`](../../../../apps/api/app/infrastructure/upsert.py) | Yes (shared) | `insert_ignore` backs turn, tool, memory, action and platform writes; `insert_or_increment` backs the durable budget reservation. |
| [`dependencies.py`](../../../../apps/api/app/dependencies.py) | Yes | The `database` dependency opens the request session and `identity` resolves the owner on every `/v1` request; `owned` runs before conversation-scoped work. |
| [`services/authorization.py`](../../../../apps/api/app/services/authorization.py) | Yes | `owned_conversation` gates conversation-scoped reads, including turn start. |
| [`main.py`](../../../../apps/api/app/main.py) | App start, per request for its middleware | Composition, middleware registration and lifespan tasks; the middleware it installs runs per request. |
| [`config.py`](../../../../apps/api/app/config.py) | App start | `Settings` is validated once, before the engine exists. |
| [`services/accounts.py`](../../../../apps/api/app/services/accounts.py), [`services/account_auth.py`](../../../../apps/api/app/services/account_auth.py) | `/v1/auth/*` and the account gate | When account access is on, the gate authorizes the account cookie on every `/v1` request except `ACCOUNT_PUBLIC_PATHS` (`/v1/auth/sign-up`, `/v1/auth/sign-in`, `/v1/auth/sign-out`, `/v1/auth/oauth/exchange`). |
| [`services/reviewer_access.py`](../../../../apps/api/app/services/reviewer_access.py) | Reviewer gate | When reviewer access is on, the gate authorizes the reviewer cookie on every `/v1` request except `REVIEWER_PUBLIC_PATHS` (`/v1/reviewer/session`) and the end-session regex `^/v1/voice/sessions/[^/]+/end$`. |
| [`services/leases.py`](../../../../apps/api/app/services/leases.py) | Imported by the action dispatcher and memory capture | Supplies only timestamp helpers; the fenced writes themselves live in those services. |
| [`services/voices.py`](../../../../apps/api/app/services/voices.py) | Every call start | Call admission resolves, approves and catalog-checks the voice; the catalogue itself is static. |
| [`services/weather.py`](../../../../apps/api/app/services/weather.py) | Weather tool path | Called by the weather tool route after the durable tool claim, and by `GET /v1/weather`. |
| [`services/wordle.py`](../../../../apps/api/app/services/wordle.py), [`services/wordle_tools.py`](../../../../apps/api/app/services/wordle_tools.py) | Wordle routes and tools | Not on an ordinary turn; on the Wordle tool path. |
| [`services/titles.py`](../../../../apps/api/app/services/titles.py) | No | Runs as a background task after the assistant turn is committed. |
| [`services/session_cleanup.py`](../../../../apps/api/app/services/session_cleanup.py) | No | End-call, failed dispatch and the reconcile script. |
| [`services/intro.py`](../../../../apps/api/app/services/intro.py) | No | One conditional write when the introduction completes. |
| [`db_diagnostic.py`](../../../../apps/api/app/db_diagnostic.py) | No | One-off startup probe, only when `DIAG_DIRECT_DATABASE_URL` is set. |

## Files in this area

| Source | Documented in | Role |
|---|---|---|
| [`apps/api/app/main.py`](../../../../apps/api/app/main.py) | [`composition-and-lifecycle.md`](composition-and-lifecycle.md) | Composition root: validation, engine, middleware gates, route registration, lifespan. |
| [`apps/api/app/config.py`](../../../../apps/api/app/config.py) | [`composition-and-lifecycle.md`](composition-and-lifecycle.md) | `Settings`: every knob's type, default and startup refusal. |
| [`apps/api/app/db_diagnostic.py`](../../../../apps/api/app/db_diagnostic.py) | [`composition-and-lifecycle.md`](composition-and-lifecycle.md) | Optional pooler-versus-direct latency probe. |
| [`apps/api/app/dependencies.py`](../../../../apps/api/app/dependencies.py) | [`request-identity-and-dependencies.md`](request-identity-and-dependencies.md) | The session, identity, cleanup-identity and ownership dependencies. |
| [`apps/api/app/services/accounts.py`](../../../../apps/api/app/services/accounts.py) | [`request-identity-and-dependencies.md`](request-identity-and-dependencies.md) | Durable accounts, revocable sessions, durable attempt windows. |
| [`apps/api/app/services/account_auth.py`](../../../../apps/api/app/services/account_auth.py) | [`request-identity-and-dependencies.md`](request-identity-and-dependencies.md) | Supabase Auth client: verify a credential, return a provider user id. |
| [`apps/api/app/services/reviewer_access.py`](../../../../apps/api/app/services/reviewer_access.py) | [`reviewer-access.md`](reviewer-access.md) | Invitation admission, reviewer authorization, limits and operator operations. |
| [`apps/api/app/services/authorization.py`](../../../../apps/api/app/services/authorization.py) | [`authorization-leases-and-cleanup.md`](authorization-leases-and-cleanup.md) | The single owner-scoped read boundary. |
| [`apps/api/app/services/leases.py`](../../../../apps/api/app/services/leases.py) | [`authorization-leases-and-cleanup.md`](authorization-leases-and-cleanup.md) | Fenced-lease expiry helpers. |
| [`apps/api/app/services/session_cleanup.py`](../../../../apps/api/app/services/session_cleanup.py) | [`authorization-leases-and-cleanup.md`](authorization-leases-and-cleanup.md) | Retryable LiveKit room deletion and batch reconciliation. |
| [`apps/api/app/services/intro.py`](../../../../apps/api/app/services/intro.py) | [`authorization-leases-and-cleanup.md`](authorization-leases-and-cleanup.md) | One-time introduction acknowledgement. |
| [`apps/api/app/services/onboarding.py`](../../../../apps/api/app/services/onboarding.py) | [`authorization-leases-and-cleanup.md`](authorization-leases-and-cleanup.md) | First-run checklist state. |
| [`apps/api/app/infrastructure/database.py`](../../../../apps/api/app/infrastructure/database.py) | [`database-schema.md`](database-schema.md) | `Base`, `now`, embedding type and every ORM model. |
| [`apps/api/app/infrastructure/timing.py`](../../../../apps/api/app/infrastructure/timing.py) | [`statement-timing-and-upsert.md`](statement-timing-and-upsert.md) | Per-request statement accumulator, SQLAlchemy listeners, slow-statement log. |
| [`apps/api/app/infrastructure/upsert.py`](../../../../apps/api/app/infrastructure/upsert.py) | [`statement-timing-and-upsert.md`](statement-timing-and-upsert.md) | Dialect-aware `INSERT … ON CONFLICT`. |
| [`apps/api/app/services/voices.py`](../../../../apps/api/app/services/voices.py) | [`voices-titles-and-weather.md`](voices-titles-and-weather.md) | Voice allow-list, resolution precedence, static Aura-2 catalogue. |
| [`apps/api/app/services/titles.py`](../../../../apps/api/app/services/titles.py) | [`voices-titles-and-weather.md`](voices-titles-and-weather.md) | Best-effort conversation titles behind a sentinel title. |
| [`apps/api/app/services/weather.py`](../../../../apps/api/app/services/weather.py) | [`voices-titles-and-weather.md`](voices-titles-and-weather.md) | Geocode cache plus validated Open-Meteo current weather. |
| [`apps/api/app/services/wordle.py`](../../../../apps/api/app/services/wordle.py) | [`wordle.md`](wordle.md) | Fetch-once puzzle storage, game services, stats and refresh loop. |
| [`apps/api/app/services/wordle_tools.py`](../../../../apps/api/app/services/wordle_tools.py) | [`wordle-tools.md`](wordle-tools.md) | Model-facing Wordle tools and their spoken lines. |
| [`apps/api/app/__init__.py`](../../../../apps/api/app/__init__.py), [`apps/api/app/infrastructure/__init__.py`](../../../../apps/api/app/infrastructure/__init__.py) | this file | Empty package markers; no behaviour. |

Route-level detail lives in [`../routes/README.md`](../routes/README.md), with
the account and reviewer endpoints in
[`../routes/accounts-reviewer-routes.md`](../routes/accounts-reviewer-routes.md),
call admission and end-of-call in [`../routes/voice-sessions.md`](../routes/voice-sessions.md)
and the Wordle endpoints in
[`../routes/wordle-actions-system-routes.md`](../routes/wordle-actions-system-routes.md).

## The request auth and admission path

Three mutually exclusive access modes are fixed by configuration when the
application is built: **demo/development** (neither flag), **account**
(`account_access_enabled`) and **reviewer** (`reviewer_access_enabled`). `Settings`
refuses account and reviewer access together, so account and reviewer are never
sequential fallbacks. The gates are always registered; each one inspects its own
flag and returns immediately when its mode is off.

```mermaid
flowchart LR
    C[client request] --> W["_web_service_gate<br/>when development_protected<br/>/v1/ and not /internal/ or /healthz"]
    W -->|"secret_matches fails"| E0[401 WEB_AUTH_REQUIRED]
    W --> A["_account_gate<br/>no-op unless account_access_enabled"]
    A -->|"no live session"| E1[401 ACCOUNT_SESSION_REQUIRED]
    A -->|"unexpected failure"| E2[503 ACCOUNT_SERVICE_UNAVAILABLE]
    A -->|"ok: stashes request.state._account_identity"| R["_reviewer_gate<br/>no-op unless reviewer_access_enabled"]
    R -->|"ReviewerSessionRequired"| E3[401 REVIEWER_SESSION_REQUIRED]
    R -->|"ReviewerAccessDenied"| E4[403 REVIEWER_ACCESS_DENIED]
    R -->|"any other exception"| E5[503 REVIEWER_UNAVAILABLE]
    R --> T["InternalTimingMiddleware<br/>/internal/ only, statements"]
    T --> H["route handler"]
    H --> DB["database dependency<br/>one AsyncSession, closed after the response"]
    DB --> ID{"identity dependency<br/>(mode chosen at startup)"}
    ID -->|"account mode"| IA["stashed identity,<br/>else _account_user -> authorize_account"]
    ID -->|"reviewer mode"| IR["_reviewer_user -> authorize"]
    ID -->|"demo mode"| IDEMO["_demo_user<br/>sha256(sarjy_demo) + expiry"]
    IA --> OW["owned dependency<br/>(conversation-scoped routes)"]
    IR --> OW
    IDEMO --> OW
    OW --> OC["authorization.owned_conversation<br/>owner match and not deleted"]
    OC -->|"missing, foreign or deleted"| E6[404 CONVERSATION_NOT_FOUND]
```

Reading the diagram: the caller is on the left, each arrow is a call into the
next component. Two details are easy to get wrong:

- Starlette runs HTTP middleware in reverse registration order. `main.py`
  registers timing first and the web-service gate last, so the effective order
  is web-service → account → reviewer → timing → router.
- The reviewer gate exempts `/v1/reviewer/session` and the end-session path,
  whose handler instead resolves `cleanup_user`. That variant authenticates the
  reviewer identity without consulting invitation state, so a revoked reviewer
  can still clean up their own call.

## Startup and shutdown

```mermaid
flowchart TD
    S["ASGI server enters the lifespan"] --> RT["_wordle_refresh_task<br/>created before the try block"]
    RT --> Q{"database_url starts with sqlite?"}
    Q -->|"yes"| L1["Base.metadata.create_all<br/>then insert SessionGate(id=1) when absent"]
    Q -->|"no"| L2["_warm_pool(engine)<br/>three connections, 3 s bound"]
    L2 --> L3["_pool_keepalive_task<br/>tick every 120 s"]
    L3 --> L4["diagnostic_task(engine)<br/>only when DIAG_DIRECT_DATABASE_URL is set"]
    L1 --> SERVE["yield: serve requests"]
    L4 --> SERVE
    SERVE --> D1["_stop_refresh_task(diagnostic)<br/>5 s bound per task"]
    D1 --> D2["_shutdown: stop the Wordle refresh task<br/>and the keep-alive task"]
    D2 --> D3["classifier.aclose, then LiveKitClients.aclose"]
    D3 --> D4["close_weather_client"]
    D4 --> D5["engine.dispose()"]
```

The same sequence runs whether the application shuts down normally or a startup
step raises: `engine.dispose()` sits in the innermost `finally` of `_shutdown`,
and `_shutdown` itself is in the `finally` of the lifespan. The Wordle refresh
task is created before the `try` so shutdown always has a handle to cancel.

## Conventions in this area

- Every string timestamp column is an ISO-8601 UTC string (`String(40)`), not a
  SQL timestamp; comparisons are string comparisons on that fixed shape unless
  a helper parses it first (`lease_expired`, `_next_day`, `seconds_until_hour`).
- The process-wide `AsyncSession` factory is created once in `create_app` with
  `expire_on_commit=False`; no service creates its own engine.
- Services raise coded exceptions (`ValueError`-style codes on exceptions) and
  routes translate them to HTTP statuses. The gates in `main.py` are the only
  place that returns a JSON error without a route handler.
- `app/domain/` holds the pure policy (account limits, voice id parsing, Wordle
  scoring); this area only stores and enforces it.

## Tests

The platform tests are
[`tests/test_migrations.py`](../../../../tests/test_migrations.py),
[`tests/test_accounts.py`](../../../../tests/test_accounts.py),
[`tests/test_reviewer_access.py`](../../../../tests/test_reviewer_access.py),
[`tests/test_budget.py`](../../../../tests/test_budget.py),
[`tests/test_session_lifecycle.py`](../../../../tests/test_session_lifecycle.py),
[`tests/test_server_timing.py`](../../../../tests/test_server_timing.py),
[`tests/test_voices.py`](../../../../tests/test_voices.py),
[`tests/test_wordle_api.py`](../../../../tests/test_wordle_api.py),
[`tests/test_wordle_lifecycle.py`](../../../../tests/test_wordle_lifecycle.py) and
[`tests/test_wordle_source.py`](../../../../tests/test_wordle_source.py).
