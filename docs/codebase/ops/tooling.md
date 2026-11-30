# Tooling, dependencies and contributor rules

What installs and runs the project, which files are authoritative, and where the
contributor rules live. The rules themselves are not duplicated here: read
[`CONTRIBUTING.md`](../../../CONTRIBUTING.md) and [`STYLE.md`](../../../STYLE.md).

[Back to the ops index](README.md)

## Toolchain

| Tool | Version / source | Used for |
|---|---|---|
| Python | `requires-python = ">=3.12"` (`pyproject.toml`); images and CI use 3.12 | API, worker, tests, scripts. |
| uv | `uv.lock`; CI (`uv sync --locked`) and the hook/quality wrappers (`uv run --locked` in `check_quality.sh`, `check_types.sh`, `run_push_tests.sh`) pin the lockfile | Python environment, dependency resolution, running tools. Other documented `uv run` commands (pytest, scripts) omit `--locked`. |
| Node | 22 (`actions/setup-node@v4` in CI; `node:22-slim` in the Dockerfiles) | SvelteKit build, Vitest, Playwright. |
| pnpm | `10.32.1` (`apps/web/package.json` `packageManager`, `pnpm/action-setup@v4`, `infra/web.Dockerfile`) | Web dependencies and scripts. |
| PostgreSQL | `pgvector/pgvector:pg16` service in `.github/workflows/checks.yml` | PostgreSQL twin tests. |
| Playwright | `@playwright/test` `1.65.0`, container `mcr.microsoft.com/playwright:v1.65.0-noble` | Browser suites. |

There is no root `package.json`, `Makefile`, `justfile` or npm workspace: Python is a single
`pyproject.toml`, and the web app is a self-contained `apps/web` package driven with
`pnpm --dir apps/web ...`.

## Python configuration (`pyproject.toml`)

- Runtime dependencies: FastAPI, uvicorn, pydantic-settings, httpx, SQLAlchemy asyncio,
  asyncpg, Alembic, aiosqlite, livekit-api, `livekit-agents[deepgram,openai,silero]`,
  pgvector and tzdata.
- Dev group: Hypothesis, import-linter, mypy, pyyaml, pytest, `ruff==0.17.5`, vulture.
- `[tool.pytest.ini_options]`: `pythonpath = ["apps/api", "services/voice-agent"]`,
  `testpaths = ["tests"]`, `filterwarnings = ["error"]`, and a `norecursedirs` list that
  skips `artifacts`, `.hypothesis`, `node_modules`, `build` and similar.
- `[tool.ruff]`: `target-version = "py312"`, `line-length = 120`;
  lint select `E9,F,I,UP,SIM,B,C90`; mccabe `max-complexity = 12`; `B008` ignored for
  `apps/api/app/**` (FastAPI dependency defaults).
- `[tool.mypy]`: `python_version = "3.12"`, `mypy_path = "apps/api:services/voice-agent"`,
  `files = ["apps/api/app/domain", "services/voice-agent/generation.py"]`, `strict = true`,
  `warn_unused_configs = true`, `ignore_missing_imports = true`, plus a scoped
  `prop-decorator` exemption for `app.domain.pipeline`.
- `[tool.importlinter]`: root package `app`; contracts "The domain is pure" (domain may not
  import services/infrastructure/routes/fastapi/sqlalchemy/httpx/livekit), "Services do not
  import routes", and the layer contract `routes > services > domain`. CI runs
  `uv run lint-imports` with `PYTHONPATH=apps/api`.

## Database migrations

`alembic.ini` sets only `script_location = migrations`, `prepend_sys_path = apps/api` and
`path_separator = os`. `migrations/versions/` holds 21 revisions, `0001_initial.py` through
`0021_memory_write_scope.py`; the database URL comes from `Settings`, so `DATABASE_URL`
selects the target. `README.md` ("Run locally", "Deploy") requires
`uv run alembic upgrade head` before starting a new API version.

## Web configuration and scripts (`apps/web/package.json`)

`pnpm --dir apps/web <script>`:

| Script | Command | Purpose |
|---|---|---|
| `dev` | `vite dev` | Development server. |
| `build` | `vite build` | adapter-node production build. |
| `check` | `svelte-kit sync && svelte-check --tsconfig ./tsconfig.json` | Types and Svelte diagnostics. |
| `lint` | `eslint . --max-warnings 0` | ESLint. |
| `format` | `prettier --write .` | Prettier write. |
| `format:check` | `prettier --check .` | Prettier check. |
| `test:unit` | `svelte-kit sync && vitest run` | Vitest unit suite. |
| `test:browser` | `playwright test` | Default Playwright suite. |
| `test:account` | `playwright test --config playwright.account.config.ts` | Account pages. |
| `test:auth` | the auth, auth-expired and auth-prod configs in sequence | Reviewer/token doors. |
| `test:auth:prod` | `playwright test --config playwright.auth-prod.config.ts` | Production-build auth only. |
| `test:deadline` | `playwright test --config playwright.deadline.config.ts` | Proxy deadlines against `scripts/fake_api.py`. |
| `test:proxy` | `playwright test --config playwright.proxy.config.ts` | Proxy security against the built server. |
| `test:videos` | recording config with a `--grep` for the demo-session and voice-picker specs and `--workers 1` | Local recordings. |
| `test:smoke-setup` | `node --test scripts/live-smoke-setup.test.mjs` | Offline smoke-option validation. |

The app declares `@sveltejs/kit` 3.2.0, Svelte 5.57.3, Vite 8.3.8, TypeScript 6.0.3,
`@playwright/test` 1.65.0, `livekit-client` 2.23.0 and Vitest `^5.1.0`. The test matrix and
ports are in [tests.md](tests.md).

## Contributor rules (summary, with links)

[`CONTRIBUTING.md`](../../../CONTRIBUTING.md):

- one GitHub issue, one branch, one worktree per active issue; never the shared checkout,
  never another agent's branch, never the `deploy/*` release branches;
- worktree-local dependencies, databases and evidence; ports 8000 and 4173 reserved for
  browser tests and serialized with `flock /tmp/sarjy-browser-tests.lock`;
- worktrees share cloud resources, so deploying, migrating hosted databases, using secrets
  and making paid requests belong to the coordinator; never create independent spending
  ledgers;
- contract changes regenerate `packages/contracts/openapi.json` and
  `packages/contracts/api.d.ts` in the same change;
- authors never merge, push to `main`, enable auto-merge or deploy; the coordinator reviews
  and every merge needs a final-SHA bug review;
- install both hooks with `bash scripts/install_hooks.sh` and do not bypass them.

[`STYLE.md`](../../../STYLE.md):

- Python 3.12, Ruff formatting at 120 characters, Ruff import ordering and correctness;
- strict mypy covers `app.domain` and the generation boundary; use
  `bash scripts/check_types.sh` for the enforced gate;
- domain decisions pure and immutable, services own I/O and explicit transactions;
- do not disable checks or lower thresholds; warnings are failures
  (`filterwarnings = ["error"]`, mypy strict);
- the same hook, pre-push and final-SHA expectations as `CONTRIBUTING.md`, plus the note
  that GitHub cannot require status checks for this private repository under its plan.

The executable authority is `pyproject.toml` (`STYLE.md` says so explicitly), and the
enforced commands are in [ci-and-quality.md](ci-and-quality.md).
