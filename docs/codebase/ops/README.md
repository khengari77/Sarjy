# Operations: scripts, tests, CI, infrastructure, environment

This area documents everything around the application code: the root `scripts/`, the
pytest and browser test suites, the GitHub Actions workflow and local Git hooks, the
Docker/deployment story, the environment-variable surface of the API, worker and web app,
and the toolchain the contributor rules point at. Every statement is traceable to a file in
the repository; where the repository does not describe something, the page says so.

## Files in this area

| Document | What it covers |
|---|---|
| [scripts.md](scripts.md) | Index of every root script with one-line purpose and the money/hosted-service flag. |
| [scripts-quality.md](scripts-quality.md) | `check_quality.sh`, `check_types.sh`, `install_hooks.sh`, `run_push_tests.sh`, `select_tests.py`, `docs_coverage.py`, `diagnose_resources.py`, `diagnostics/`. |
| [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) | `export_contracts.py`, `check_contracts_drift.py`, `prepare_worker_deployment.py`, `check_regression_env.py`, `fake_api.py`. |
| [scripts-data-and-operations.md](scripts-data-and-operations.md) | `backfill_memory_terms.py`, `compare_databases.py`, `reconcile_voice_sessions.py`, `turn_latency_report.py`, `turn_timeline.py`, `latency_charts.py`. |
| [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) | `generate_greetings.py`, `jev_memory_eval.py`, `jev_ui_eval.py`, `memory_policy_baseline.py`, `profile_turn.py`, `jev_observer_eval.py`, `jev_contradiction_eval.py`. |
| [scripts-voice-latency.md](scripts-voice-latency.md) | `voice_latency_probe.py`, `voice_latency_stats.py`, `voice_latency_phrases.json`. |
| [tests.md](tests.md) | Test layout, run commands, families, PostgreSQL twins, fixtures, Vitest and Playwright matrices, how the hooks choose tests. |
| [ci-and-quality.md](ci-and-quality.md) | The two CI jobs, local hooks, quality wrappers, what gates what, the review/merge convention, and what does not exist. |
| [infra-and-deploy.md](infra-and-deploy.md) | The Dockerfiles (including the web image with its private API), Compose, `.dockerignore`, `deploy/api`/`deploy/web`, worker packaging, and the gaps in the repository's deploy description. |
| [environment-variables.md](environment-variables.md) | Every variable read by the API, worker and web app, with defaults, secrecy and feature gating, plus the two flagged coverage lists. |
| [tooling.md](tooling.md) | uv/Node/pnpm versions, `pyproject.toml` settings, Alembic, the web scripts, and a short summary linking `CONTRIBUTING.md` and `STYLE.md`. |

## From a branch to a hosted deploy

Only the hops below exist in the repository. Each is documented by the file named in the
label; no other promotion or deployment automation exists.

```mermaid
flowchart TD
  A["worktree branch\n(CONTRIBUTING.md)"] --> B["commit\n.githooks/pre-commit\n-> scripts/check_quality.sh"]
  B --> C["push\n.githooks/pre-push\n-> check_quality.sh\n-> scripts/run_push_tests.sh"]
  C --> D["push / pull request\n.github/workflows/checks.yml\njobs: checks, postgres"]
  D --> E["review + final-SHA bug review\nCONTRIBUTING.md"]
  E --> F["main\n(coordinator merges)"]
  F --> G["deploy/api\nrelease branch\nroot Dockerfile copy"]
  G --> H["API build\ndeploy/api root Dockerfile\n(copy of infra/api.Dockerfile), port 8000"]
  H --> I["verify the API"]
  I --> J["deploy/web\nsame commit"]
  J --> K["web build\ndeploy/web root Dockerfile\n(copy of infra/web-api.Dockerfile:\nweb + private API), port 3000"]
  F --> L["scripts/prepare_worker_deployment.py"]
  L --> M["artifacts/deployment/worker\nDockerfile = infra/agent.Dockerfile"]
  M --> N["LiveKit Build\n(worker)"]
  H --> O["Supabase PostgreSQL\nalembic upgrade head\nbefore startup"]
```

| Hop | Documented in |
|---|---|
| Branch/worktree discipline | [`CONTRIBUTING.md`](../../../CONTRIBUTING.md) |
| Commit -> quality gate | [`.githooks/pre-commit`](../../../.githooks/pre-commit), [`scripts/check_quality.sh`](../../../scripts/check_quality.sh), [`STYLE.md`](../../../STYLE.md) |
| Push -> quality gate plus selected tests | [`.githooks/pre-push`](../../../.githooks/pre-push), [`scripts/run_push_tests.sh`](../../../scripts/run_push_tests.sh), [`scripts/select_tests.py`](../../../scripts/select_tests.py) |
| Push/PR -> CI | [`.github/workflows/checks.yml`](../../../.github/workflows/checks.yml) |
| Review before merge | [`CONTRIBUTING.md`](../../../CONTRIBUTING.md) ("Mandatory PR and review gate", "Final-commit bug review") |
| `deploy/api` and `deploy/web` release branches; each root `Dockerfile` is a copy of its `infra/` counterpart (`infra/web-api.Dockerfile` for the web) | `git show deploy/api:Dockerfile`, `git show deploy/web:Dockerfile`, [`CONTRIBUTING.md`](../../../CONTRIBUTING.md) ("Required agent workflow") |
| Worker context -> LiveKit Build; secrets injected through LiveKit | [`scripts/prepare_worker_deployment.py`](../../../scripts/prepare_worker_deployment.py), [`infra/agent.Dockerfile`](../../../infra/agent.Dockerfile) |
| Migration before API startup, `COOKIE_SECURE=true` in production | [`infra/api.Dockerfile`](../../../infra/api.Dockerfile), [`alembic.ini`](../../../alembic.ini), [`apps/api/app/config.py`](../../../apps/api/app/config.py) |

What the picture omits because the repository does not contain it: any CranL app
specification, any LiveKit configuration file, any Supabase schema, any deploy script or CI
deploy job, and any automatic rollback. See
[infra-and-deploy.md](infra-and-deploy.md).

## Reading order for a new engineer

1. [ci-and-quality.md](ci-and-quality.md) — what will run when you commit and push.
2. [scripts-quality.md](scripts-quality.md) — why a push selected the tests it did.
3. [tests.md](tests.md) — how to run a family by hand, including PostgreSQL.
4. [environment-variables.md](environment-variables.md) — which switch turns a feature on.
5. [infra-and-deploy.md](infra-and-deploy.md) — what a release actually changes.
