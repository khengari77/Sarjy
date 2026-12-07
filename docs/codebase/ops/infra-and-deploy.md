# Infrastructure and deployment

`infra/` holds four Dockerfiles, the web image's entrypoint and one Compose file; the repository
contains no hosting configuration beyond them. The `deploy/api` release branch adds a root
`Dockerfile` copied from `infra/api.Dockerfile`, `deploy/web` one copied from
`infra/web-api.Dockerfile` (the web server plus a private API copy), and
`scripts/prepare_worker_deployment.py` produces the worker build context. This page records
what those files do and what the repository does not describe.

[Back to the ops index](README.md)

## `infra/` contents

| File | Role |
|---|---|
| `infra/api.Dockerfile` | FastAPI image. |
| `infra/web.Dockerfile` | SvelteKit adapter-node image (web only; used by Compose). |
| `infra/web-api.Dockerfile` | The hosted web app's image: the web server plus a private API copy on `127.0.0.1`. |
| `infra/web-api-entrypoint.sh` | Starts and supervises both processes of that image. |
| `infra/agent.Dockerfile` | LiveKit worker image. |
| `infra/docker-compose.yml` | Local two-service stack (API + web). |

### `infra/api.Dockerfile`

`python:3.12-slim`; copies the `uv` binary from `ghcr.io/astral-sh/uv:0.9.11` to
`/usr/local/bin/uv`; `WORKDIR /app`; copies `pyproject.toml` and `uv.lock`;
`RUN uv sync --locked --no-dev`; copies `apps/api`, `migrations` and `alembic.ini`;
prepends `/app/.venv/bin` to `PATH`; `EXPOSE 8000`; CMD
`uvicorn app.main:create_app --factory --app-dir apps/api --host 0.0.0.0 --port 8000
--timeout-keep-alive 65`. No `HEALTHCHECK` and no migration step are baked in; apply
`uv run alembic upgrade head` against `DATABASE_URL` before starting the image.

### `infra/web.Dockerfile`

Two stages. Build: `node:22-slim`, `npm install -g pnpm@10.32.1`, copies
`apps/web/package.json` and `apps/web/pnpm-lock.yaml`, `pnpm install --frozen-lockfile`,
copies `apps/web` and `packages/contracts` to `/app/packages/contracts`, `pnpm build`.
Runtime: `node:22-slim`, `WORKDIR /app`, `ENV NODE_ENV=production HOST=0.0.0.0 PORT=3000`,
copies `build`, `node_modules`, `package.json` and `apps/web/server.js`, `EXPOSE 3000`,
CMD `node server.js`. `apps/web/server.js` reads `process.env.PORT` (default 3000) and
`process.env.HOST` (default `0.0.0.0`) and serves the adapter-node handler.

### `infra/web-api.Dockerfile` and `infra/web-api-entrypoint.sh`

The hosted web app reached the API through the API's public hostname, a hairpin through the
hosting platform's front door that failed with 502s after deploys (issue #338). This image puts
a private copy of the API in the web container, so the web server's calls never leave it. The
public API app still serves the voice worker. The two halves of the API are disjoint: the web
server calls only `/v1/*` and the worker only `/internal/*`, and everything they share is in
Postgres. So two API processes on one database are safe; the Wordle refresh loop and the pool
keepalive run in both, which is harmless.

- Build: the web stage of `infra/web.Dockerfile`. Runtime: `python:3.12-slim` with uv 0.9.11,
  `uv sync --locked --no-dev`, `apps/api`, `migrations` and `alembic.ini` as in
  `infra/api.Dockerfile`, the Node 22 binary copied from `node:22-slim` (it needs only
  libstdc++, already in the base), the web `build`, `node_modules`, `package.json` and
  `server.js`. `ENV PORT=3000`, `EXPOSE 3000`, CMD `bash ./entrypoint.sh`.
