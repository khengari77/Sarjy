# Scripts: index

Every Python and shell script under `scripts/` at the repository root, plus the phrase
fixture and the diagnostics case file. Each entry names the document that describes its
flags, inputs, outputs, environment variables, symbol inventory and whether it spends
money or touches a hosted service.

[Back to the ops index](README.md)

## Where each script is documented

| Path | What it does in one line | Money / hosted | Documented in |
|---|---|---|---|
| `scripts/check_quality.sh` | Ruff check, Ruff format check, then the ty wrapper. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/check_types.sh` | ty type check, warnings are errors. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/install_hooks.sh` | Points `core.hooksPath` at `.githooks` without clobbering existing hooks. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/run_push_tests.sh` | Pre-push safety checks, change-set computation, selected pytest and one web command. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/select_tests.py` | Pure changed-path -> pytest files / web sources / full-unit flag selector. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/docs_coverage.py` | Documentation coverage table and gap list. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/diagnose_resources.py` | Opt-in `ResourceWarning` attribution with `tracemalloc`. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/diagnostics/test_resource_diagnostic_cases.py` | Deliberate-leak cases used only by the previous script. | No | [scripts-quality.md](scripts-quality.md) |
| `scripts/export_contracts.py` | Regenerates `packages/contracts/openapi.json`. | No | [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) |
| `scripts/check_contracts_drift.py` | Fails when the committed contract differs from the app. | No | [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) |
| `scripts/prepare_worker_deployment.py` | Builds the source-only LiveKit worker context under `artifacts/`. | No (output is deployed by hand) | [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) |
| `scripts/check_regression_env.py` | Offline preflight for the PostgreSQL CI job and a single Alembic head. | No | [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) |
| `scripts/fake_api.py` | Fake upstream for the proxy Playwright suites. | No | [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md) |
| `scripts/backfill_memory_terms.py` | Idempotent `memory_terms` backfill after the migration. | Writes the configured database | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/reconcile_voice_sessions.py` | Bounded cleanup/reconciliation of terminal voice sessions. | Deletes LiveKit rooms; no inference spend | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/turn_latency_report.py` | Read-only p50/p95/p99 report from `turn_metrics`. | Read-only database access | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/turn_timeline.py` | ASCII/HTML per-turn latency timelines from JSONL. | No | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/latency_charts.py` | Self-contained SVG latency charts from the history JSON. | No | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/generate_greetings.py` | Pre-renders greeting MP3s; dry run by default. | **Spends money** with `--live` | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/jev_answer_eval.py` | Live Jev yes/no/other answer evaluation, before (exact words) and after, plus paired latency. | **Quota** Jev calls | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/jev_memory_eval.py` | Live Jev `memory_op` evaluation. | **Quota** Jev calls | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/jev_observer_eval.py` | Live Jev background-observer evaluation (save/skip). | **Quota** Jev calls | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/jev_contradiction_eval.py` | Live Jev contradiction evaluation (replace or keep), before/after numbers. | **Quota** Jev calls | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/jev_ui_eval.py` | Live Jev UI-command evaluation with a JSON report. | **Quota** Jev calls | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/build_wordle_round_words.py` | Rebuilds `apps/api/app/data/wordle_round_words.txt` (the random-round answers) from the hint words. | Writes the data file | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/build_wordle_hint_words.py` | Rebuilds `apps/api/app/data/wordle_hint_words.txt` (the everyday allowed words, wordfreq Zipf >= 3.0). | Writes the data file; needs `--with wordfreq==3.1.1` | [scripts-data-and-operations.md](scripts-data-and-operations.md) |
| `scripts/jev_wordle_eval.py` | In-game Wordle intent: grammar (before) vs Jev's game question (after). | **Quota** Jev calls (none with `--grammar-only`) | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/memory_policy_baseline.py` | Offline memory-policy baseline report. | No | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/profile_turn.py` | In-process CPU profile of turn start on a seeded SQLite database. | No | [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md) |
| `scripts/voice_latency_probe.py` | Phrase WAV synthesis, live LiveKit probe, offline report. | **Spends money** with `--live` | [scripts-voice-latency.md](scripts-voice-latency.md) |
| `scripts/voice_latency_stats.py` | Pure statistics and turn decisions for the probe. | No | [scripts-voice-latency.md](scripts-voice-latency.md) |
| `scripts/voice_latency_phrases.json` | The 20 probe phrases (`id`, `category`, `text`). | No | [scripts-voice-latency.md](scripts-voice-latency.md) |

Every script is run from the repository root with `uv run python scripts/<name>.py` (or
`bash scripts/<name>.sh`), except where a document gives a longer command with an inline
environment variable. `scripts/diagnostics/test_resource_diagnostic_cases.py` is a pytest
target and `scripts/voice_latency_stats.py` is an imported library, so neither has a CLI.
`sys.path` is inserted for `apps/api` by each Python script that imports the application,
except the Jev evaluation scripts: `scripts/jev_memory_eval.py`, `scripts/jev_observer_eval.py`, `scripts/jev_contradiction_eval.py`
(whose docstrings ask for it) and `scripts/jev_ui_eval.py` all import `app.*` at module level and therefore need
`PYTHONPATH=apps/api`. No script sets it itself.

## Reading order

- Local gate and what the hooks run: [scripts-quality.md](scripts-quality.md).
- Contract regeneration, the worker build context, the fake upstream: [scripts-contracts-and-deploy.md](scripts-contracts-and-deploy.md).
- Database and reporting tools: [scripts-data-and-operations.md](scripts-data-and-operations.md).
- Paid/manual benchmarks and evaluations: [scripts-benchmarks-and-evals.md](scripts-benchmarks-and-evals.md).
- The voice latency probe: [scripts-voice-latency.md](scripts-voice-latency.md).
