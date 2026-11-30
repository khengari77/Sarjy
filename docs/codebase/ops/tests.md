# Tests

Python tests live in one repository-root `tests/` directory; there is no
`apps/api/tests` or `services/voice-agent/tests`. The web app has its own Vitest unit
tests under `apps/web/src/**` and Playwright browser tests under `apps/web/test/`. This page
maps each family, the commands that run it, and the harnesses and environment names it
needs; the selector and pre-push behaviour are described in
[scripts-quality.md](scripts-quality.md).

[Back to the ops index](README.md)

## Layout and discovery

- `tests/` holds 151 Python files: 148 top-level `test_*.py` modules, `tests/conftest.py`,
  `tests/alembic_runner.py` and `tests/sim/wordle_sim.py`. There is no `__init__.py`.
- Discovery and import paths come from `pyproject.toml`:
  `testpaths = ["tests"]`, `pythonpath = ["apps/api", "services/voice-agent"]`,
  `filterwarnings = ["error"]` and a `norecursedirs` list that excludes `artifacts`,
  `.hypothesis`, `node_modules` and `build`. The two `pythonpath` entries are why worker
  modules (`main`, `generation`, `provider_factory`, ...) import as top-level modules in
  tests.
- Warnings are errors. A new warning fails the suite rather than printing.
- No custom pytest markers are registered or used; the suite uses only `parametrize`,
  `skipif` and `usefixtures`. Integration tests are gated by environment variables, not
  markers.

## Run commands

```sh
uv sync --locked
uv run pytest -q                                   # full SQLite/default suite
uv run pytest -q tests/test_worker_commands.py     # one module
TEST_POSTGRES_URL='postgresql+asyncpg://...' uv run pytest -q tests/test_migrations.py

pnpm --dir apps/web install --frozen-lockfile
pnpm --dir apps/web test:unit                      # svelte-kit sync && vitest run
pnpm --dir apps/web check                          # svelte-check
pnpm --dir apps/web exec playwright install chromium
flock /tmp/sarjy-browser-tests.lock pnpm --dir apps/web test:browser
```

`CONTRIBUTING.md` reserves ports 8000 and 4173 for browser tests and requires the machine
wide `flock /tmp/sarjy-browser-tests.lock` around them. `CONTRIBUTING.md`
("Scope, contracts and testing") lists the core commands.

## Python families and what they pin

