# HTTP routes

Every HTTP endpoint of the Sarjy API is a plain FastAPI route registered by a
`register_*` function in [`apps/api/app/routes/`](../../../../apps/api/app/routes/).
There is no router-wide prefix: the path you see below is the path the server
serves (a deployment may still mount the whole app under a `--root-path`). The
routes declare the request models and most status codes; the
`{"detail": {"code": …}}` error shape is raised both by route handlers (when
they map a service exception) and directly by services such as
`memory_visibility`, `turn_context_receipt` and `actions`. Business rules live
in `app/services/` and `app/domain/`.

This file is the index. The other files in this directory describe the groups:

| File | Covers |
|---|---|
| [`worker-routes.md`](worker-routes.md) | the `/internal/` worker API: cold start, turns, commands, tools, budgets, memory confirmation |
| [`voice-sessions.md`](voice-sessions.md) | call admission, caps, token minting, dispatch, cleanup |
| [`memory-routes.md`](memory-routes.md) | `/v1/memories`, proposals, hide/delete, undo |
| [`context-routes.md`](context-routes.md) | context inspection, proposals, exclusions, receipts |
| [`accounts-reviewer-routes.md`](accounts-reviewer-routes.md) | sign-up/in/out, OAuth exchange, reviewer invitations |
| [`wordle-actions-system-routes.md`](wordle-actions-system-routes.md) | Wordle HTTP and tools, settings/actions, health and conversation CRUD |

## Where it sits

`create_app` in [`apps/api/app/main.py`](../../../../apps/api/app/main.py) builds
one FastAPI app and the four shared dependencies, includes the four memory
routers built from `APIRouter` objects, and calls the rest of the `register_*`
functions. The dependencies come from `build_dependencies`
([`apps/api/app/dependencies.py`](../../../../apps/api/app/dependencies.py)):

| Dependency | Behaviour |
|---|---|
| `database` | one `AsyncSession` per request, closed after the response |
| `identity` | the current owner: account session, reviewer invitation identity, or demo cookie, depending on mode; raises 401/403/503 with a coded body |
| `cleanup_user` | like `identity`, but a reviewer whose invitation was revoked still passes (used only by the end-call route) |
| `owned` | `identity` plus `owned_conversation(...)`; missing, foreign or deleted conversation → 404 `CONVERSATION_NOT_FOUND` |

Two details matter for reading any handler:

- Handlers are **nested functions** inside their `register_*` function, so the
  name in the index (for example `turn_start`) is the name FastAPI records as
  the endpoint; the closures capture `config`, `database`, the guard and the
  classifiers.
- The `/v1/` middleware gates (web-service secret, account session, reviewer
  identity) are installed in `main.py`, not per route, and `/internal/` is
  outside them. `/internal/` handlers authenticate themselves with
  `x-agent-secret`. See [`apps/api/app/main.py`](../../../../apps/api/app/main.py)
  for the gate middleware.

## Conventions shared by all routes

- **Auth is per handler.** A route that has no `identity` dependency is open
  unless a middleware gate is enabled. `/v1/pipelines/providers` and
  `/v1/pipelines/validate` are the unauthenticated `/v1/` routes: their handlers
  do no auth and only the enabled middleware gates protect them.
  `/v1/demo-session`, the account routes (`/v1/auth/sign-up`, `sign-in`,
  `sign-out`, `oauth/exchange` and `session`) and both `/v1/reviewer/session`
  methods also take no `identity` dependency, but they establish or read the
  account/reviewer/demo cookie themselves: the four auth paths that establish or
  revoke a session (`sign-up`, `sign-in`, `sign-out`, `oauth/exchange`) and
  `/v1/reviewer/session` are exempted from their gate by path, while
  `/v1/auth/session` stays behind the account gate and reads the account
  cookie. `/internal/` is never behind the `/v1/` gates.
- **Errors are typed.** A service failure becomes
  `HTTPException(status, detail={"code": CODE, ...})`. Pydantic body/query
  failures use FastAPI's 422 shape instead, unless the handler validates by hand
  (accounts, reviewer, weather city).
