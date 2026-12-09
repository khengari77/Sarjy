# CI and quality gates

One GitHub Actions check workflow (`.github/workflows/checks.yml`), one scheduled watch
(`.github/workflows/readyz-watch.yml`, see below), two local Git hooks
(`.githooks/pre-commit`, `.githooks/pre-push`) and four shell wrappers under `scripts/`
(`check_quality.sh`, `check_types.sh`, `install_hooks.sh`, `run_push_tests.sh`).
This page states what each gate runs, what it protects, and what deliberately does not
exist in the repository.

[Back to the ops index](README.md)

## The workflow

`.github/workflows/checks.yml` is the only workflow that gates code. Its name is
`checks`. It runs on `pull_request` and on `push` to `main` only, so a PR commit is checked
once, not twice. A `concurrency` group per PR (or ref) cancels a branch's older run when a
newer commit arrives; runs on `main` are never cancelled. Three independent jobs run in
parallel on `ubuntu-24.04`: `python` and `web` (`timeout-minutes: 25` each) and `postgres`
(`timeout-minutes: 15`). Until 3 Dec `python` and `web` were one `checks` job of 9–14
minutes whose 15-minute limit cancelled about one run in three.

### Jobs `python` and `web`

Both run inside the `mcr.microsoft.com/playwright:v1.65.0-noble` container, `shell: bash`,
with the same toolchain: `actions/checkout@v4`, `astral-sh/setup-uv@v6` with cache,
`actions/setup-node@v4` Node 22, `uv sync --locked`, `pnpm/action-setup@v4` (10.32.1),
`pnpm --dir apps/web install --frozen-lockfile`. `python` needs Node because
`tests/test_web_accounts.py` drives the built web server; `web` needs Python because the
Playwright configs start the API (`uvicorn`) or `scripts/fake_api.py` from `.venv`.

`python`:

| Step | Command | What it gates |
|---|---|---|
| Lint/format | `uv run ruff check .`, `uv run ruff format --check .` | Python lint (including `ANN` in ty's scope) and formatting at the `pyproject.toml` settings. |
| Dead code | `uv run vulture apps/api/app/domain --min-confidence 90` | Unused domain code. |
| Types | `bash scripts/check_types.sh` | ty on `[tool.ty.src]`; warning output fails even at exit 0. |
| Import layers | `uv run lint-imports` with `PYTHONPATH=apps/api` | The `import-linter` contracts from `pyproject.toml`: domain is pure, services do not import routes, and the route/service/domain layering. |
| Web build | `pnpm --dir apps/web build` | The build `tests/test_web_accounts.py` needs. |
| Python tests | `uv run pytest -q -n auto` with `CI=true` | The whole default suite (SQLite settings, external boundaries mocked) on one pytest-xdist worker per core. |

`web`:

| Step | Command | What it gates |
|---|---|---|
| Web | `pnpm --dir apps/web lint`, `format:check`, `test:unit`, `check`, `build` | ESLint, Prettier, Vitest, `svelte-check`, production build. |
| Browser | `pnpm --dir apps/web test:browser` | Default Playwright suite. |
| Doors and proxy | `test:account`, `test:proxy`, then `test:deadline` | Account pages, the built-server proxy boundary, proxy deadlines. |
| Smoke options | `pnpm --dir apps/web test:smoke-setup` | Offline validation of the live smoke script's options. |

Any non-zero step fails the job; there is no `continue-on-error` anywhere in the file.

### Job `postgres`

An independent job with a `pgvector/pgvector:pg16` service on 5432 and a `pg_isready`
health check. Both `TEST_POSTGRES_URL` and `TEST_MEMORY_POSTGRES_URL` are defined at job
level so every step inherits them; steps that need a dedicated database override the value
locally.

| Step | Command | What it gates |
|---|---|---|
| Setup | `uv sync --locked`; a Python snippet creates the databases `migration_tests`, `memory_tests`, `integration_tests` | Fresh databases per run. |
| Regression environment configuration | `uv run python scripts/check_regression_env.py` | Both URLs are asyncpg URLs and Alembic has one head; it does not connect (the step comment says a bad database fails at the next step). |
| Migration preservation | `uv run pytest -q tests/test_migrations.py` against `migration_tests` | Migrations run and preserve data. |
| Prepare service databases | `uv run python -m alembic upgrade head` against `memory_tests` and `integration_tests` | The schema the next steps assume. |
| Dispatcher lease recovery | `tests/test_action_leases_postgres.py` | Lease recovery and fencing, with `REQUIRE_DAY2_INTEGRATION=1`. |
| Memory claim concurrency | `tests/test_memory_claims_postgres.py` | The write ledger's duplicate-request guarantee on a real database. |
| Wordle per-game concurrency | `tests/test_wordle_postgres.py` (`-v`) with `REQUIRE_WORDLE_POSTGRES=1` | `FOR UPDATE` game-row serialization, which SQLite cannot model. |
| Conversation delete fence | `tests/test_conversation_delete_postgres.py` (`-v`) | A delete waiting for a late worker write on a shared row lock. |
| Real vector and integration checks | an import smoke of `app.services.memory`, `app.services.context_operations`, `app.domain.weather_permissions`, then `test_memory_postgres.py`, `test_memory_capture_postgres.py`, `test_day2_integration.py`, `test_memory_transaction_boundary.py`, `test_tool_operations_postgres.py`, `test_context_bounded_retrieval.py` | pgvector and cross-service integration. |

The six steps that run a `*_postgres.py` module set `REQUIRE_DAY2_INTEGRATION=1`;
`tests/conftest.py` then fails the session on any skip (see [tests.md](tests.md)). The
"Migration preservation" step and the Alembic "Prepare service databases" step do not set
it. `tests/test_backfill_memory_terms_postgres.py` has no step here and runs only when a
developer supplies the URL locally.

## Scheduled watch: `readyz-watch`

`.github/workflows/readyz-watch.yml` gates nothing. Every 5 minutes, and on a manual run,
it calls `scripts/readyz_watch.sh` on the URL in the repository variable
`SARJY_WATCH_URL`, normally the live site's `/readyz`.

- **When the site counts as down:** 3 attempts, 20 s apart, must all fail.
- **Messages:** a Telegram message goes out (secrets `TELEGRAM_BOT_TOKEN`,
  `TELEGRAM_CHAT_ID`) only when the state changes: once when the site goes down, naming
  a full database disk, an unavailable database, an unresponsive API, no answer at all or
  the HTTP code,
  and once when it comes back.
- **Carried state:** the last state passes between runs in the Actions cache.
- **Failed send:** the run fails and the state stays unchanged, so the next run tries
  again.
- **Test message:** a manual run with `test_alert` also sends one.

CranL's own uptime monitors did not run, so this is the database alert.

## What gates what, in one table

| Gate | Where it runs | Protects |
|---|---|---|
| Pre-commit quality | `.githooks/pre-commit` → `scripts/check_quality.sh` | Formatting, lint, strict types on the staged tree; refuses to run when a Python/config change is unstaged. |
| Pre-push quality | `.githooks/pre-push` → `scripts/check_quality.sh` | The same three checks on the commit being pushed. |
| Pre-push tests | `.githooks/pre-push` → `scripts/run_push_tests.sh` | Only the pytest files affected by the pushed commits plus one frontend command; refuses dirty trees, untracked source files and refs other than `HEAD`. |
| CI `checks` | `.github/workflows/checks.yml` job `checks` | Everything above plus vulture, import layers, the full Python suite, the web build and every Playwright suite except the recording configuration (`test:videos`). |
| CI `postgres` | `.github/workflows/checks.yml` job `postgres` | Eight of the nine PostgreSQL-only test modules (all but `test_backfill_memory_terms_postgres.py`) and the migration path. |
| Review | `CONTRIBUTING.md` | Scope, evidence, final-SHA bug review; not automated. |

## Local hooks in detail

`.githooks/pre-commit` (9 lines): `cd` to the git root; if
`git diff --quiet -- '*.py' pyproject.toml uv.lock` is false it prints "Stage complete
Python/config changes before committing; quality checks must match the staged files." and
exits 1; otherwise runs `bash scripts/check_quality.sh`. It runs no tests.

`.githooks/pre-push` (11 lines): requires bash 4.4 (`BASH_VERSINFO`), `cd` to the git root,
runs `bash scripts/check_quality.sh </dev/null`, then `bash scripts/run_push_tests.sh`
which reads the ref lines from stdin.

`scripts/install_hooks.sh` sets `core.hooksPath=.githooks` only when that does not
overwrite a developer's own configuration or an existing hook file, and notes that the
setting also applies to linked worktrees.

`scripts/check_quality.sh` is Ruff check, Ruff format check, then
`scripts/check_types.sh`. `scripts/check_types.sh` runs
`uv run --locked ty check "$@"`, preserves ty's exit code and fails on any
warning line. The per-flag detail and the full selector rules are in
[scripts-quality.md](scripts-quality.md).

Hooks are bypassable: `CONTRIBUTING.md` says so explicitly ("Local hooks are bypassable
(`--no-verify` or not installing them), so they never replace CI or final-SHA review") and
lists what the hooks never run: `*_postgres.py`, `tests/test_web_accounts.py`, the browser/Playwright suites and the complete pytest suite.

## Review and merge convention (as the repository states it)

- `CONTRIBUTING.md` "Required agent workflow": one GitHub issue, one branch, one worktree
  per active issue; never work in the shared checkout; never reuse another agent's branch
  or touch `deploy/api`/`deploy/web`.
- `CONTRIBUTING.md` "Mandatory PR and review gate": authors must not merge their own PRs,
  push to `main`, enable auto-merge, deploy, or declare integration complete; the
  coordinator reviews the PR and the acceptance evidence first; "Passing CI is necessary
  but does not authorize merging".
- `CONTRIBUTING.md` "Final-commit bug review": every merge needs a written bug review tied
  to the exact final commit SHA, separate from test execution; changes after review
  invalidate approval.
- `deploy/api` and `deploy/web` are release branches; each carries a root `Dockerfile`
  copied from the matching `infra/` file. `CONTRIBUTING.md` forbids altering those branches
  or their worktrees, and no repository file automates promotion to them.
- `STYLE.md` states that GitHub cannot require status checks for this private repository
  under its account plan, so green CI is necessary but not enforced by the hosting
  platform. The repository contains no branch-protection configuration.

## What does not exist

- **No `.pre-commit-config.yaml`/`.yml`.** Local enforcement is the plain shell hooks in
  `.githooks/` installed by `scripts/install_hooks.sh`; the `pre-commit` framework is not a
  dependency in `pyproject.toml`.
- **No merge-when-green helper, bot, label rule or auto-merge script.** `CONTRIBUTING.md`
  forbids enabling auto-merge; merging is a coordinator decision after the final-SHA
  review.
- **No deployment automation.** Nothing in the repository promotes `main` to `deploy/api`
  or `deploy/web`, builds either image, or deploys the worker. The release branches, images
  and generated worker context are described in [infra-and-deploy.md](infra-and-deploy.md).
- **No release workflow.** The only scheduled workflow is `readyz-watch`, which alerts and
  gates nothing.
- **No coverage upload, benchmark job, mutation job or doc-coverage job.**
  `scripts/docs_coverage.py` is run by people, not CI.
- **No property/mutation tooling beyond Hypothesis.** `docs/ci-behavioral-regressions.md`
  states that fast-check, mutmut and Stryker are not in the dependencies or the CI
  configuration; only the Hypothesis backend property tests run.
- **No per-check status gating on GitHub.** Only the written convention above.