- Entrypoint: starts uvicorn on `127.0.0.1` (`SARJY_LOCAL_API_PORT`, default 8000) with the
  API image's arguments; waits up to `SARJY_LOCAL_API_WAIT_SECONDS` (default 30) for its
  `/healthz`; then starts `node server.js` with `API_INTERNAL_URL` set to that local address
  (the app's own `API_INTERNAL_URL` is ignored). If either process exits, it stops the other
  and exits non-zero, so the platform restarts the container; TERM/INT stop both (exit 143).
  It runs no migrations.
- The web app's environment must carry the API's variables (every one the API app has, except
  `PORT`); see [environment-variables.md](environment-variables.md).
- Tests: `tests/test_web_api_image.py` runs the entrypoint with stand-ins for uvicorn and node.

### `infra/agent.Dockerfile`

`python:3.12-slim` with `libgomp1`; `uv` 0.9.11; `PYTHONUNBUFFERED=1` and
`UV_COMPILE_BYTECODE=1`; creates the non-root user `agent` (uid 10001),
`HOME=/home/agent`, `HF_HOME=/home/agent/.cache/huggingface`; copies the lockfiles;
`uv sync --locked --no-dev`; copies `services/voice-agent`, copies
`apps/api/app/domain` to `/app/shared/app/domain`, copies `packages/contracts`;
`PYTHONPATH=/app/shared`; runs
`uv run --no-dev --no-sync -m livekit.agents download-files` to pre-download model files;
chowns the home directory; `USER agent`; CMD
`uv run --no-dev --no-sync services/voice-agent/main.py start`.

### `infra/docker-compose.yml`

Two services, both built from the repository root (`context: ..`):

- `api`: `infra/api.Dockerfile`, `env_file: ../.env`, environment overrides
  `DATABASE_URL=sqlite+aiosqlite:////data/sarjy.db` and `COOKIE_SECURE=false`, volume
  `sarjy-data:/data`, ports `8000:8000`.
- `web`: `infra/web.Dockerfile`, `API_INTERNAL_URL=http://api:8000`, ports `3000:3000`,
  `depends_on: api`.

There is no worker service: `scripts/prepare_worker_deployment.py` produces a separate
source-only context for the LiveKit worker build, so Compose exercises only the HTTP pair.

## `.dockerignore`

Repository-root `.dockerignore` excludes `.git`, `.env` and `.env.*`, `.venv`,
`**/node_modules`, `**/.svelte-kit`, `**/build`, `**/__pycache__`, `*.db`, `artifacts`,
`tests`, `**/test-results`, `**/playwright-report`, `**/.cache`, `**/.pytest_cache`,
`**/.hypothesis`, `**/.vscode`, `**/.idea`, `**/*.db-*`, `**/*.sqlite*`, `**/*.log`,
`**/*.pem` and `**/*.key`.

## How a change reaches a hosted deployment

The repository contains no deploy script, workflow job or platform configuration. The
hop-by-hop diagram (branch, hooks, CI, `deploy/api`, `deploy/web`, worker, database) is in
the [area README](README.md); the table below names the file that documents each hop.

| Hop | Documented in |
|---|---|
| Commit -> pre-commit quality gate | `.githooks/pre-commit`, `STYLE.md`, `CONTRIBUTING.md` |
| Push -> pre-push quality gate and selected tests | `.githooks/pre-push`, `scripts/run_push_tests.sh`, `CONTRIBUTING.md` |
| Push / PR -> CI jobs | `.github/workflows/checks.yml` |
| Review before merge | `CONTRIBUTING.md` ("Mandatory PR and review gate", "Final-commit bug review") |
| `deploy/api` and `deploy/web` release branches, each built from a root `Dockerfile` copied from `infra/` | `git show deploy/api:Dockerfile`, `git show deploy/web:Dockerfile`, `CONTRIBUTING.md` ("Required agent workflow") |
| Worker context -> LiveKit Build | `scripts/prepare_worker_deployment.py`, `infra/agent.Dockerfile` |
| Database migration before startup | `infra/api.Dockerfile` (no migration step), `alembic.ini`, `migrations/` |

## `deploy/api` and `deploy/web`

`deploy/api` and `deploy/web` are release branches in this repository. Each carries a root
`Dockerfile` copied from `infra/api.Dockerfile` (API on port 8000) or
`infra/web-api.Dockerfile` (web on port 3000, private API inside); `git show
deploy/api:Dockerfile` and `git show deploy/web:Dockerfile` show them. `CONTRIBUTING.md` ("Required agent workflow") forbids altering those branches or
their worktrees. No script, workflow job or platform file promotes `main` to them.

The release branches build from a root `Dockerfile` per application instead of the `infra/`
path, so the build context is the branch root.

The API image does not run migrations: apply `uv run alembic upgrade head` before starting
it. Set `COOKIE_SECURE=true` for HTTPS; `apps/api/app/config.py` defaults it to false. No
rollback automation exists in the repository.

## Worker packaging and deployment

`scripts/prepare_worker_deployment.py` produces `artifacts/deployment/worker`: the
lockfiles, `infra/agent.Dockerfile` renamed to `Dockerfile`, the Wordle contract file, every
Python file under `services/voice-agent` and `apps/api/app/domain`, and a generated
`.dockerignore`. Build the worker from that generated context. The context contains no
`.env` (its generated `.dockerignore` excludes `.env` and `.env.*`), so credentials must be
supplied by the build/deploy platform. The script's own docstring calls the result an
"isolated, source-only LiveKit build context". See
[scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) for the copy list and the
failure behaviour.

Deploy the API before the worker: the worker's bootstrap call reads authoritative
`instructions` from the API (`apps/api/app/routes/worker.py`), so a worker running against
an older API would receive the old policy. Roll the worker back before the API.

## What the repository does not describe

- **No CranL configuration.** The repository contains no CranL app spec, build settings or
  environment; the `deploy/api` and `deploy/web` branches carry only the root `Dockerfile`
  copies described above.
- **No LiveKit configuration file.** There is no LiveKit agent-dispatch, room or deployment
  YAML/TOML. The worker registers under the name from `LIVEKIT_AGENT_NAME`
  (`services/voice-agent/main.py`), and `LIVEKIT_URL`/`LIVEKIT_API_KEY`/`LIVEKIT_API_SECRET`
  are consumed by the LiveKit CLI and SDK, not read by repository code other than the API
  settings.
- **No Supabase schema or configuration.** `SUPABASE_URL` and
  `SUPABASE_PUBLISHABLE_KEY` are settings; account credentials are created in Supabase Auth
  by the hosted project, and nothing in the repository provisions it.
- **No infrastructure-as-code, no deploy script, no CI deploy job, no rollback automation,
  no healthcheck in any Dockerfile, no Compose worker service.**
- **No toolchain pinning beyond what the Dockerfiles copy** (`uv 0.9.11`,
  `pnpm@10.32.1`, `python:3.12-slim`, `node:22-slim`); the running hosted revisions are not
  recorded in the repository.