- **feature flags decide registration, not just behaviour.** The account and
  reviewer routers are only added when `account_access_enabled` /
  `reviewer_access_enabled` is on, so their paths 404 otherwise. Wordle routes
  are always registered and answer 503 (or a 200 `available: false`) when
  `wordle_enabled` is off.
- **`/internal/` responses carry timing headers** (`x-server-ms`, `x-db-ms`,
  `x-db-statements`) from `InternalTimingMiddleware`, including error responses.

## Route index

Auth vocabulary: **none** = no dependency (middleware gates may still apply to
`/v1/`); **identity** = the cookie identity dependency; **+owned** = also checks
conversation ownership; **worker** = `x-agent-secret`; **worker+session** =
secret plus a live `VoiceSession` matched to `x-session-id`/`x-room-name`.

### `routes/system.py` — health, identity, conversations, catalog, weather

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/healthz` | none | liveness probe | `health` |
| POST | `/v1/demo-session` | none | return the cookie's identity, or mint a demo one | `demo` |
| GET | `/v1/conversations` | identity | list the owner's live chats | `conversations` |
| POST | `/v1/conversations` | identity | create an empty chat (201) | `new_conversation` |
| PUT | `/v1/conversations/{conversation_id}/memory-mode` | identity +owned | set or clear the per-chat memory mode | `set_memory_mode` |
| DELETE | `/v1/conversations/{conversation_id}` | identity +owned | erase a chat and its text (204) | `delete` |
| GET | `/v1/conversations/{conversation_id}/turns` | identity +owned | transcript of one chat | `turns` |
| GET | `/v1/conversations/{conversation_id}/tool-calls` | identity +owned | completed tool results of one chat | `tool_calls` |
| GET | `/v1/pipelines/providers` | none | provider/model per role and whether it is configured | `providers` |
| GET | `/v1/voices` | identity | one page of the voice catalog | `voices` |
| POST | `/v1/pipelines/validate` | none | report pipeline validation errors | `validate` |
| GET | `/v1/weather` | identity | current weather for a city | `weather` |

### `routes/voice.py` — call start, end, browser intro

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/v1/voice/sessions` | identity +owned | admit a call, dispatch the worker, mint the LiveKit token (201) | `start_voice` |
| POST | `/v1/voice/sessions/{session_id}/end` | cleanup identity | end the call and delete the room | `end_voice` |
| POST | `/v1/voice/sessions/{session_id}/intro-complete` | identity | mark the browser-played full greeting as seen (204) | `intro_complete` |

### `routes/worker.py` — internal worker API

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/internal/development/reserve` | worker | reserve provider budget before a call | `development_reservation` |
| POST | `/internal/agent/warm` | worker | best-effort latency warm-up | `warm` |
| POST | `/internal/agent/bootstrap` | worker+session | activate the session and return pipeline, instructions, greeting | `bootstrap` |
| POST | `/internal/agent/intro-played` | worker+session | record that the full greeting finished playing | `intro_played` |
| POST | `/internal/agent/turn/start` | worker+session | freeze one user turn and its context | `turn_start` |
| POST | `/internal/agent/turn/finalize` | worker+session (ended grace) | store the assistant reply | `finalize` |
| POST | `/internal/agent/turn/metrics` | worker+session (ended grace) | store per-turn latency metrics | `turn_metrics` |
| POST | `/internal/agent/command` | worker+session | classify and execute a finalized utterance | `finalized_command` |
| POST | `/internal/agent/tool/weather` | worker+session | guarded weather tool call | `agent_weather` |
| POST | `/internal/agent/tool/memory-propose` | worker+session | propose (or auto-save) a fact | `agent_memory_propose` |
| POST | `/internal/agent/tool/memory-forget` | worker+session | arm a hide preview | `agent_memory_forget` |
| POST | `/internal/agent/tool/memory-recall` | worker+session | lexical recall of saved facts | `agent_memory_recall` |
| POST | `/internal/agent/memory/confirm` | worker+session (ended grace) | apply a spoken save/discard/replace decision | `confirm_memory_route` |
| POST | `/internal/agent/memory/auto` | worker+session (ended grace) | commit a proposal without asking (auto mode) | `auto_memory_route` |

### `routes/usage.py` — usage meter

Source: [`routes/usage.py`](../../../../apps/api/app/routes/usage.py). `usage_router` is
registered by `create_app`.

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/v1/usage` | identity | The owner's usage window for the web meter, as `UsageView` `{enabled, percent_used, resets_at}`. With `USAGE_LIMIT_ENABLED=false` it returns `{false, 0, null}` without a query; an expired or missing window reads 0% with `resets_at: null`. | `usage` |

