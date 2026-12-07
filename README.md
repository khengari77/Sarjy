# Sarjy — Voice Context Studio

Sarjy is a browser voice studio: a SvelteKit user interface, a FastAPI state
service, and a LiveKit Python speech worker. A call streams speech and captions
through LiveKit while the UI exposes conversation history, memory and context
controls.

## Architecture

- `apps/web` — the SvelteKit frontend and its Node server. The server gate admits
  the configured access mode, and `/api/[...path]` proxies browser requests to
  `/v1` on the API. The browser never calls the API directly.
- `apps/api` — the FastAPI composition root. `/v1` serves the browser; `/internal`
  serves the worker with `x-agent-secret`. Services own identity, conversations,
  memory, context assembly, commands and budgets; the `/v1/voice/sessions` route
  mints LiveKit tokens and dispatches the worker. Persistence is SQLAlchemy over
  SQLite or PostgreSQL, with Alembic migrations.
- `services/voice-agent` — the LiveKit Agents worker for one call: bootstrap, the
  `AgentSession`, per-turn context, deterministic commands, streamed replies,
  text-to-speech and persistence callbacks. It has no database driver and reaches
  durable state through the API.
- LiveKit carries audio, transcripts, data messages and RPC between the browser
  and the worker.

Providers: Deepgram for speech-to-text and Aura-2 text-to-speech; DeepSeek for
generation (the only generation model);
OpenAI for memory embeddings only; Jev for UI-command
classification when `JEV_API_KEY` is set and `JEV_COMMANDS_ENABLED` is not
`false`; Open-Meteo for weather; DeepSeek's search API for web lookups when
`WEB_SEARCH_ENABLED` is on; Supabase Auth
for account credentials. Aura-2 is used as an English voice here: a non-English
TTS choice raises `TTS_LANGUAGE_UNSUPPORTED` instead of substituting another
voice.

New to the app? Read the [user guide](docs/user-guide.md). See [docs/codebase/README.md](docs/codebase/README.md) for the area map and
[architecture.md](docs/codebase/architecture.md) for components, trust boundaries
and data flow.

## Run locally

Requirements: Python 3.12, uv, Node 22 and pnpm 10.32.1. From the repository
root, install the dependencies:

```sh
uv sync --locked
pnpm --dir apps/web install --frozen-lockfile
```

Create a local `.env` from `.env.example` and fill only the values you need; do
not commit it. With no `DATABASE_URL`, the API uses
`sqlite+aiosqlite:///./sarjy.db` and creates the schema at startup. Start the API:

```sh
uv run uvicorn app.main:create_app --factory --app-dir apps/api --reload
```

In another terminal, start the web app:

```sh
pnpm --dir apps/web dev
```

The web server proxies `/api/v1/*` to `API_INTERNAL_URL`, which defaults to
`http://localhost:8000`.

For real speech, set `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`,
`AGENT_SERVICE_SECRET`, `DEEPGRAM_API_KEY` and `DEEPSEEK_API_KEY` in `.env`. Use
the same `AGENT_SERVICE_SECRET` for the API and the worker, and make
`API_INTERNAL_URL` reachable by the worker. Pre-download the worker's model files
and start it:

```sh
uv run -m livekit.agents download-files
PYTHONPATH=apps/api uv run services/voice-agent/main.py dev
```

For an existing PostgreSQL database, set `DATABASE_URL` to an async SQLAlchemy
URL and run `uv run alembic upgrade head` before starting the API.

## Access modes

With the default switches, the API issues a demo browser cookie for local
development. A hosted deployment sets `DEVELOPMENT_PROTECTED=true` and
`ACCOUNT_ACCESS_ENABLED=true` on both the API and the web app: Supabase-backed
accounts with sign-up, sign-in, OAuth and sessions are then the only way in, and
every web-to-API call carries `WEB_SERVICE_SECRET`. Protected mode without
accounts refuses to start.

Account mode requires secure cookies, `DEVELOPMENT_PROTECTED=true` with
`WEB_SERVICE_SECRET`, an `https://` `SUPABASE_URL`, a `SUPABASE_PUBLISHABLE_KEY`
starting `sb_publishable_`, and `ADDRESS_HEADER` on the web edge. The account
routes are registered only when the flag is on.

## Spending guards

