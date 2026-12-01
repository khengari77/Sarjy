# Dead-code report (30 Nov 2026)

Base: `main` at `c42f73e`. Every verdict below comes from evidence I produced by running something: static analysis, the test suite under coverage, a request trace, seven days of production request logs, the production environment's variable names and read-only queries on the production database. Earlier reviews were done by reading code, so their claims were treated as hypotheses. Where they turned out wrong, this report says so.

**Verdicts**
- **Dead:** nothing in the product reaches it. Safe to remove.
- **Alive:** something real uses it, named here.
- **Owner:** removing it changes something a user can reach, or the code first landed on or after 23 Nov and is not in the owner's cleanup map. The #287 rule still applies to that.

## Evidence sources

| Source | Command or query | Result |
|---|---|---|
| Python static analysis | `uv run vulture apps/api/app services/voice-agent scripts --min-confidence 60` | 271 hits. 219 are FastAPI handlers, Pydantic validators and model fields, which are framework-reached. 52 functions, classes or methods are left, each checked with `git grep` below. |
| Web static analysis | `npx knip@5` with the SvelteKit route entries and a Svelte script compiler, once with tests as entries and once without | 5 unused files and 21 unused exports, listed below. |
| Python coverage | `coverage run --branch -m pytest` over the whole suite | See [Coverage](#coverage). |
| Local request trace | The real API wrapped in a request logger (local only, not committed), driven by the full browser Playwright suite | 943 requests over 13 routes. Weak evidence: most browser specs mock the API in the page, and 48 of 227 tests failed under heavy CPU load. Used only as a secondary signal. |
| Production requests | CranL request log for `sarjy-api-dev`, last 7 days (log starts 23 Nov), per route | 18,368 requests. Per-route counts are quoted below. |
| Production configuration | CranL env names for the API and web apps (values masked) | Listed in [Configuration](#configuration). |
| Production data | Read-only SQL on Supabase | Quoted per item. |

## 1. Reviewer access: invitations, the shared-token door, Basic auth

**Verdict: dead.** Removed in the reviewer-access PR, as the owner decided (#211 and #220 replaced it).

Evidence:
- **Web door:** production web runs `DEVELOPMENT_PROTECTED` and `ACCOUNT_ACCESS_ENABLED` both true. In `apps/web/src/hooks.server.ts` the `handle` hook returns `accountGate(...)` before any token or reviewer check, so the door code is unreachable there.
- **API:** production has `REVIEWER_ACCESS_ENABLED=false`, so neither the reviewer routes nor the gate are registered.
- **Requests:** one reviewer request in 7 days, `POST /v1/reviewer/session` answering 401 on 24 Nov.
- **Data:** `reviewer_invitations` holds 28 rows, and 12 of 33 `identities` rows have an `invitation_id`. Nothing can admit through them any more.
- **Basic auth:** `DEVELOPMENT_USER` and `DEVELOPMENT_PASSWORD` were only declared in `apps/web/src/env.ts`, and no code read them.

Corrections to the cleanup map:
- **`rate-limit.ts` and `session.ts`:** account sign-in does not use them. Their only importers were the token door, the root layout's token exchange and the token form action, and the account limits live in the API. Both are dead.
- **`SESSION_SECRET`:** the map said keep it. Its only reader was the token-door guard, so it is dead. `ADDRESS_HEADER` and `XFF_DEPTH` stay, because adapter-node reads them (`handler.js`).
- **The helper dependency:** `tests/test_web_accounts.py` imported `_free_port` and `_require_build` from `tests/test_web_access.py`, the file the map said to delete. The helpers had to move first.
- **Logout coverage:** account-mode logout already has an end-to-end test, `tests/test_web_accounts.py::test_sign_up_use_sign_out_and_sign_in_again`. The token-door Playwright logout tests asserted the token door itself.
- **Root-path test:** `test_root_path_prefix_does_not_bypass_the_reviewer_gate` guarded the shared `_route_path` helper, so it was ported to the account gate, not dropped.
- **Messages:** `apps/web/src/lib/auth/messages.ts` (`GENERIC_ACCESS_ERROR`, the token-door copy) had no importer after the door went.
- **Issues:** #75, #76 and #77 were already closed. #205 stays open: the owner is fixing its Confirm-email setting by hand, so the PR references it and does not close it.

## 2. OpenAI as a generation model

**Verdict: dead** under the owner's DeepSeek-only rule. It is removed in the OpenAI PR; embeddings stay.

Evidence:
- **Configuration:** production `DEFAULT_LLM_PROVIDER` is `deepseek_direct`, and no stored pipeline can select OpenAI generation for a new call.
- **Data:** 7 `voice_sessions` rows name `openai_direct`. All of them are ended or failed, and the last one expired on 13 Nov. The worker reads a pipeline only for a live session.
- **Static:** `git grep "openai_direct|gpt-6-luna"` finds them in 6 product files, 1 script (`scripts/check_openai.py`) and 33 test files.

Kept: `OPENAI_API_KEY`, `OpenAIEmbedder` and the "openai" budget bucket that embeddings reserve against.

## 3. Small leftovers

**Verdict: dead.** They are removed in the small-leftovers PR.

| Item | Evidence |
|---|---|
| `GET /v1/pipelines/providers`, `POST /v1/pipelines/validate` | No caller in `apps/web/src` or `services/`, and 0 production requests in 7 days. `validate_pipeline` stays: `routes/voice.py` uses it. |
| `tts_credential_key` (`services/pipeline_settings.py`) | Its only caller was the providers route. |
| Day 1 and Day 2 delivery docs, `execution_checklist_v5.md`, `day2-fallback-tool-operations.md`, the v4 Arabic-speech plan | One-off records of the 12–15 Nov runs, or documentation of the deleted `fallback.py`. The only references were each other, `CONTRIBUTING.md` and one selector test fixture. |
| ElevenLabs lines in `tests/test_deepgram_tts.py` | No ElevenLabs code is left. The "fallback for a saved ElevenLabs path" test exercises a generic fallback: `build_tts` falls back for any non-Deepgram choice. So it was kept, with a neutral provider name. |

## 4. More candidates found by the tools

| Candidate | Evidence | First on main | Verdict |
|---|---|---|---|
| `apps/web/src/lib/memory/ExclusionReview.svelte`, `ExclusionOutcome.svelte`, `ContextDiff.svelte` | knip: no importer, with or without tests as entries. `git grep`: only each other and `context.ts`. | 14 Nov | **Dead** (the web orphans PR) |
| `apps/web/src/lib/context/ContextReceiptPanel.svelte` | knip: no importer. The "What Sarjy saw" inspector (#372, 30 Nov) replaced it. | 25 Nov | **Owner**: recent, not in the map. Recommend removal. |
| `confirmExclusion`, `undoExclusion` (`lib/memory/memory.ts`) | Defined and never called. They wrap `POST .../context/confirm` and `.../context/undo`, which had 0 production requests in 7 days. | before 23 Nov | **Owner**: the web half of #287 D2, the context confirm and undo API. |
| `storeCaptions` (`lib/preferences.ts`) | Defined and never called. | 14 Nov | **Dead** |
| `apps/web/src/env.ts` | knip reports it unused, but it is SvelteKit's `defineEnvVars` schema file, loaded by the framework. | — | **Alive** (false positive) |
| `GET/POST /v1/conversations/{id}/memory-proposal[/decision]` (with a dash) | No web caller; the web uses `memory/proposal` (with a slash). 0 production requests in 7 days, against about 20 for the slash form. | 27 Nov | **Owner**: recent. The slash routes (29 Nov) replaced them. Recommend removal. |
| `POST /internal/agent/memory/auto` | The worker never calls it, and it had 0 production requests in 7 days. The observer (`memory/observe`) took over automatic saving. | 25 Nov | **Owner**: recent. Recommend removal with its tests. |
| `POST /internal/wordle/refresh` | No caller in the repo, and 0 production requests in 7 days. The API refreshes the puzzle in its own `wordle_refresh_loop`. | 14 Nov | **Owner**: Wordle is live in production. It may be an operator hook; recommend removal. |
| `POST /v1/actions` | No web caller and 0 production requests. The map says the web voice-command harness and 15 test files use it. | — | **Owner**: dev harness only. Keep unless the harness goes. |
| `GET /v1/weather` | No web caller and 0 production requests. The worker uses `/internal/agent/tool/weather`. | — | **Owner**: a user-facing endpoint with no client. Recommend removal. |
| `POST /v1/memories/{id}/correct` | No web caller and 0 production requests. | — | **Owner**: a memory-editing feature with no UI. |
| `GET /v1/conversations/{id}/context` | 0 production requests. The receipt and inspector use `context/blocks` and `turns/{id}/context`. | — | **Owner** (#287 "unused endpoints") |
| `context/operations`, `context/proposals`, `context/confirm`, `context/undo`, `context/exclusions` | 0 production requests in 7 days. Only the two unused web functions above reference two of them. | before 23 Nov | **Owner** (#287 D2). Recommend removal as one PR, web and API together. |
| `context_snapshots` table (`ContextSnapshot`) | No writer anywhere: only `conversation_delete.py` deletes from it. 0 production rows. | before 23 Nov | **Owner** (#287 D3). Recommend dropping it with a new migration. |
| Legacy turn-snapshot replay (`snapshot_request._metadata_replay`, `tests/test_legacy_request.py`) | `snapshot_request` itself is live (`main.py:1323`). Only the pre-`model_request` branch is legacy: 7 user turns in production have that shape, all from 11 Nov. They could only be replayed for a voice session that ended weeks ago. | before 23 Nov | **Owner** (#287 D10). Recommend removing the branch and its 5 tests. |
| `LEGACY_OUTPUT_TOKENS` / `LEGACY_TIER` (`domain/policy.py`) | `voice_sessions` rows without a tier: 7, all ended, the last expiring on 13 Nov. `_stored_tier` also repairs malformed values. | before 23 Nov | **Alive** as a defensive read. Removing it saves about 6 lines. |
| `LEGACY_SUBJECT_SCAN` (`services/memory_capture.py`) | 2 of 13 production memories have no `memory_terms` rows. | — | **Alive** until `scripts/backfill_memory_terms.py` runs on production |
| Voice catalog pagination (#287 D9) | The web uses it: `lib/voice/catalog.ts:48` sends `next_page_token`. | — | **Alive**. The #287 hypothesis was wrong. |
| "Old Jev routing" (#287 D1) | `domain/routing.py` is imported by `jev.py`, `jev_ui.py`, `action_extraction.py`, `memory_observer.py` and `ui_routing.py`. | — | **Alive**. No dormant routing path left to name. |
| vulture: `embedding_dimensions`, `delta_step` | Pydantic `@field_validator` methods: framework-reached. | — | **Alive** (false positive) |
| vulture: `spoken_voice_language` (`services/voices.py`) | No product caller; only `tests/test_voices.py`. | 14 Nov | **Dead** |
| vulture: `is_visible` (`memory_scope.py`), `clear_weather_cache` (`weather.py`), `TurnStages` (`turn_metrics.py`) | No product caller; only tests (`clear_weather_cache` is a test reset hook). | 26, 24 and 23 Nov | **Owner**: recent. Low value; leave them. |
| Global daily budgets (`services/budget.py` ledger, `/internal/development/reserve`) | Production runs `GLOBAL_LIMITS_ENABLED=false` on the API and the worker, so reservations return without a ledger write. The route had 1 production request in 7 days, before the switch. | — | **Owner** (map 2b). Recommend keeping it one more week as the emergency switch-back, then deleting it. |
| Arabic UI path (#287 D5) | Arabic speech is dropped. Visible Arabic UI copy still exists, and `BASE_INSTRUCTIONS` (`domain/policy.py:23`) still calls Sarjy "a bilingual voice assistant for English and Arabic". | — | **Owner**: the prompt text changes behaviour. Recommend dropping Arabic from the prompt and the UI copy together. |
| Day 2 routing benchmark (`scripts/day2_routing_benchmark.py`, 10 tests) | Not run by CI or production. | 14 Nov | **Owner** (map 2c). Keep it if routing-accuracy numbers are still wanted. |

## Configuration

These are the settings whose production value turns a code path off. Names come from CranL, and values are inferred from the masked length.

| Setting | Production | Path it turns off |
|---|---|---|
| `REVIEWER_ACCESS_ENABLED` (API, web) | false | Reviewer routes and gate. Removed (§1). |
| `ACCOUNT_ACCESS_ENABLED` (API, web) | true | The demo-cookie issuing path, which stays for local development and tests. |
| `GLOBAL_LIMITS_ENABLED` (API, worker) | false | The daily ledger writes (Owner, §4). |
| `DEFAULT_LLM_PROVIDER` | `deepseek_direct` | OpenAI generation (§2). |
| `REVIEW_ACCESS_TOKEN`, `REVIEW_ACCESS_EXPIRES_AT`, `REVIEW_ACCESS_MAX_USES`, `DEVELOPMENT_USER`, `DEVELOPMENT_PASSWORD`, `SESSION_SECRET` (web) | set | Nothing reads them after §1. The owner can delete them from CranL after the deploy. |
| `ELEVEN_API_KEY`, `DEMO_CALLS_PER_IDENTITY`, `DEMO_SESSION_BUDGET` (API) | set | No code reads them. Delete them from CranL. |
| `WORDLE_ENABLED` | true | The code default is false, but Wordle is live. Not dead. |

## Coverage

Command: `uv run --with coverage coverage run --branch -m pytest -q`, with sources `apps/api/app`, `services/voice-agent` and `scripts`, then `coverage report` and `coverage json`. Result: 2,691 passed, 68 skipped, 1 failed. The failure, `test_memory_observer_route.py::test_jev_none_or_malformed_writes_nothing[None]`, passes when run alone; under the same load an earlier run failed a different case of that file. So it is load-sensitive, and worth a timing look. Total: **80%** of statements (17,075; branch coverage included).

Coverage only says what the tests reach, and code reached only by its own tests is still dead in the product. That is why the verdicts above lean on production requests and configuration. What coverage adds:

| File | Covered | Reading |
|---|---|---|
| `routes/reviewer.py`, `services/reviewer_access.py` | 75%, 76% | Reached only by `test_reviewer_access*.py`; production never registers them (§1) |
| `scripts/reviewer_invitations.py` | 0% (0/108) | No test and no production use |
| `scripts/check_openai.py` | 93% | Reached only by `test_provider_errors.py` (§2) |
| `services/context_operations.py` | 55% | The context confirm/undo/proposal paths; 0 production requests (§4, #287 D2) |
| `services/memory_auto.py` | 60% | Behind `/internal/agent/memory/auto`, which nothing calls (§4) |
| `scripts/reconcile_voice_sessions.py` | 0% (0/24) | Not referenced anywhere; first on main 11 Nov. **Owner**: a manual operations tool; recommend keeping it only if it is still run by hand |
| `scripts/profile_turn.py`, `jev_memory_eval.py`, `jev_ui_eval.py` | 0%, 0%, 23% | Manual tools documented in `docs/latency-profile.md` and `docs/jev-ui-commands.md`. **Alive** as tools |
| `scripts/fake_api.py` | 0% under pytest | Used by the deadline and proxy Playwright configs. **Alive** |
| `scripts/docs_coverage.py` | 0% | Run by hand for docs coverage (30 Nov). **Alive** |

## Where earlier claims were wrong

- **Map §1f** said `rate-limit.ts` might serve account sign-in and that `SESSION_SECRET` must be kept. It doesn't, and it needn't: both are dead.
- **Map §1g** said the only logout tests live in the token-door spec. Account logout is covered end to end in `test_web_accounts.py`.
- **Map §1d** missed that `test_web_accounts.py` depends on `test_web_access.py`.
- **Map §1i:** #75, #76 and #77 were already closed, and #205 cannot be closed by the code PR.
- **#287 D9 (catalog pagination)** is live, and **D1 (old Jev routing)** no longer names a dormant path.
- **#287 D10 (legacy replay):** `snapshot_request` is live on every turn. Only its pre-`model_request` branch is legacy.
- **Code default vs production:** `WORDLE_ENABLED` defaults to false in code but is on in production. Code defaults are not evidence.