| Family | Files (patterns) | What is pinned |
|---|---|---|
| Memory | `test_memory*.py` (28), `test_temporary_memory.py`, `test_forget_leak.py`, `test_restatement.py`, `test_voice_memory_exclusion.py`, `test_backfill_memory_terms*.py` | Capture and consent, auto-save, propose/confirm/undo journal, visibility (hide/delete/tombstone), conversation-scoped vs permanent scope, lexical terms and search, pgvector retrieval, write-request claims, erasure locks, conversation-delete scrubbing, backfill idempotency, policy laws and fixture honesty. |
| Context | 11 `test_context*.py` plus `test_turn_context_receipt.py` | Bounded retrieval, exclusion policy, provider budget and trust, context blocks and retraction, snapshots, per-turn receipt and diff. |
| Worker / voice agent | 19 `test_worker_*.py`, plus `test_held_stream.py`, `test_endpointing.py`, `test_generation.py`, `test_preempt.py`, `test_reassurance.py`, `test_speech_budget.py`, `test_prefix_stability.py`, `test_provider_*.py` | Command bypass, early/preemptive replies, fallback through the real SDK adapter, held-stream reveal, budget reservation before generation and tool continuations, Deepgram speaking speed, warm-up, memory/Wordle tools, worker packaging, lifecycle/connections and timing stages. |
| Request bounds and caps | `test_request_bounds.py`; cases in `test_properties.py` and `test_session_lifecycle.py` | `test_request_bounds.py` builds a worst-case full context (4-byte text, largest tool result, every tool schema, about 157 KB) and requires it to pass the 192,000-byte DeepSeek guard. `test_properties.py` has `test_no_system_wide_cap_always_admits_a_new_owner` and `test_a_configured_cap_refuses_exactly_the_call_past_it`. `test_session_lifecycle.py` has `test_call_length_and_the_livekit_token_both_follow_call_max_minutes`. |
| Wordle | 8 `test_wordle_*.py` | Domain rules and source fetch, API secrecy/idempotency/isolation, migrations, lifecycle, worker tools, PostgreSQL per-game `FOR UPDATE`. |
| Commands, routing, actions | `test_command_phrasing.py`, `test_command_statements.py`, `test_finalized_commands.py`, `test_early_classification.py`, `test_jev_routing.py`, `test_jev_ui_commands.py`, `test_voice_ui_commands.py`, `test_action*.py`, `test_actions.py`, `test_policy.py` | Exact vs conversational command parsing, the finalized-utterance seam, Jev routing and UI classification, action parse/validation/transactions, dispatcher leases and fencing. |
| Budget and spend | `test_budget*.py`, `test_deepseek_budget.py`, `test_deepgram_tts.py`, `test_worker_budget.py`, `test_worker_prepaid_generation.py`, `test_worker_tool_reservation.py`, `test_usage_window.py`, `test_worker_usage.py` | Per-user usage window (Sarjy-token cost, atomic charge and rollover, turn-start 429, `GET /v1/usage`, worker refusal line and `usage_calls` upload), daily ledger reservations, the `GLOBAL_LIMITS_ENABLED` switch, DeepSeek/OpenAI/Deepgram guards, transaction isolation, per-provider accounting. |
| Voice, session, UI commands | `test_voice*.py`, `test_session_lifecycle.py`, `test_intro*.py`, `test_onboarding.py`, `test_accounts.py` | First-run onboarding checklist (`/v1/onboarding` ticks, skip, unknown-step 404, intro gating), voice catalog and allowlist, Aura-2 language refusal, voice UI commands, session lifecycle and cleanup, greeting delivery, identity/account admission. |
| Help phrases | `test_command_phrases.py` | Every phrase in `packages/contracts/command-phrases.json` (kinds `exact`, `voice`, `remember`, `forget`, `undo`, `conversational`) runs through the real parsers; every section has English and Arabic labels; "What do you remember?" is deliberately unlisted because it matches `MEMORY_SEARCH_UNSUPPORTED`. |
| Web boundary | `test_web_access.py`, `test_web_accounts.py`, `test_development_access.py`, `test_reviewer_access.py` | The proxied production web server boundary, token/reviewer/account doors, limits. |
| Platform and quality | `test_architecture.py`, `test_contracts.py`, `test_contracts_drift.py`, `test_documentation.py`, `test_test_configuration.py`, `test_select_tests.py`, `test_quality_hooks.py`, `test_regression_env.py`, `test_resource_*.py`, `test_worker_packaging.py`, `test_secret_comparison.py`, `test_db_diagnostic.py`, `test_server_timing.py`, `test_functional_core.py`, `test_properties.py` | Import layers, contract drift, local doc links and retired status phrases, pytest discovery, the pre-push selector and hooks, offline CI preflight, resource lifetimes, the worker build context, constant-time secret comparison, statement timing. |
| Script logic | `test_day2_routing_benchmark.py`, `test_greeting_assets.py`, `test_jev_ui_eval_report.py`, `test_latency_charts.py`, `test_memory_policy_cases.py`, `test_turn_latency_report.py`, `test_turn_timeline.py`, `test_voice_latency_probe_guard.py`, `test_voice_latency_stats.py` | The pure logic and offline guards of the scripts documented in this area. |

`tests/test_documentation.py` is worth knowing when editing markdown: it walks every `.md`
file in the repository (excluding `.git`, `.venv`, `node_modules`, `artifacts`,
`.svelte-kit`, `build`, `test-results`, `__pycache__`), requires every relative link target
to exist, and rejects a small list of retired status phrases.

## PostgreSQL twin tests (`*_postgres.py`)

Nine modules exist because SQLite cannot model the guarantee under test; each skips when
its URL is unset, and the CI steps that run them set `REQUIRE_DAY2_INTEGRATION=1` so a skip
fails the job:

| File | Why it needs real PostgreSQL |
|---|---|
| `tests/test_wordle_postgres.py` | `SELECT ... FOR UPDATE` game-row serialization is a no-op on SQLite. |
| `tests/test_conversation_delete_postgres.py` | A delete must wait for a late worker write on a shared row lock; SQLite ignores row locks. |
| `tests/test_memory_claims_postgres.py` | Duplicate-request identity and one delivery for the write ledger. |
| `tests/test_action_leases_postgres.py` | Dispatcher lease recovery and fencing; concurrent `services/usage.charge` calls at the window edge lose no update. |
| `tests/test_memory_postgres.py` | Real pgvector and concurrent-version acceptance. |
| `tests/test_memory_capture_postgres.py` | Capture guarantees under concurrent versions. |
| `tests/test_tool_operations_postgres.py` | Tool-operation transactions on the real engine. |
| `tests/test_backfill_memory_terms_postgres.py` | The backfill script against PostgreSQL conflict handling and owner locks. |
| `tests/test_reviewer_access_postgres.py` | Invitation admission concurrency. |

How the skip becomes a gate: each module skips when its URL is unset, but
`tests/conftest.py` records every skipped test when `REQUIRE_DAY2_INTEGRATION=1` and turns
any skip into a failed session at `pytest_sessionfinish`; `pytest_configure` raises a
`UsageError` when that variable is set and either
`TEST_POSTGRES_URL`/`TEST_MEMORY_POSTGRES_URL` is missing. `tests/test_wordle_postgres.py`
additionally raises when `REQUIRE_WORDLE_POSTGRES=1` and its URL is empty. In the CI
`checks` job no PostgreSQL URL is set, so these modules skip there; only the `postgres` job
runs them (see [ci-and-quality.md](ci-and-quality.md)). `test_backfill_memory_terms_postgres.py`
has no dedicated CI step, so it only runs when a developer supplies `TEST_POSTGRES_URL`
locally.

## Fixtures and harnesses

- `tests/conftest.py` is the only root conftest: the two hooks above, plus skip recording.
- `tests/alembic_runner.py` runs Alembic in-process for migration tests. It sets
  `DATABASE_URL` around each command, runs on a worker thread when an event loop is already
  running (because `migrations/env.py` calls `asyncio.run`) and fails with `TimeoutError`
  after `COMMAND_TIMEOUT_SECONDS = 120`.
- Fake providers live in ordinary test modules, not a shared conftest: `FakeEmbedder` in
  `tests/test_memory.py` and `tests/test_context_workflow.py`, `FixtureSource` in
  `tests/test_wordle_source.py`; `tests/sim/wordle_sim.py` imports both.
- Data fixtures under `tests/fixtures/`: `day2_routing_cases.json`,
  `jev_memory_live_cases.json`, `jev_ui_live_cases.json`, `memory_policy_cases.json`,
  `memory_recall_cases.json`.
- `tests/sim/wordle_sim.py` is not a pytest module (no `test_` prefix). It drives
  `SarjyAgent` with the real DeepSeek provider and spends money, so it is run by hand
  (`uv run python tests/sim/wordle_sim.py --games N --seed N --label TEXT`) and gated by a
  persistent counter in `<repo-parent>/.wordle-sim-games.json` with `HARD_CAP = 100`. It
  reads `DEEPSEEK_API_KEY` with `dotenv_values` from a hard-coded absolute `.env` path
  outside the repository, so it is machine-specific.

## Environment names used by tests

`TEST_POSTGRES_URL`, `TEST_MEMORY_POSTGRES_URL`, `REQUIRE_DAY2_INTEGRATION`,
`REQUIRE_WORDLE_POSTGRES`, `CI`, and `SARJY_LOG_STATEMENTS` (one statement-logging test).
The Playwright configurations add names for the servers they start, listed below.

## Web unit tests (Vitest)

