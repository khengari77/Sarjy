# Environment variables

Three components read configuration: the FastAPI app (`apps/api/app/config.py`, class
`Settings`), the voice worker (`services/voice-agent/config.py` plus one direct read in
`services/voice-agent/main.py`) and the web app (`apps/web/src/env.ts` plus a few direct
`process.env` reads). Values are never reproduced here: name, component, default, meaning,
whether the value is secret, and whether it gates a feature.

[Back to the ops index](README.md)

## How settings are loaded

- API: `Settings` is a pydantic-settings `BaseSettings` with
  `SettingsConfigDict(env_file=".env", extra="ignore")`. Names are the uppercase field
  names; unknown names are ignored; `.env` is the repository-root file. Scripts and tests
  that must not see a developer's `.env` construct it with `_env_file=None`
  (`scripts/export_contracts.py`, `scripts/profile_turn.py`).
- Worker: `read_worker_environment` reads only the twelve `WORKER_KEYS`, preferring the
  process environment over the repository-root `.env` (two parents above
  `services/voice-agent/config.py`) and never mutating the process environment. `main.py`
  additionally reads `LIVEKIT_AGENT_NAME` directly for the agent registration name.
- Web: `apps/web/src/env.ts` declares server-only variables with `defineEnvVars`; consumers
  import from `$app/env/private`. `apps/web/server.js` reads `PORT`/`HOST`;
  `apps/web/src/lib/auth/guard.server.ts` and
  `apps/web/src/routes/auth/[provider]/+server.ts` read `ADDRESS_HEADER` and `ORIGIN` from
  `process.env`.

## API (`apps/api/app/config.py`)