The API's provider spending guards use a durable daily ledger
(`development_budgets`) keyed by the `Africa/Tripoli` date and the provider.
With the default
settings, DeepSeek allows 250,000 micro-USD per day and reserves 7,000 micro-USD
per request; Deepgram TTS allows 50,000 characters per day in the application
ledger; Jev allows 2,000 requests per day; OpenAI has its own daily ceiling and
per-request reservation. The default-off background memory observer
(`MEMORY_OBSERVER_ENABLED`) shares those guards: each observed turn spends at
most one Jev request and one memory-producer unit. `PERSONA_ENABLED` (default
off) gives Sarjy its playful character and, with the observer on, lets Automatic
chats answer a fact in one model call instead of a save tool call and a second
call; see [persona.py](docs/codebase/api/domain-and-data/domain-voice.md).
`WEB_SEARCH_ENABLED` (default off) gives the model a `web_search` tool through
DeepSeek's search API ($0.75 per 1,000 searches that find something, added to
the day's DeepSeek spend; at most two searches per turn). Results are DeepSeek's
and may be wrong or out of date; see
[web-search.md](docs/codebase/api/platform/web-search.md).
`LESSONS_ENABLED` (default off, needs migration `0028_lessons`) turns on teach-me
mode: "teach me how espresso works" starts a spoken lesson that teaches one small
piece and one check question at a time. A map writer and a per-turn tracker each
cost one small DeepSeek call; "stop the lesson" ends it; see
[lessons.md](docs/codebase/api/platform/lessons.md).
`WORDLE_RANDOM_ENABLED` (default off, needs migration `0029_wordle_rounds`) lets
someone who finished today's Wordle keep playing: asking to play gives the daily
first and then random rounds with their own word; "play today's Wordle" always
gives the daily, and rounds never count toward the streak; see
[wordle-rounds.md](docs/codebase/api/platform/wordle-rounds.md).
`ADAPTIVE_GREETING_ENABLED` (default off, no migration) makes the browser's
pre-recorded greeting wait on a slow network, so the short "Hi again" clip ends
near the moment Sarjy is ready rather than leaving silence after it. The browser
learns how long its recent calls took to connect, probes the LiveKit edge once
when the page opens, and says "Almost ready…" if Sarjy is slower still; see
[greeting.md](docs/codebase/web/voice-and-chat/greeting.md).

TTS characters are reserved before text reaches the synthesis provider; when the
ledger refuses, no text is forwarded. Model reservations are issued in the
background and do not block a request, so a refusal is raised on a later call. A
reservation is a charge, not a hold, and is never refunded; the next day starts a
new ledger row. Set `DEEPSEEK_BUDGET_ENABLED=false` to disable DeepSeek ledger
charging.

Set `GLOBAL_LIMITS_ENABLED=false` to skip every global daily reservation. The
per-user usage window (`USAGE_LIMIT_ENABLED`, default off) allows
`USAGE_TOKENS_PER_WINDOW` (40,000) Sarjy tokens per `USAGE_WINDOW_HOURS` (6) hours, where
Sarjy tokens are completion tokens plus prompt tokens divided by `USAGE_INPUT_DIVISOR` (50).
A used-up window refuses the next turn and the worker speaks a fixed notice.

## Test

```sh
uv run pytest -q
pnpm --dir apps/web test:unit
pnpm --dir apps/web check
pnpm --dir apps/web build
pnpm --dir apps/web exec playwright install chromium
flock /tmp/sarjy-browser-tests.lock pnpm --dir apps/web test:browser
```

The default browser suite binds ports 8000 and 4173, so serialize it with the
lock shown above. PostgreSQL-only checks are opt-in; this example runs migration
parity:

```sh
TEST_POSTGRES_URL='postgresql+asyncpg://postgres:test@127.0.0.1:55432/sarjy' uv run pytest -q tests/test_migrations.py
```

When an API route or schema changes, regenerate the checked-in contracts:

```sh
uv run python scripts/export_contracts.py
pnpm dlx openapi-typescript@7.13.0 packages/contracts/openapi.json -o packages/contracts/api.d.ts
```

## Deploy

`infra/` holds the images: `infra/api.Dockerfile` (port 8000),
`infra/web.Dockerfile` (port 3000, web only), `infra/web-api.Dockerfile` (the
hosted web app: the web server plus a private API copy on `127.0.0.1`, so its API
calls never leave the container) and `infra/agent.Dockerfile`, plus a local
two-service `infra/docker-compose.yml`. The `deploy/api` release branch carries a
root `Dockerfile` copied from `infra/api.Dockerfile`, and `deploy/web` one copied
from `infra/web-api.Dockerfile`; the web app then needs the API's environment too. Package the worker with
`uv run python scripts/prepare_worker_deployment.py`, then build the generated
`artifacts/deployment/worker` context and supply provider credentials at deploy
time rather than baking them in. Apply `uv run alembic upgrade head` against
`DATABASE_URL` before starting the API, and set `COOKIE_SECURE=true` when
serving over HTTPS. See
[docs/codebase/ops/infra-and-deploy.md](docs/codebase/ops/infra-and-deploy.md)
for the exact files and the gaps the repository leaves.

## Repository layout

- `apps/web/` — SvelteKit UI, its Node server, unit tests and Playwright tests.
- `apps/api/app/` — FastAPI app (`main.py`, `config.py`, `routes/`, `services/`,
  `domain/`, `infrastructure/`).
- `services/voice-agent/` — LiveKit Agents worker and its provider construction.
- `packages/contracts/` — OpenAPI schema and generated TypeScript contracts.
- `migrations/` — Alembic revision chain.
- `tests/` — Python test suite.
- `scripts/` — repository scripts for contracts, diagnostics and operations.
- `infra/` — Dockerfiles and the local Compose stack.
- `docs/codebase/` — code documentation. Start at
  [docs/codebase/README.md](docs/codebase/README.md).

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) and [STYLE.md](STYLE.md). Use a separate
worktree and branch per issue; authors do not merge their own changes.