- `apps/web/vitest.config.ts`: `environment: 'node'`,
  `include: ['src/**/*.test.ts']`, and the Svelte plugin so `*.svelte.ts` rune modules
  (the memory explorer's state class) can be unit-tested.
- 89 test files under `apps/web/src`, concentrated in `voice`, `auth`, `audio`, `wordle`,
  `orb`, `memory`, `commands`, `context` and `chat`, plus proxy/api/reviewer helpers.
- Commands: `pnpm --dir apps/web test:unit` (runs `svelte-kit sync` first), or
  `pnpm --dir apps/web exec vitest related --run --passWithNoTests <paths>` for the
  pre-push selection.
- The onboarding reducer and store: `src/lib/onboarding/onboarding.test.ts` and
  `onboarding.svelte.test.ts`. The browser flow: `apps/web/test/onboarding.spec.ts`.

## Browser tests (Playwright)

`apps/web/test/` holds 43 `*.spec.ts` files plus `proxy.deadline.ts`,
`proxy.security.ts`, `memory-harness.ts` and seven harnesses under `test/support/`.
`apps/web/playwright.config.ts` uses `testDir: 'test'`, ignores
`account-form.spec.ts`, `auth.spec.ts`, `auth-expired.spec.ts` and `auth-prod.spec.ts`,
starts the API with
`../../.venv/bin/uvicorn app.main:create_app --factory --app-dir ../api` on 8000 against
SQLite `browser-test.db` (all provider keys empty, `COOKIE_SECURE=false`,
`DEVELOPMENT_PROTECTED=false`) and `npm run dev -- --host 127.0.0.1 --port 4173` with
`API_INTERNAL_URL=http://127.0.0.1:8000`.

| Config | Script | Port | Notes |
|---|---|---|---|
| `playwright.config.ts` | `test:browser` | 4173 (API 8000) | Default suite. |
| `playwright.account.config.ts` | `test:account` | account pages | Account-mode specs excluded from the default suite. |
| `playwright.auth.config.ts` | `test:auth` (first of three) | reviewer token door | Reviewer gate, dev server. |
| `playwright.auth-expired.config.ts` | `test:auth` (second) | expired access | Deadline/expiry behaviour. |
| `playwright.auth-prod.config.ts` | `test:auth` (third), `test:auth:prod` | 4181 | Built `node server.js`, `ORIGIN=http://localhost:4181`. |
| `playwright.deadline.config.ts` | `test:deadline` | 4174 (fake upstream 8010) | `scripts/fake_api.py` with `FAKE_API_DELAY=20`. |
| `playwright.proxy.config.ts` | `test:proxy` | 4175 (fake upstream 8011) | Built `node build/index.js`, `FAKE_API_DELAY=0`, `WEB_SERVICE_SECRET`, `HOST`, `PORT`, `ORIGIN`. |
| `playwright.recording.config.ts` | `test:videos` | 4180 (API 8001) | Recording of selected specs, `--workers 1`. |

`test:smoke-setup` is not Playwright: it runs
`node --test scripts/live-smoke-setup.test.mjs` offline to check the live smoke script's
option validation.

Playwright environment names (names only): `DATABASE_URL`, `COOKIE_SECURE`,
`DEVELOPMENT_PROTECTED`, `OPENAI_API_KEY`, `DEEPGRAM_API_KEY`, `DEEPSEEK_API_KEY`,
`LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `AGENT_SERVICE_SECRET`, `API_INTERNAL_URL`,
`WEB_SERVICE_SECRET`, `REVIEW_ACCESS_*`, `SESSION_SECRET`, `ACCOUNT_ACCESS_ENABLED`,
`ADDRESS_HEADER`, `ORIGIN`, `HOST`, `PORT`, `PROXY_PORT`, `FAKE_API_PORT`,
`FAKE_API_DELAY`. `PLAYWRIGHT_BROWSERS_PATH` is read by Playwright itself, and
`apps/web/scripts/live-smoke-setup.test.mjs` sets it to a nonexistent path to keep that
offline test from launching a browser.

## How the hooks choose tests

`scripts/run_push_tests.sh` feeds the pushed change set to `scripts/select_tests.py` and
runs only the selected pytest files plus one frontend command. The exclusions that matter
for coverage are deliberate and stated in `CONTRIBUTING.md`: `*_postgres.py`,
`tests/test_web_access.py`, `tests/test_web_accounts.py`, the Playwright suites and the
full pytest suite are never selected by the hook and run only in CI. The full rule set is
in [scripts-quality.md](scripts-quality.md).