| Name | Component | Default | Purpose | Secret? | Gates a feature? |
|---|---|---|---|---|---|
| `DATABASE_URL` | API | `sqlite+aiosqlite:///./sarjy.db` | Async SQLAlchemy URL for sessions, memories, budget ledger. A plain `postgres://` / `postgresql://` URL is rewritten to `postgresql+asyncpg://` and `sslmode=` to asyncpg's `ssl=` (`config.async_database_url`), so a platform-issued URL works unchanged. | yes (may carry a password) | no |
| `COOKIE_SECURE` | API | `false` | Secure cookie flag; required by account mode. | no | yes (startup validation) |
| `DEVELOPMENT_PROTECTED` | API | `false` | Protected-development switch; `true` requires `WEB_SERVICE_SECRET` (`create_app` raises `WEB_SERVICE_SECRET_REQUIRED`); the web app additionally refuses a protected boot without account mode. | no | yes |
| `WEB_SERVICE_SECRET` | API | `""` | Shared web-to-API service secret; required by protected development and account mode. | yes | yes |
| `CONTEXT_PROPOSAL_SECRET` | API | `""` | Signs context proposals; falls back to `AGENT_SERVICE_SECRET`. | yes | no |
| `DEMO_TTL_HOURS` | API | `24` | Demo identity/session lifetime. | no | no |
| `DEEPGRAM_API_KEY` | API | `""` | Feeds `configured_keys` (`apps/api/app/services/pipeline_settings.py`), so an empty value makes `validate_pipeline` report `MISSING_CREDENTIAL`; the bootstrap response never carries it. The worker process reads its own `DEEPGRAM_API_KEY` from its own environment. | yes | yes |
| `DEEPSEEK_API_KEY` | API | `""` | DeepSeek direct generation key. | yes | yes |
| `OPENAI_API_KEY` | API | `""` | OpenAI memory-embeddings key; it is not a generation key. | yes | yes |
| `DEFAULT_LLM_PROVIDER` | API | `deepseek_direct` | Only `deepseek_direct` is accepted. | no | yes |
| `DEEPSEEK_BUDGET_ENABLED` | API | `true` | Counts each voice turn's real DeepSeek cost into the day's ledger row and refuses new turns at `DEEPSEEK_DAILY_MICRO_USD`; also enables the bounds validation. Independent of `GLOBAL_LIMITS_ENABLED`. | no | yes |
| `CALL_MAX_MINUTES` | API | `60` (1-240) | Call length: sets `voice_sessions.expires_at` and the LiveKit token TTL. | no | no |
| `MAX_CONCURRENT_CALLS` | API | `0` (unlimited) | System-wide live-call cap; one call per owner always applies. | no | no |
| `DB_POOL_SIZE` | API | `15` | SQLAlchemy connection pool size. | no | no |
| `DEEPSEEK_DAILY_MICRO_USD` | API | `250000` | Daily DeepSeek ceiling in micro-USD of real spend (peak prices), checked at turn start. | no | no |
| `DEEPSEEK_REQUEST_MICRO_USD` | API | `7000` | Per-request DeepSeek reservation. | no | no |
| `DEEPGRAM_DAILY_CHARACTERS` | API | `50000` (`ge=1`) | Shared daily Aura-2 character reservation (application guard, not a provider quota). | no | no |
| `GLOBAL_LIMITS_ENABLED` | API | `true` | `false` makes `reserve_in_transaction` return early without a ledger write, which turns off every global daily limit (DeepSeek, OpenAI, Deepgram, Jev, producer). | no | yes |
| `USAGE_LIMIT_ENABLED` | API | `false` | Per-user usage window: turn-start refusal, charge from turn metrics, `GET /v1/usage` meter. | no | yes |
| `USAGE_TOKENS_PER_WINDOW` | API | `40000` (`ge=1`) | Sarjy tokens allowed per window. | no | no |
| `USAGE_WINDOW_HOURS` | API | `6` (`ge=1, le=168`) | Window length, counted from the first charged turn. | no | no |
| `USAGE_INPUT_DIVISOR` | API | `50` (`ge=1`) | Sarjy tokens = completion tokens + prompt tokens divided by this. | no | no |
| `JEV_API_KEY` | API | `""` | Jev UI-command classifier key; empty disables it. | yes | yes |
| `JEV_COMMANDS_ENABLED` | API | `true` | Classifier switch. | no | yes |
| `JEV_DAILY_REQUESTS` | API | `2000` (`ge=1`) | Jev request guard. | no | no |
| `TEMPORARY_MEMORY_PRODUCER_ENABLED` | API | `false` | Automatic conversation-scoped facts after each reply. | no | yes |
| `MEMORY_PRODUCER_DAILY_UNITS` | API | `MEMORY_PRODUCER_DAILY_UNITS` domain constant (`1000`, `ge=1`) | Producer budget units. | no | no |
| `MEMORY_OBSERVER_ENABLED` | API | `false` | Default-off background Jev memory observer for Automatic mode; a run spends at most one Jev request and one memory-producer unit per observed turn. | no | yes |
| `APPROVED_VOICE_IDS` | API | `""` | Comma-separated Aura-2 allow-list; malformed values fail startup. Empty approves every voice in the static Aura-2 catalogue; a non-empty list restricts to those ids. The effective default voice is always approved. | no | no |
| `DEFAULT_VOICE_ID` | API | `""` | Default voice; a non-Aura-2 value logs a warning and falls back to the built-in Aura-2 voice. | no | no |
| `DEFAULT_VOICE_LANGUAGE` | API | `en` | `ar`/`en` literal. Parsed and validated only; no production consumer (see the flagged list below). | no | no |
| `LIVEKIT_URL` | API | `""` | LiveKit endpoint for dispatch, session response and cleanup. | no | yes |
| `LIVEKIT_AGENT_NAME` | API | `sarjy` | Worker registration/dispatch name. | no | no |
| `LIVEKIT_API_KEY` | API | `""` | LiveKit token signing. | yes | yes |
| `LIVEKIT_API_SECRET` | API | `""` | LiveKit token signing. | yes | yes |
| `AGENT_SERVICE_SECRET` | API | `""` | Authenticates worker-to-API calls (`x-agent-secret`); fallback for the proposal secret. | yes | yes |
| `ACCOUNT_ACCESS_ENABLED` | API | `false` | Account door; the only way in to a protected deployment. | no | yes |
| `SUPABASE_URL` | API | `""` | Account backend URL; must be `https://` in account mode. | no | yes |
| `SUPABASE_PUBLISHABLE_KEY` | API | `""` | Supabase publishable key; must start `sb_publishable_`. | yes | yes |
| `WORDLE_ENABLED` | API | `false` | Wordle kill switch; off keeps the external source unreached. | no | yes |
| `WORDLE_SOURCE_URL` | API | `https://www.nytimes.com/svc/wordle/v2/{date}.json` | Answer source template. | no | no |
| `WORDLE_TIMEZONE` | API | `America/New_York` | Publisher schedule zone; validated only when the feature is enabled. | no | no |
| `WORDLE_REFRESH_HOUR` | API | `None` (`ge=0, le=23`) | Optional pre-warm hour in the publisher zone. | no | no |