### `routes/wordle_tools.py` — model-facing Wordle tools

The five paths are generated in a loop from `ROUTES`; all accept
`WordleToolInput` and share the handler closure `route` (the FastAPI operation
name is `agent_<action>_wordle`). They reuse the memory-tool ledger, so a
retried call replays one result.

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/internal/agent/tool/wordle-play` | worker+session | open/refresh today's game (`play`) | `route` (`agent_play_wordle`) |
| POST | `/internal/agent/tool/wordle-guess` | worker+session | submit or preview a guess (`guess`) | `route` (`agent_guess_wordle`) |
| POST | `/internal/agent/tool/wordle-status` | worker+session | read the game state (`status`) | `route` (`agent_status_wordle`) |
| POST | `/internal/agent/tool/wordle-close` | worker+session | close the popup (`close`) | `route` (`agent_close_wordle`) |
| POST | `/internal/agent/tool/wordle-reset` | worker+session | ask the user to confirm a reset (`reset`) | `route` (`agent_reset_wordle`) |

### `routes/memory.py` — memory explorer, proposals, undo

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/v1/memories` | identity | page the owner's memories | `list_memories` |
| POST | `/v1/conversations/{conversation_id}/memories` | identity | write a memory explicitly (201) | `create` |
| POST | `/v1/memories/{memory_id}/correct` | identity | write a new version of a memory | `correct` |
| POST | `/v1/memories/search` | identity | semantic search inside one chat | `search` |
| POST | `/v1/memories/{memory_id}/hide` | identity | hide a memory from prompts | `hide` |
| POST | `/v1/memories/{memory_id}/unhide` | identity | make a hidden memory usable again | `unhide` |
| DELETE | `/v1/memories/{memory_id}` | identity | tombstone a memory and scrub copies | `delete` |
| GET | `/v1/conversations/{conversation_id}/memory-proposal` | identity | the pending proposal metadata (no token or request key) | `get_memory_proposal` |
| POST | `/v1/conversations/{conversation_id}/memory-proposal/decision` | identity | decide an armed proposal by id | `decide_memory_proposal` |
| GET | `/v1/conversations/{conversation_id}/memory/proposal` | identity | the armed proposal as a browser card (no token) | `get_current_memory_proposal` |
| POST | `/v1/conversations/{conversation_id}/memory/proposal/decision` | identity | confirm/decline the card proposal | `decide_current_memory_proposal` |
| POST | `/v1/changes/{change_id}/undo` | identity | undo one auto-saved change | `undo` |

### `routes/context.py` — context inspection, proposals, exclusions, receipts

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/v1/conversations/{conversation_id}/context` | identity | current revision and excluded ids | `get_context` |
| GET | `/v1/conversations/{conversation_id}/context/operations` | identity | exclude/restore history | `get_context_operations` |
| POST | `/v1/conversations/{conversation_id}/context/proposals` | identity | preview a search-driven exclusion (writes nothing) | `propose_context` |
| POST | `/v1/conversations/{conversation_id}/context/confirm` | identity | commit a signed exclusion proposal | `confirm_context` |
| POST | `/v1/conversations/{conversation_id}/context/undo` | identity | restore a previous exclusion operation | `undo_context` |
| POST | `/v1/conversations/{conversation_id}/context/exclusions` | identity | preview excluding exact memory ids | `propose_exclusion` |
| GET | `/v1/conversations/{conversation_id}/turns/{turn_id}/context` | identity | what one turn actually sent, after live redaction | `get_turn_context` |
| GET | `/v1/conversations/{conversation_id}/context/blocks` | identity | every context block with its state and token estimate | `get_context_blocks` |

### `routes/wordle.py` — owner-scoped Wordle HTTP

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/v1/wordle/reset` | identity | delete and return today's game | `reset` |
| GET | `/v1/wordle/today` | identity | today's game (or a disabled/unavailable body) | `today` |
| POST | `/v1/wordle/guesses` | identity | submit one guess | `guess` |
| GET | `/v1/wordle/stats` | identity | played/won/streak counters | `stats` |
| POST | `/v1/wordle/guesses/check` | identity | list membership of a word (records nothing) | `check` |
| POST | `/internal/wordle/refresh` | worker | ingest/refresh today's puzzle | `refresh` |

