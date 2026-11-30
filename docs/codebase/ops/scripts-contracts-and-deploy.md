# Contract, deployment-context and preflight scripts

These scripts keep the checked-in OpenAPI contract honest, validate the PostgreSQL CI
environment before it is used, prepare the worker build context, and provide the fake
upstream server the proxy Playwright suites need. None of them calls a provider or a
hosted service.

[Back to the ops index](README.md)

## `scripts/export_contracts.py`

- **Purpose**: regenerate `packages/contracts/openapi.json` from the FastAPI app without
  booting services, opening a database, or calling a provider.
- **Usage**: `uv run python scripts/export_contracts.py` (no flags; no arguments).
- **What it does**: inserts `apps/api` on `sys.path`, builds the app with
  `create_app(Settings(_env_file=None))` (so the developer's `.env` is ignored), takes
  `app.openapi()`, merges `contract_components()` into `components.schemas`, and writes
  UTF-8 JSON with two-space indent and a trailing newline to
  `packages/contracts/openapi.json`, creating the directory if needed.
- **Inputs/outputs**: the route/schema definitions in `apps/api` -> the contract file.
- **Env vars**: none (explicitly `_env_file=None`).
- **Money / hosted services**: none.
- **Who runs it**: anyone changing a route or schema; `CONTRIBUTING.md` and
  `README.md` ("Test") require regenerating the contract plus
  `pnpm dlx openapi-typescript@7.13.0 packages/contracts/openapi.json -o
  packages/contracts/api.d.ts` in the same change. Its output is checked by
  `scripts/check_contracts_drift.py` inside the normal pytest run.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `build_schema` | Builds the app, returns `app.openapi()` with the hand-written components merged in. |
| `serialize_schema` | Deterministic text form used by both this script and the drift check. |
| `main` | Writes `packages/contracts/openapi.json` from `build_schema`/`serialize_schema`. |

## `scripts/check_contracts_drift.py`

- **Purpose**: fail when the committed contract differs from what the application would
  generate.
- **Usage**: `python scripts/check_contracts_drift.py [--openapi PATH]`; default
  `packages/contracts/openapi.json`. Exit 0 on an exact match, 1 otherwise.
- **What it does**: imports `export_contracts` from the same directory, generates the
  expected text once (`generated_contract_text` is `functools.cache`-d), reads the
  committed file, and on any difference prints a drift report to stderr listing added and
  removed `paths` and `schemas` keys plus `content changed within existing paths or
  schemas` when the key sets match, followed by the `FIX_COMMANDS` block that names
  `export_contracts.py` and the `openapi-typescript` command. A missing, unreadable,
  non-JSON or non-object file is also reported as drift.
- **Inputs/outputs**: the contract file and the in-process app schema -> report text and
  exit status.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: `tests/test_contracts_drift.py` calls `main(["--openapi", ...])`, so
  every `uv run pytest -q` (and the CI `checks` job) fails on drift. It is not a separate
  CI step. Pinned by `tests/test_contracts_drift.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `generated_contract_text` | Cached `serialize_schema(build_schema())`. |
| `_keys` | Key set of a top-level object field, empty when absent or not an object. |
| `_schema_keys` | Key set of `components.schemas`. |
| `_report_drift` | Human-readable added/removed report plus the fix commands. |
| `main` | argparse front end and exit status. |

## `scripts/prepare_worker_deployment.py`

- **Purpose**: build an isolated, source-only LiveKit worker build context containing
  exactly what `infra/agent.Dockerfile` needs, so a hosted deploy never ships the rest of
  the repository.
- **Usage**: `uv run python scripts/prepare_worker_deployment.py` (no flags). It prints the
  output path relative to the repo: `artifacts/deployment/worker`.
- **What it copies** into a fresh staging directory under
  `artifacts/deployment/` (a `tempfile.TemporaryDirectory` beside the destination):
  `pyproject.toml`, `uv.lock`, `infra/agent.Dockerfile` renamed to `Dockerfile`,
  `packages/contracts/wordle_commands.json` (`CONTRACT_FILES`; the comment says the worker
  loads the same authoritative Wordle allowlist as the web app), every `*.py` under
  `services/voice-agent` and `apps/api/app/domain` (skipping dot-directories and
  `__pycache__`), and a generated `.dockerignore` with `.env`, `.env.*`, `.git`, `.venv`,
  `__pycache__`, `*.db`, `*.log`.
- **Safety properties**: a symlinked source, a symlinked destination, or a source
  directory with no Python files raises `BUILD_SOURCE_SYMLINK` /
  `BUILD_DESTINATION_SYMLINK` / `BUILD_SOURCE_MISSING: <dir>`; staging completes before the
  previous output is removed, with the comment "Only discard the owned output after every
  required source was copied" — a failed run leaves the previous context intact.
- **Inputs/outputs**: the repository -> `artifacts/deployment/worker` (`artifacts/` is
  git-ignored).
- **Env vars**: none.
- **Money / hosted services**: none; a human builds and deploys the generated context
  through LiveKit.
- **Who runs it**: the person preparing a worker release. Pinned by
  `tests/test_worker_packaging.py`; a change under `infra/` also selects that test in the
  pre-push hook.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `_copy_file` | Rejects a symlink, creates the parent directory, copies with metadata. |
| `_populate` | Copies the manifests, Dockerfile, contract file and Python sources, then writes the generated `.dockerignore`. |
| `prepare` | Checks the destination, stages into a temp directory, replaces `artifacts/deployment/worker`, prints its relative path. |

There is no `main` in this module: `prepare()` runs under `if __name__ == "__main__"`.

## `scripts/check_regression_env.py`

- **Purpose**: offline preflight for the PostgreSQL CI job: both regression URLs must be
  present and use the asyncpg driver, and Alembic must have exactly one head. The
  docstring is explicit that it never prints URLs.
- **Usage**: `uv run python scripts/check_regression_env.py` (no flags); prints
  `Regression environment and migration head verified` and exits 0, otherwise raises (a
  traceback and non-zero exit).
- **Inputs/outputs**: `TEST_POSTGRES_URL` and `TEST_MEMORY_POSTGRES_URL` plus
  `alembic.ini` -> one message.
- **Env vars**: `TEST_POSTGRES_URL`, `TEST_MEMORY_POSTGRES_URL` (both must start
  `postgresql+asyncpg://`).
- **Money / hosted services**: none — it does not connect to either database, which the
  CI comment also states ("unreachable or misconfigured databases fail at the next step
  rather than here").
- **Who runs it**: `.github/workflows/checks.yml` job `postgres`, step "Regression
  environment configuration". Pinned by `tests/test_regression_env.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `validate_environment` | Raises `ValueError` naming the missing or non-asyncpg settings (names only, never values). |
| `validate_head` | Raises unless `ScriptDirectory.from_config(config).get_heads()` has exactly one entry. |
| `main` | Runs both validations and prints the success line. |

## `scripts/fake_api.py`

- **Purpose**: a fake upstream HTTP server for the proxy deadline and proxy security
  Playwright suites: it echoes forwarded headers, delays responses, and returns canned
  session JSON.
- **Usage**: started as a Playwright `webServer` — `python scripts/fake_api.py` (no
  argparse). It binds `127.0.0.1` on `FAKE_API_PORT`.
- **Routes**:
  - `GET /healthz` -> `{"status": "ok"}`;
  - `GET`/`POST /v1/echo` -> `{"path": ..., "forwarded": [...]}` where `forwarded` lists
    which of `x-agent-secret`, `authorization`, `x-web-service-secret`, `cookie`,
    `idempotency-key` the request carried;
  - any other `GET` -> sleeps `FAKE_API_DELAY` seconds, then `[]`;
  - any other `POST` -> sleeps `FAKE_API_DELAY` seconds, then a fake session object
    (`id`, `url`, `token`, `expires_at`), with status 201 for `/v1/voice/sessions`;
  - `DELETE /v1/conversations/...` -> 204; `DELETE /v1/memories/...` -> echo with method
    and body length; anything else -> 404.
- **Env vars**: `FAKE_API_DELAY` (seconds, default 20), `FAKE_API_PORT` (default 8010).
- **Money / hosted services**: none; localhost only.
- **Who runs it**: `apps/web/playwright.deadline.config.ts` (delay 20) and
  `apps/web/playwright.proxy.config.ts` (delay 0); both are CI steps
  (`test:deadline`, `test:proxy`).
- **Symbols**:

| Symbol | What it does |
|---|---|
| `Handler` | `BaseHTTPRequestHandler` subclass holding the response helpers. |
| `Handler.reply` | Sends a JSON body with matching content type and length. |
| `Handler.no_content` | Sends a status with `content-length: 0`. |
| `Handler.echo` | Builds the forwarded-header echo body. |
| `Handler.do_GET` / `Handler.do_POST` / `Handler.do_DELETE` | The routes above. |
| `Handler.log_message` | Silences per-request logging. |