Startup validation in the same file: `validate_approved_voice_ids` (allow-list parses),
`default_deepgram_voice` (non-Aura-2 default falls back), `validate_wordle_timezone` (only
when enabled), `validate_deepseek_budget` (`DEEPSEEK_BUDGET_CONFIGURATION_INVALID` when the
request reservation is outside the minimum/daily range), `validate_account_access`
(requires secure cookies, API protection with `WEB_SERVICE_SECRET`, an `https://` Supabase URL
and a `sb_publishable_` key). `create_app` also raises `WEB_SERVICE_SECRET_REQUIRED` for protection without the secret.

Read outside `Settings`:

| Name | Read in | Purpose |
|---|---|---|
| `SARJY_LOG_STATEMENTS` | `apps/api/app/infrastructure/timing.py` | Logs slow statements when set to `1`. |
| `DIAG_DIRECT_DATABASE_URL` | `apps/api/app/db_diagnostic.py` (`DIRECT_URL_VARIABLE`) | Enables the one-off pooler-vs-direct latency diagnostic; ignored for SQLite or an invalid URL; only timings and failure classes are logged. |

## Voice worker (`services/voice-agent/config.py`)

`WORKER_KEYS`, in order: `API_INTERNAL_URL`, `AGENT_SERVICE_SECRET`, `DEEPGRAM_API_KEY`,
`OPENAI_API_KEY`, `DEEPSEEK_API_KEY`, `ENDPOINTING_MIN_DELAY_SECONDS`,
`ENDPOINTING_MAX_DELAY_SECONDS`, `GENERATION_FIRST_EVENT_SECONDS`, `PREEMPTIVE_GENERATION`,
`VAD_MIN_SILENCE_SECONDS`, `REASSURANCE_AFTER_SECONDS`, `GLOBAL_LIMITS_ENABLED`, `MEMORY_BACKGROUND_SAVE`,
`DEEPGRAM_API_HOST`, `EARLY_MEMORY_TOOL`, `SPECULATIVE_START`.

The API never forwards provider keys: `/internal/agent/bootstrap` returns only `pipeline`,
`instructions`, `expires_at` and `intro`. The worker process therefore needs its own
`DEEPGRAM_API_KEY` and the key for the primary LLM in the bootstrapped pipeline
(`DEEPSEEK_API_KEY` or `OPENAI_API_KEY`) in its environment.