### `routes/actions.py` — settings and typed action dispatch

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/v1/settings` | identity | owner settings with defaults | `get_settings` |
| POST | `/v1/settings/actions` | identity | apply one setting action | `update_settings` |
| POST | `/v1/actions` | identity +owned | apply a UI action or a finalized transcript | `submit` |

### `routes/onboarding.py` — first-run checklist

File: [`routes/onboarding.py`](../../../../apps/api/app/routes/onboarding.py). Factory `onboarding_router` (takes `database` and `identity`).
Every response is an `OnboardingView` (`steps`, `done`, `skipped`, `show`) built by `_view` from the service state.

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| GET | `/v1/onboarding` | identity | the owner's checklist state | `get_onboarding` |
| PUT | `/v1/onboarding/steps/{step}` | identity | tick one step; idempotent; unknown step is 404 `UNKNOWN_ONBOARDING_STEP` | `put_step` |
| POST | `/v1/onboarding/skip` | identity | hide the checklist for good; idempotent | `post_skip` |

Service and rules: [`onboarding.py` in the platform docs](../platform/authorization-leases-and-cleanup.md#appsapiappservicesonboardingpy--first-run-checklist).
Tests: `tests/test_onboarding.py`.

### `routes/accounts.py` — accounts (registered only in account mode)

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/v1/auth/sign-up` | none | create an account and open a session | `sign_up` |
| POST | `/v1/auth/sign-in` | none | open a session for an existing account | `sign_in` |
| POST | `/v1/auth/oauth/exchange` | none | exchange an OAuth code and open a session | `oauth_exchange` |
| POST | `/v1/auth/sign-out` | none | revoke the cookie's session | `sign_out` |
| GET | `/v1/auth/session` | account cookie | echo the signed-in identity | `session` |

### `routes/reviewer.py` — reviewer access (registered only in reviewer mode)

Both methods on `/v1/reviewer/session` are exempt from the reviewer middleware
by path, so the handlers are the gate.

| Method | Path | Auth | Purpose | Handler |
|---|---|---|---|---|
| POST | `/v1/reviewer/session` | none (invitation token) | exchange an invitation for a reviewer identity | `create_reviewer_session` |
| GET | `/v1/reviewer/session` | reviewer cookie | inspect the current reviewer session | `read_reviewer_session` |

## What is deliberately absent

- **No global router prefix and no global CORS middleware.**
- **No request-body size limit** except the hand-rolled readers in the account
  routes (4096 bytes) and reviewer invite route (1024 bytes) plus Pydantic field
  caps.
- **No `/v1/` auth dependency on the two pipeline routes**; they are the only
  `/v1/` handlers that neither take `identity` nor authenticate themselves, so
  they are only as protected as the enabled middleware gates.

## Tests

Route behaviour is pinned by the repository-root `tests/` directory (there is no
`apps/api/tests`): `test_identity.py`, `test_worker_callbacks.py`,
`test_command_statements.py`, `test_turn_start_statements.py`,
`test_session_lifecycle.py`, `test_actions.py`, `test_memory_routes.py`,
`test_context_workflow.py`, `test_wordle_api.py`, `test_accounts.py`,
`test_reviewer_access.py`, and the others named in each group file.
