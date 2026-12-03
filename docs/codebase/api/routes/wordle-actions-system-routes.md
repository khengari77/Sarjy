# Wordle, actions, settings, system and identity routes

This file groups the routes that are neither worker plumbing nor memory/context
work: the owner-scoped Wordle HTTP game and its five model-facing tools, the
typed action/settings dispatcher, and the health/identity/conversation/catalog
routes that every client calls first. All of them are cold or warm; none is on
the per-turn critical path except the Wordle tools, which can replace a model
reply on a Wordle turn.

Sources:
[`apps/api/app/routes/wordle.py`](../../../../apps/api/app/routes/wordle.py),
[`apps/api/app/routes/wordle_tools.py`](../../../../apps/api/app/routes/wordle_tools.py),
[`apps/api/app/routes/actions.py`](../../../../apps/api/app/routes/actions.py),
[`apps/api/app/routes/system.py`](../../../../apps/api/app/routes/system.py).

## Wordle HTTP

`register_wordle_routes` creates one process-local `GuessRateLimiter`
(30 hits per 60 s per owner) shared by reset and guess — a best-effort guard,
because the six-attempt game cap is the real limit — then delegates to
`_register_reset_route`, `_register_player_routes`, `_register_check_route` and
`_register_refresh_route`. `GuessRateLimiter.allow` prunes hits older than the
window and refuses once the limit is reached. Every response is built by
`_game_payload`:
`{id, date, status, attempts_remaining, guesses:[{word, marks}]}` and `answer`
**only** when `game_view` says the game is terminal. A game in progress can never
leak the answer. `_game_or_unavailable` wraps `ensure_game` and converts a
`WordleServiceError` to its status/code.