| Name | Default | Purpose | Secret? | Gates a feature? |
|---|---|---|---|---|
| `API_INTERNAL_URL` | unset; required by `require_values` at call start | Worker-to-API base URL. | no | yes (call start fails without it) |
| `AGENT_SERVICE_SECRET` | unset; required at call start | Worker-to-API authentication. | yes | yes |
| `DEEPGRAM_API_KEY` | unset; required by `provider_credentials` | Deepgram STT/TTS credentials. | yes | yes |
| `OPENAI_API_KEY` | optional | Read but unused: the worker has no OpenAI generation path. | yes | no |
| `DEEPSEEK_API_KEY` | required by `provider_credentials` | DeepSeek generation key. | yes | yes |
| `ENDPOINTING_MIN_DELAY_SECONDS` | unset (SDK default) | Minimum endpointing delay; must be set with the maximum, 0.05-6.0. | no | no |
| `ENDPOINTING_MAX_DELAY_SECONDS` | unset (SDK default) | Maximum endpointing delay; must be set with the minimum, and not below it. | no | no |
| `GENERATION_FIRST_EVENT_SECONDS` | `2.5` | First-event deadline; invalid values raise, range 0.5-30. | no | no |
| `PREEMPTIVE_GENERATION` | off; only `1`/`true` (case-insensitive) turns it on | Preemptive generation. | no | yes |
| `GLOBAL_LIMITS_ENABLED` | on; `false`, `0`, `no` or `off` turn it off | When off, `SarjyAgent._send_reservation` returns without a request. | no | yes |
| `VAD_MIN_SILENCE_SECONDS` | unset (plugin default) | Silero end-of-turn silence, 0.15-1.0; an unusable value is ignored so a typo cannot stop a call. | no | no |
| `REASSURANCE_AFTER_SECONDS` | `1.6` | Slow-reply filler threshold; invalid or out-of-range becomes `0`, which disables it. | no | yes (disables when 0) |
| `DEEPGRAM_API_HOST` | unset (`api.deepgram.com`) | Deepgram host for speech to text and text to speech. Only `api.deepgram.com` or `api.eu.deepgram.com` (Frankfurt, same key); anything else fails the job. | no | yes |
| `EARLY_MEMORY_TOOL` | off; only `1`/`true` (case-insensitive) turns it on | Start a forced memory model call during the end-of-turn wait when Jev's early classification names one; used only if `/command` agrees. Needs an API with `/internal/agent/command/peek`. | no | yes |
| `MEMORY_BACKGROUND_SAVE` | off; only `1`/`true` (case-insensitive) turns it on | Finish Automatic-mode memory saves after the reply (`/internal/agent/memory/save`); the turn speaks a fixed line instead of waiting. Needs an API with that route. | no | yes |
| `SPECULATIVE_START` | off; only `1`/`true` (case-insensitive) turns it on | Start the model from the request predicted from the previous turn while `/turn/start` runs; the reply is used only when the compiled request is identical, otherwise discarded. Needs an API that sends `sarjy.context` notices. | no | yes |

Read directly in `services/voice-agent/main.py`: `LIVEKIT_AGENT_NAME` (default `sarjy`) as
the `server.rtc_session(agent_name=...)` registration name. `LIVEKIT_URL`,
`LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET` reach the worker through the LiveKit CLI/SDK,
not through worker source; the API reads them through `Settings`.

## Web (`apps/web/src/env.ts` and direct `process.env`)

| Name | Component | Default | Purpose | Secret? | Gates a feature? |
|---|---|---|---|---|---|
| `DEVELOPMENT_PROTECTED` | web (`env.ts`) | none; must be explicit when `ORIGIN` is not local | Protection switch; `true` without `ACCOUNT_ACCESS_ENABLED=true` refuses to boot (`ACCOUNT_ACCESS_CONFIGURATION_INVALID`), as does an invalid value (`DEVELOPMENT_PROTECTED must be set explicitly when ORIGIN is not localhost`). | no | yes |
| `ACCOUNT_ACCESS_ENABLED` | web (`env.ts`) | none | Account mode; the only door of a protected deployment. | no | yes |
| `SUPABASE_URL` | web (`env.ts`) | `""` | Supabase URL for OAuth start and validation; must be https or a local http origin when providers are configured. | no | yes |
| `OAUTH_PROVIDERS` | web (`env.ts`) | `""` | Comma list validated by `parseOAuthProviders`. | no | yes |
| `WEB_SERVICE_SECRET` | web (`env.ts`) | `""` | Web-to-API service secret; required in account mode. | yes | yes |
| `API_INTERNAL_URL` | web (`env.ts`) | `http://localhost:8000` | Proxy target for `/api/v1/*`. | no | yes |
| `ADDRESS_HEADER` | web (`process.env`, `guard.server.ts`) | none | adapter-node client-address header; required in account mode (and so in any protected deployment). | no | yes |
| `ORIGIN` | web (`process.env`, `guard.server.ts`, `routes/auth/[provider]/+server.ts`) | none | Public origin for the protection check, CSRF/self-origin and OAuth redirects. | no | yes |
| `PORT` | web (`server.js`) | `3000` | adapter-node listen port. | no | no |
| `HOST` | web (`server.js`) | `0.0.0.0` | adapter-node bind address. | no | no |
| `NODE_ENV` | container (`infra/web.Dockerfile`) | set to `production` there | Framework/build mode; not read by repository source. | no | no |

