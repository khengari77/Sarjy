# App-state block

Each turn the model gets one short, trusted message that says what the app shows right now: the things the user
controls by voice or talks about. Without it the model guessed at settings it could not see ("I've switched you to
dark mode" when nothing changed, or naming a voice that was not in use). The system prompt tells it the message is
authoritative (`APP_STATE_RULE` in [`apps/api/app/domain/policy.py`](../../../../apps/api/app/domain/policy.py)).

```text
Current app state (from the application, authoritative):
- Theme: dark
- Captions: on
- Speaking speed: 1.0x
- Voice: Zeus (male)
- Memory for this chat: automatic (account default: automatic)
- Wordle: open, in progress, 4 guesses left
- Wordle guess waiting for a yes or no: no
- Microphone: on
- Open panel: none
```

## Where each item comes from

| Item | Source | Part |
|---|---|---|
| Theme (`light`/`dark`, as resolved in the browser) | `ui.state` from the web | client |
| Captions, speaking speed | `user_settings` (locked turn-start read) | server |
| Voice name and gender | the call's TTS voice (session pipeline) and the saved choice, looked up in the Deepgram table | server |
| Memory mode for this chat and the account default | `effective_memory_mode` of the conversation and account modes | server |
| Wordle popup open or closed, a guess awaiting yes or no | the worker's `WordleClientState` (the existing `wordle.*` control flags) | client |
| Wordle status and guesses left | `wordle_games`/`wordle_guesses`, read only while the popup is open | server |
| Microphone muted, open panel (help, Memories, conversation history, none) | `ui.state` from the web | client |

## Pure rules: `apps/api/app/domain/app_state.py`

[`apps/api/app/domain/app_state.py`](../../../../apps/api/app/domain/app_state.py) has no I/O and is shared by the
API and the voice worker (the worker build copies `app/domain`).

| Symbol | Behaviour |
|---|---|
| `APP_STATE_ID` | `"app_state"`: the block's synthetic record id in a compiled selection, like the instructions' `"system"`. It never propagates as a dependency (`_dependency_ids`, the receipt's `_record_ids` and `_quoted_records` skip it). |
| `APP_STATE_HEADER` | The block's first line; a system message starting with it is the block. |
| `ClientState`, `ServerState` | Frozen dataclasses, every field optional; `None` means unknown and renders no line. |
| `client_state`, `server_state` (`raw`) | Validate field by field: an enum outside its allowed values, a non-bool flag, a speed outside 0.8–1.2, an unknown voice id or guesses outside 0–6 are dropped, never echoed. Unknown keys are ignored, so no free text reaches the prompt this way. Helpers: `_choice`, `_flag`, `_speed`, `_voice`, `_guesses_left`. |
| `state_json` | The known fields only; stored in the turn snapshot under `app_state` as `{"server": ..., "client": ...}`. |
| `render_app_state(server, client)` | The exact text: fixed order and wording, no timestamps, one line per known item (`_voice_line`, `_memory_line`, `_wordle_lines`); empty when nothing is known. A pending guess is shown only while the popup is open. |
| `stored_app_state(stored, client)` | The block for a snapshot's server part and a newer client report: what the worker renders to predict the next request. |
| `is_app_state_message` | Whether a compiled message is the block. |

## Turn start

[`apps/api/app/services/app_state.py`](../../../../apps/api/app/services/app_state.py):
`server_app_state` (`db`, `owner_id`, `settings`, `pipeline`, `conversation_mode`, `account_mode`,
`wordle_open`, `default_voice_id`) builds the server part from what the locked turn-start statement already read.
Its `saved_voice_id` is the voice the user will hear: the saved choice, or `config.default_voice_id` when none is
saved. The worker switches the live voice to it before the reply (#112), so the voice line names it alone. Only while the
worker reports the popup open does `wordle_progress` run one extra statement (the owner's most recently updated game
and its guess count), so an ordinary turn keeps its statement budget.

`turn_start` reads the owner's settings once (`_user_settings`), validates the worker's `ui_state` body field (a dict of at most 16 keys; the worker's own
`wordle_open` flag overrides any value inside it), renders the block, and passes it to `compile_turn_context(...,
app_state=...)`. The compiler places it after memories, history and tool results, immediately before the current
user message, as a `system` message; `_truncate` never drops it (system items are protected). It is never in the
system prefix, so the provider's cached prefix is unchanged, and it is compiled fresh each turn and never stored as
a turn, so it appears exactly once. The snapshot keeps both validated parts; the prompt hash covers the block.

The worker's snapshot reader (`snapshot_request._safe_projection`, and `_metadata_role` for the metadata path)
keeps the block as a system message only when its id is `APP_STATE_ID`, its selection role is `system` and its text
starts with the header; any other later system message is still treated as legacy lower-trust data.

## Prediction (speculative start)

The worker predicts the next request as "previous compiled request + stored reply (only if completed) + the new
user message" and uses a speculative call only if the compiled request is identical (`speculation.py`). The block is
mirrored in the same way the compiler builds it: `predict_next(..., app_state=...)` removes the previous block,
appends the stored reply (completed as stored, interrupted marked, see `predict_next`), then appends the current block, which the worker renders with `stored_app_state` from the
last turn start's server part and its newest client report (`SarjyAgent.client_app_state`).

Any change to what the block shows calls `note_context_changed`, so nothing is predicted from stale state:

- a `ui.state` report that changes a value, or a change of the Wordle popup or pending guess (`apply_control`
  with `on_change`);
- a voice command this worker applied (`_publish_command`);
- a change made in the app (settings, memory mode, Wordle): the server's `sarjy.context` notice.

## Web: `ui.state`

[`apps/web/src/lib/audio/uiStateSync.ts`](../../../../apps/web/src/lib/audio/uiStateSync.ts):
`createUiStateSync` (`send`, `delayMs`) sends `{type: "ui.state", theme, microphone_muted, panel}` on `sarjy.control`
when the state changes, debounced by `UI_STATE_DEBOUNCE_MS` (150 ms), never twice for the same state, and again on
every connect or agent status (a message published before the room connected is dropped). `uiPanel` names the panel
in front (help, then Memories, then conversation history). Types: `UiState`, `UiStateMessage`, `UiPanel`.

[`apps/web/src/lib/audio/uiStateBinding.svelte.ts`](../../../../apps/web/src/lib/audio/uiStateBinding.svelte.ts):
`bindUiStateSync(read)` wires that sync into a component. `+page.svelte` calls it once with the runtime, the resolved
theme, `voice.muted` and the open panels (`OpenPanels`). One effect sends every change. A second subscribes to the
runtime's events through a `$derived`, so only a new runtime re-subscribes; a theme or panel change does not. The
third disposes the pending send with the page. It is not unit-tested: the web tests run in Node, where Svelte's
server build never runs effects.

The worker keeps the newest report in `ClientUi`
([`services/voice-agent/ui_state.py`](../../../../services/voice-agent/ui_state.py)), validated with the same
`client_state` and limited to `WEB_FIELDS`; `ClientUi.update` says whether anything changed.

## Tests

- `tests/test_app_state.py`: rendering, invalid values dropped, placement and prefix stability, the budget, snapshot
  hash, the prompt rule and its length, and turn start end to end (server and client parts, Wordle progress).
- `tests/test_speculation_crosscheck.py`: a scripted conversation through the real `turn/start` and `turn/finalize`
  routes and the worker's own speculation code; every covered turn is predicted exactly, a UI change starts no
  speculation and the stale prediction would have missed.
- `tests/test_worker_context_notice.py`: `ui.state` and Wordle flags count as a change only when they change
  something, and never from an agent.
- `apps/web/src/lib/audio/uiStateSync.test.ts`: debounced sends, no duplicates, re-send on connect.