`_scheduled_day` computes the publisher-schedule date from the configured
timezone; it is used only when no puzzle row exists (disabled or ingest failure),
because an ingested row's upstream date is authoritative and the server clock
must not shift the game to another day. `_ensure_today` wraps `ensure_today`
(ingest/claim today's puzzle) and maps its error.

### `POST /v1/wordle/reset` — `reset`

Disabled → 503 `WORDLE_DISABLED`; limiter exhausted → 429
`WORDLE_RATE_LIMITED`. `ensure_today`, then `reset_game` (delete the owner's game
and guesses for that date; a no-op when there is none), then `ensure_game` and a
fresh payload. Response `{"date","available":true,"game":…}`. A reset is a
delete, so repeating it is safe and re-playable. Cold (UI).

### `GET /v1/wordle/today` — `today`

Disabled → **200** `{"date","available":false,"game":null,"code":"WORDLE_DISABLED"}`
using `_scheduled_day`. An ingest failure also returns 200 with the service code
and no game; a failure creating the game is still a 503. Success returns the
ingested puzzle's date (never recomputed) and the payload. Cold.

### `POST /v1/wordle/guesses` — `guess`

Request `GuessInput` (`extra="forbid"`): `guess` 1–20, `request_id` 1–100.
Disabled → 503; limiter → 429. `submit_guess` locks the game row and:

- replays a duplicate `(owner_id, request_id)` with the same word without
  spending an attempt; a different game or word is 409 `WORDLE_REQUEST_CONFLICT`;
- rejects a finished game with 409 `WORDLE_GAME_OVER`;
- rejects a malformed word with 422 `WORDLE_GUESS_INVALID` and a word outside the
  list with 422 `WORDLE_NOT_IN_LIST` (neither spends an attempt);
- inserts the guess and closes the game in one transaction, retries on a
  unique/attempt race, and raises 409 `WORDLE_GUESS_CONFLICT` if the retries are
  exhausted.

Response is the game payload plus `marks` (the submitted guess's marks). The
answer appears once the game is terminal. Tables: `wordle_games`,
`wordle_guesses`, `wordle_puzzles`.

### `GET /v1/wordle/stats` — `stats`

Disabled → 503. `player_stats` computes `{played, won, current_streak,
max_streak}` from stored terminal games. Tables: `wordle_games`. Cold.

### `POST /v1/wordle/guesses/check` — `check`

Request `GuessCheckInput` (`extra="forbid"`): `word` ≤20. Disabled → 503;
otherwise ensure today's puzzle exists (may 503), then return
`{"word": UPPER, "allowed": word in allowed_words()}`. It deliberately does not
compare against today's answer, so it cannot be used to probe it; a real guess
always accepts the answer even when the answer is not in the allowed list.
Records nothing. Cold.

### `POST /internal/wordle/refresh` — `refresh`

Auth: `x-agent-secret` (401 `WORKER_AUTH_REQUIRED`). Disabled → 503
`WORDLE_DISABLED`; `ensure_today` failure keeps its status. Response
`{"date","available":true,"source"}`. The in-process refresh loop calls the
service directly, so this route is an operator/worker trigger; whether an
external scheduler uses it is unverified here. Tables: `wordle_puzzles`.

## Wordle tools

`register_wordle_tool_routes` builds five routes from `ROUTES` with `make`; the
handler closure is named `route` and FastAPI records the operation as
`agent_<action>_wordle`. All accept `WordleToolInput`: `turn_id` and
`request_id` (1–100), optional `word` ≤40, `confirm` default false. `run_tool`
is supplied by `worker.register_worker_routes` and is `_run_memory_tool`, so the
auth, turn check, `tool_calls` claim, replay and failure semantics are exactly the
memory tools' (see [`worker-routes.md`](worker-routes.md)): 401
`WORKER_AUTH_REQUIRED`, 403 `SESSION_NOT_ACTIVE`, 404 turn mismatch, 409
`TOOL_OPERATION_CONFLICT`/`TOOL_OPERATION_IN_PROGRESS`, 503 unknown. The claim
name is `wordle_<action>` and the arguments fingerprint is `{word}` for guess
and `{}` otherwise.

| Path | Action | Effect in `wordle_tool` |
|---|---|---|
| `/internal/agent/tool/wordle-play` | `play` | open/refresh today's game, status `in_progress` or terminal |
| `/internal/agent/tool/wordle-guess` | `guess` | see below |
| `/internal/agent/tool/wordle-status` | `status` | refresh the board view |
| `/internal/agent/tool/wordle-close` | `close` | `{"status":"closed","ui":"close",…}`; the game is saved |
| `/internal/agent/tool/wordle-reset` | `reset` | **never resets**: `{"status":"confirm_required","ui":"confirm_reset",…}` asks the client to run the spoken confirmation |

A disabled game returns a 200 `disabled` dict. Guess behaviour:

- finished game → an `error` body with `WORDLE_GAME_OVER`, still `ui: open`;
- an exact repeat of an already-tried word → `status: "repeat"`, `ui: "refresh"`,
  no attempt spent;
- `confirm=true` → validate and return
  `{"status":"confirm","ui":"confirm_guess","word":…,…}` **without recording**;
- otherwise `submit_guess` with `request_id="tool-<request_id>"`, so the game's
  own idempotency key is derived from the tool call;
- a `WordleServiceError` becomes an `error` dict with its code and a spoken line.

- a recorded guess also carries `guess_facts` (`game_id`, `word`, `marks`,
  `guesses`, `attempts_remaining`, `answer`, the last `null` until the game ends).

The worker speaks the returned `spoken` directly for read-backs, closes and other
fixed lines; for a recorded guess it has the model word the reply from the facts
and falls back to `spoken`. That is why these tools are **HOT** on Wordle turns.
Tables: `wordle_puzzles`, `wordle_games`, `wordle_guesses`, `tool_calls`.

### `POST /internal/agent/wordle/latest` — `agent_latest_wordle`

`register_wordle_latest_route` takes an `owner_of(request, db)` callable from
`worker.register_worker_routes`: the worker session guard (401/403 as above)
followed by the live-conversation check (404 for a deleted conversation). No body
and no turn: the worker calls it after a `wordle.guessed` notice from the web
client (a guess typed on the board, or a spoken guess the client recorded after a
yes), before it opens the application turn that answers it. Returns
`wordle_tools.wordle_latest`: the facts above plus `status` and `spoken`, or
`{"status":"disabled"}` / `{"status":"error","code":…}`. Read-only apart from
creating the day's game if missing; no `tool_calls` row. Hot only on such a
notice.

## Settings and actions

`register_action_routes` also initialises `app.state.action_handlers` (context
handlers are added afterwards by `main.py`).

### `GET /v1/settings` — `get_settings` (response `UserSettings`)

`settings_value(await db.get(UserSetting, user.id))` — defaults when no row
exists. Returns `speaking_speed, captions_visible, approved_voice_id,
response_preference, memory_mode, revision`. Tables: `user_settings` (read).
Cold.

### `POST /v1/settings/actions` — `update_settings` (response `SettingsActionResult`)

Request `SettingsSubmission` (`extra="forbid"`): `request_id` 1–200,
`expected_revision` ≥0, `action`. `validate_action` parses the action and turns
any parse failure into 422 `INVALID_ACTION`.

`dispatch_setting` is owner-scoped and needs no conversation. It accepts only
setting actions: a chat-scoped `SetMemoryMode` is 422 `INVALID_SETTING_ACTION`.
A voice id must be approved/catalogued. It checks the committed
`setting_write_requests` receipt before provider validation, serializes with
`session_gate`, and writes `user_settings` plus `setting_revisions`. Response
`{"kind","settings","changed"}` where `kind` is one of `AdjustSpeakingSpeed`,
`SetSpeakingSpeed`, `SelectApprovedVoice`, `SetCaptionsVisible`,
`SetMemoryMode`. `VoiceCatalogError` keeps its status/code.

Idempotency: `(owner, "setting:"+request_id)` in `setting_write_requests`; the
same fingerprint replays, a different one is 409 `IDEMPOTENCY_CONFLICT`, and a
stale revision is 409 `SETTINGS_REVISION_CONFLICT`. Cold (UI), also reached by
spoken settings commands through the command service.

### `POST /v1/actions` — `submit` (response `ActionResponse`)

Request `ActionSubmission` (`extra="forbid"`): `conversation_id` 1–100,
`request_id` 1–100, `expected_revision` ≥0, `source` `ui|transcript`, optional
`action`, optional `transcript` 1–500, `finalized: true`. `validate_action`
parses an action (422 `INVALID_ACTION`), and `one_input` enforces exactly one
input: `ui` needs an action and no transcript, `transcript` needs a transcript
and no action.

- `source="transcript"`: goes through the same `handle_finalized_utterance` as the
  worker, using `expected_revision` for both the setting and context revisions,
  the app's UI classifier and the context-proposal secret. `None` →
  `{"handled": false}`; otherwise `{"handled": true, "result": CommandResult}`.
- `source="ui"`: `SetTheme` returns a `CommandResult` with no write;
  `SelectApprovedVoice` goes through `dispatch_setting` (preferences have exactly
  one writer); everything else goes through `dispatch_action`, and `EndCall`,
  `MuteMicrophone`, `NewConversation`, `ShowHelp` are then normalised to a
  deterministic `CommandResult`.

`ActionResponse` is the discriminated union `HandledAction | UnhandledAction`;
`HandledAction` carries `SettingsActionResult | NavigationActionResult |
CommandResult | dict`, `UnhandledAction` is `{"handled": false}`.
`NavigationActionResult` is `{"kind","navigation"}` for
`ShowConversationHistory`/`OpenMemoryExplorer`.

Idempotency: `dispatch_action` uses
`sha256("dispatch:"+owner+":"+request_id)` in `context_operations` (unique); the
same fingerprint replays, a different one is 409 `IDEMPOTENCY_CONFLICT`; setting
actions use `setting_write_requests`. Other errors: 401, 404 from `owned`, 409
`REVISION_CONFLICT`/`SETTINGS_REVISION_CONFLICT`/`ACTION_LEASE_LOST`, 503
`ACTION_HANDLER_UNAVAILABLE`/`ACTION_REQUEST_UNKNOWN`, and voice/context errors
with their own status.

`HandledAction` and `UnhandledAction` are the two response shapes; the rest of
the file's models (`ActionSubmission`, `SettingsSubmission`,
`SettingsActionResult`, `NavigationActionResult`, `ActionResponse`) only exist to
type them.

## System, identity and catalog

`register_system_routes` calls three helpers: `_register_identity_routes`,
`_register_conversation_routes` and `_register_catalog_routes`.

### Identity

- `GET /healthz` — `health`, no auth, not under `/v1/`, returns
  `{"status":"ok"}`. Used by readiness probes.
- `POST /v1/demo-session` — `demo`. In account mode it calls
  `authorize_account` and echoes the signed-in identity (401
  `ACCOUNT_SESSION_REQUIRED`), never creating one. In demo mode it hashes the `sarjy_demo` cookie
  and returns the existing unexpired identity; otherwise it mints
  `secrets.token_urlsafe(32)`, inserts `identities` with the SHA-256 token hash
  and `demo_ttl_hours` expiry, and sets the HttpOnly cookie. Repeated calls with a
  live cookie return the same id. Tables: `identities` (and the account tables in account mode).

### Conversations

`_conversation_payload` builds
`{id,title,revision,memory_mode,effective_memory_mode}` using
`effective_memory_mode(chat_override, account_default)`.

- `GET /v1/conversations` — `conversations`: owner-scoped, `deleted_at IS NULL`,
  newest first; reads `user_settings` for the account default. Cold.
- `POST /v1/conversations` — `new_conversation` (201): inserts a conversation
  with the default title and revision. No idempotency; each call creates one.
- `PUT /v1/conversations/{conversation_id}/memory-mode` — `set_memory_mode`:
  body `MemoryModeUpdate` (`mode` `off|ask|auto|null`; null clears the override).
  Takes the conversation row lock, and only on a change writes the mode and
  increments `revision`. Returns the conversation payload. Cold.
- `POST /v1/account/reset` — `reset` (204): body `AccountReset`
  (`{"confirm": "RESET"}` exactly; anything else 422). `reset_account` refuses
  a live call (409 `CALL_ACTIVE`), then deletes every row the caller owns
  except the login and the usage window. See
  [scope-visibility-and-erasure.md](../memory/scope-visibility-and-erasure.md).
- `DELETE /v1/conversations/{conversation_id}` — `delete` (204):
  `delete_conversation` refuses a live call (409 `CONVERSATION_ACTIVE`), then
  tombstones temporary memories and their lineage and scrubs copies, blanks turn
  text/snapshots, deletes context snapshots and exclusions, nulls tool results,
  scrubs context-operation payloads, deletes proposal rows, and finally sets
  `deleted_at`, the title `Deleted conversation` and revision + 1. A second
  delete returns 204 with no writes.
- `GET /v1/conversations/{conversation_id}/turns` — `turns`: the transcript,
  ordered by `created_at, id`, as `{id,role,text,status}`. Cold.
- `GET /v1/conversations/{conversation_id}/tool-calls` — `tool_calls`: completed
  tool results as `{id,turn_id,name,result}`, joined to the chat's turns. Cold.
  Both use the `owned` dependency.

### Catalog

- `GET /v1/voices` — `voices`: `identity`; query `search` ≤120 and
  `next_page_token` ≤2000; response model `VoiceCatalog`
  (`{"voices":[…],"next_page_token"}`) from the provider catalog, filtered to
  the shared approved set so the picker offers exactly what a save accepts; a
  `VoiceCatalogError` keeps its status (default 503). Cold.
- `GET /v1/weather` — `weather`: `identity`; `city` required, `country`
  optional. A blank city or one over 120 chars is 422 `CITY_REQUIRED`;
  `get_current_weather` errors become 422 with their code, except
  `WEATHER_UNAVAILABLE` which is 503. Cold.

## Invariants and gotchas

- **The Wordle answer is read from storage only to build a terminal response**;
  the module docstring says logs and errors carry codes and dates only.
- **`check` records nothing and never matches the answer**, by design.
- **The tool reset cannot reset.** Only the spoken confirmation path (or the
  owner's UI reset) actually resets the game.
- **Guess idempotency is two-level**: the tool claim keyed by the turn's
  `request_id`, then the game's `(owner_id, request_id)` /
  `(game_id, attempt)` uniqueness with `tool-` prefixed keys.
- **`/v1/demo-session` and the account routes** have no `identity` dependency,
  but they establish or read the account/demo cookie themselves; the four
  sign-up/in/out/exchange auth paths are exempted from their gate by path.
- **`SetTheme` writes nothing**; `SelectApprovedVoice` is routed to the single
  settings writer even from a conversation.
- **Deleting a conversation is a two-phase erase** and is safe to repeat, but it
  refuses while a call is live.
- **Feature-off Wordle is a soft failure**: `today` returns 200 with
  `available:false`, everything else 503/disabled.

## Symbol map

| Symbol | Role | Inputs → outputs |
|---|---|---|
| `register_wordle_routes` | Wordle HTTP composition | app, config, db, identity, source → registers groups, returns the shared limiter |
| `GuessRateLimiter`, `GuessRateLimiter.allow` | process-local request guard | owner id, time → bool |
| `GuessInput`, `GuessCheckInput` | guess/check bodies | word + request id; word |
| `_game_payload` | response shaper | game view → dict, `answer` only for a terminal game |
| `_game_or_unavailable` | `ensure_game` adapter | db, owner, day → game or coded error |
| `_scheduled_day` | fallback date | timezone → date or 503 |
| `_ensure_today` | puzzle adapter | db, config, source → puzzle or coded error |
| `_register_reset_route` | reset | app, config, db, identity, source, limiter → registers `reset` |
| `_register_player_routes` | today/guess/stats | same → registers `today`, `guess`, `stats` |
| `_register_check_route` | list check | app, config, db, identity, source → registers `check` |
| `_register_hint_route` | give-up line | same → registers `GET /v1/wordle/hint`: `{spoken}` from `give_up_speech` (a hint mid-game, the answer once over); records nothing, spends no attempt; 503 when disabled |
| `_register_refresh_route` | internal refresh | app, config, db, source → registers `refresh` |
| `WordleToolInput`, `ROUTES` | tool body and path→action map | turn/request/word/confirm; six path keys (`wordle-hint` → `hint`, the worker's give-up line) |
| `register_wordle_tool_routes`, `make`, `route` | tool registration and shared handler | app, config, db, `run_tool`, source → six routes; `make` closes over one action, `route` delegates to `run_tool` |
| `register_action_routes` | settings/action composition | app, db, identity, `owned`, catalog, approved ids → registers `get_settings`, `update_settings`, `submit`; initialises `app.state.action_handlers` |
| `ActionSubmission`, `SettingsSubmission` | request bodies | fields + `validate_action`/`one_input` → validated models |
| `SettingsActionResult`, `NavigationActionResult`, `HandledAction`, `UnhandledAction`, `ActionResponse` | response union | dispatch outcome → discriminated response |
| `register_system_routes`, `_register_identity_routes`, `_register_conversation_routes`, `_register_catalog_routes` | system composition | app, config, catalog, approved voice ids, db, identity, `owned`, clock → health/identity, conversation and catalog routes |
| `AccountReset` | the reset body: `confirm: Literal["RESET"]`, extra fields forbidden | a bare or mistyped POST never wipes an account |
| `MemoryModeUpdate`, `_conversation_payload` | memory-mode body and conversation DTO | mode override; conversation + account default → payload |

## Tests

Wordle HTTP: `tests/test_wordle_api.py`, `tests/test_wordle_lifecycle.py`,
`tests/test_wordle_source.py`. Wordle tools: `tests/test_wordle_tool_routes.py`,
`tests/test_wordle_worker_tools.py`, `tests/test_wordle_voice_worker.py`.
Actions/settings: `tests/test_actions.py`, `tests/test_action_transactions.py`,
`tests/test_voice_ui_commands.py`, `tests/test_worker_speaking_speed.py`.
System/identity: `tests/test_identity.py`, `tests/test_memory_mode_routes.py`,
`tests/test_memory_mode_chat.py`, `tests/test_voices.py`,
`tests/test_conversation_delete.py`, `tests/test_forget_leak.py`.