There are no `PUBLIC_*` environment variables and no custom `$env/static/*` or
`import.meta.env` variables; `import.meta.env.DEV` (Vite's built-in flag) is used only for
debug logging.

## Flagged lists

### Present in `.env.example` but with no reader in the repository

| Name | Status |
|---|---|
| `XFF_DEPTH` | Read by `@sveltejs/adapter-node` itself (`handler.js`, default 1): how many `x-forwarded-for` hops from the right to take as the client address when `ADDRESS_HEADER=x-forwarded-for`. No repository code reads it. |
| `DEFAULT_VOICE_LANGUAGE` | Read into `Settings` and constrained to `ar`/`en`, but no production consumer exists. `tests/test_voices.py` asserts that `ar` never reaches the stored pipeline. |

`DEVELOPMENT_PROTECTED` is in `.env.example` and is read. The shared-token and Basic-auth
variables (`REVIEWER_ACCESS_ENABLED`, `REVIEW_ACCESS_*`, `DEVELOPMENT_USER`,
`DEVELOPMENT_PASSWORD`, `SESSION_SECRET`) were removed with the doors they configured.

### Read by code but absent from `.env.example`

| Name | Read by |
|---|---|
| `LIVEKIT_AGENT_NAME` | API `Settings`; worker `main.py`. |
| `SARJY_LOG_STATEMENTS` | `apps/api/app/infrastructure/timing.py`. |
| `DIAG_DIRECT_DATABASE_URL` | `apps/api/app/db_diagnostic.py`. |
| `GENERATION_FIRST_EVENT_SECONDS` | worker `config.py`. |
| `PREEMPTIVE_GENERATION` | worker `config.py`. |
| `VAD_MIN_SILENCE_SECONDS` | worker `config.py`. |
| `REASSURANCE_AFTER_SECONDS` | worker `config.py`. |
| `ORIGIN` | web `guard.server.ts`, `routes/auth/[provider]/+server.ts`. |
| `PORT`, `HOST` | web `server.js` (container defaults). |
| `SARJY_LOCAL_API_PORT`, `SARJY_LOCAL_API_WAIT_SECONDS` | `infra/web-api-entrypoint.sh`: the private API's loopback port (default 8000) and how long the web server waits for its `/healthz` (default 30 s). In that image the entrypoint sets the web's `API_INTERNAL_URL` itself, and the web app must also carry every API variable except `PORT`. |
| `TEST_POSTGRES_URL`, `TEST_MEMORY_POSTGRES_URL` | `tests/conftest.py`, PostgreSQL twin tests, `scripts/check_regression_env.py`. |
| `REQUIRE_DAY2_INTEGRATION`, `REQUIRE_WORDLE_POSTGRES` | `tests/conftest.py`, `tests/test_wordle_postgres.py`. |
| `CI` | `tests/test_web_accounts.py` (`os.environ.get("CI")`); the workflow's pytest step sets it to `true`. |
| `FAKE_API_DELAY`, `FAKE_API_PORT` | `scripts/fake_api.py` and the proxy Playwright configs. |
| `PROXY_PORT` | `apps/web/playwright.proxy.config.ts` (default 4175) and `apps/web/test/proxy.security.ts`. |
| `PLAYWRIGHT_BROWSERS_PATH` | Playwright itself; `apps/web/scripts/live-smoke-setup.test.mjs` points it at a nonexistent path so the offline option test cannot launch a browser. |

`.env.example` is the only `*.example` file and documents the API/web names that operators
set first; the worker-only tuning names and the test/CI names above are not listed there.
