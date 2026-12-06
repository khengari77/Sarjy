# Voice support modules

The modules here support the call machine without owning its transitions: timing
marks, the parallel startup probe, microphone controls, the error vocabulary,
meters, page lifecycle, the catalog and conversation stores, conversation
switching, the stage projection, the composition root and the browser effects of
whole-utterance commands. Most are small and pure; the stores are the only ones
that issue HTTP calls.

## voice/callTiming.ts

### Purpose

A dev/opt-in stopwatch for call start. It records named marks relative to the
first mark and emits a single report; every failure is swallowed so timing can
never change how a call behaves.

### Where it sits

`connection.ts`, `sessionAttempt.ts`, `startupSetup.ts`, `greetingStart.ts` and
`audio/voice-runtime.ts` all take a `CallTimer` and call `mark`. It is not on
the audio path; it only observes it.

### Walkthrough

`createCallTimer(now?)` returns a no-op object when timing is disabled. Timing is
enabled in a dev build or when `browserStorage().getItem('sarjy:call-timing')`
is `'1'`. The real timer keeps a `Map` of marks, an anchor (the time of the
first mark), a `finished` flag, an optional mark name to report on, and a
report timer.

`mark(name)` ignores a mark after the report or a repeated name (first
occurrence wins), records `now() - anchor` and emits immediately when the name
is the armed report mark. `report()` builds `marks` rounded to whole
milliseconds and `steps` as the differences between consecutive marks in
insertion order, then calls `emitReport`, which logs
`console.info('[Sarjy call-start]', payload)` and sets `window.__sarjyCallStart`;
later calls return null. `reportOn(markName, maxMs)` arms one report: an
already-recorded mark emits at once, otherwise a timer emits after `maxMs` from
the anchor (or, when no anchor exists, anchors at `now` and records `press`
as 0). `cancel()` drops the pending report and the armed mark.

Marks used by the call path: `press`, `conversation_ready`, `mic_ready`,
`session_request_start`, `session_response`, `room_joined`, `room_connected`,
`agent_state_first`, `first_agent_audio`, `agent_speaking`,
`greeting_started`, `greeting_audio_playing`,
`greeting_hold_released_connected`, `greeting_hold_released_timeout`,
`greeting_ended`, `greeting_failed`, `mic_started`.

### Invariants and gotchas

- A disabled timer returns an object whose methods do nothing and whose
  `report` returns null; callers never branch on `enabled`.
- `connection.ts` arms `reportOn('first_agent_audio', CALL_REPORT_MAX_MS)` and
  describes why: "The report must wait for the first agent audio: reporting at
  connect would lose that mark and everything after it. Cap the wait from the
  press."
- `report()` is idempotent and ignores marks taken afterwards.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CALL_REPORT_MAX_MS` | Cap for the pending report. | — (`30_000`) | Measured from the press. |
| `CallTimingReport` | Report shape. | — | `marks` and `steps`, both keyed by mark name. |
| `CallTimer` | Timer seam. | — | `enabled`, `mark`, `report`, `reportOn`, `cancel`. |
| `createCallTimer` | Builds a real or no-op timer. | clock -> `CallTimer` | Enabled only in dev or with the storage flag. |

## voice/startupSetup.ts

### Purpose

Run conversation creation and microphone permission in parallel so the session
request waits only for the slower one, and never throw a microphone denial.

### Where it sits

Called by `connect` in `connection.ts`. It calls `deps.ensureConversation`,
`deps.getConversationId` and `ensureMicrophoneAccess` from
`../../../../apps/web/src/lib/audio/microphone.ts`.

### Walkthrough

`prepareStartup(deps, microphone, timer)` reads the current conversation id. If
none exists it starts `ensureConversation()`; it starts
`ensureMicrophoneAccess()` only for a microphone call and captures a rejection
into `micError`. It awaits both with `Promise.all`, marks `conversation_ready`
(either immediately for an existing chat or after creation) and `mic_ready` when
microphone access succeeded. It returns `{conversationId, micError}`, or `null`
when there is no conversation id.

### Invariants and gotchas

- "A denied microphone still consumes no session; the caller surfaces its code."
  (code comment).
- A `micError` is an unknown object, not a code; `connect` maps it with
  `errorCode`.
- The text-only path starts no microphone probe.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `StartupSetup` | Result of the parallel probe. | — | `conversationId` and `micError`. |
| `prepareStartup(deps, microphone, timer)` | Creates the chat and probes the microphone together. | deps, boolean, timer -> `Promise<StartupSetup \| null>` | Never throws; returns null without a conversation id. |

## voice/voiceControls.ts

### Purpose

Mute/unmute, interrupt, microphone retry and typed text over a live runtime,
with a concurrency guard and an ownership re-check after every await.

### Where it sits

Called by `connection.ts` (`connect` for the already-live path) and
`connectionActions.ts`. It calls the runtime's `startMicrophone`,
`stopMicrophone`, `interrupt` and `sendText`, the meters, and the error helpers.

### Walkthrough

`toggleVoiceMute(state, deps)` returns unless there is a live session and no
microphone action is already running for this state (a module-level
`WeakSet<VoiceState>`). It records the session id and the previous mute value,
adds the guard, and either awaits `startMicrophone` (and then unmutes plus starts
the mic meter) or awaits `stopMicrophone` (and then mutes plus stops the meter).
After the await it returns without writing if the live session was replaced or
`muted` changed meanwhile. Success clears a microphone error; a failure sets a
`MICROPHONE_*` code only when the same session is still live. The guard is
always removed.

`interruptVoice(state, deps)` returns unless live, awaits `runtime.interrupt`,
then writes `agentState = 'listening'` and clears an agent-clearable error only
if the same session is still live.

`retryVoiceMicrophone(state, deps)` is the same shape as the unmute half of the
toggle: it restarts the microphone without tearing the call down, sets
`muted = false`, starts the mic meter and clears a microphone error, with the
same guards.

`sendVoiceText(state, deps, text)` fires `runtime.sendText` only when live.

### Invariants and gotchas

- "One in-flight microphone action per connection; ignore concurrent clicks."
  (comment on `microphoneActions`).
- A fatal error survives a successful control: `clearMicrophoneError` only
  clears a non-fatal `MICROPHONE_*` code. `voiceControls.test.ts` pins "keeps
  SESSION_RELEASE_FAILED through an unmute".
- A stale resolution must not unmute a replacement; the tests pin "ignores an
  unmute that resolves after the call was replaced".
- A second retry while one is pending is ignored because the guard is set.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `toggleVoiceMute(state, deps)` | Mutes or unmutes the live microphone. | state, deps -> `Promise<void>` | One in-flight action; re-checks ownership and mute value. |
| `interruptVoice(state, deps)` | Interrupts the agent. | state, deps -> `Promise<void>` | Live only; sets `agentState = 'listening'` when still owned. |
| `retryVoiceMicrophone(state, deps)` | Restarts the microphone without ending the call. | state, deps -> `Promise<void>` | Same guards; a failure keeps a retryable code. |
| `sendVoiceText(state, deps, text)` | Sends a typed chat message. | state, deps, text -> `Promise<void>` | No-op when not live. |

## voice/errors.ts

### Purpose

The voice error vocabulary, the fatal/recoverable split, and the mapping from a
thrown value to a code.

### Where it sits

Used by the connection, the event reducer, the attempt, conversations, selection,
`chat/session.ts`, `stageView.ts` and the page.

### Walkthrough

`isFatalVoiceError(code)` tests membership in the fixed set `CONNECTION_LOST`,
`SESSION_ENDED`, `SESSION_EXPIRED`, `SESSION_RELEASE_FAILED`, `TOKEN_EXPIRED`,
`ACCOUNT_SESSION_REQUIRED`, `GREETING_UNCONNECTED`, `HTTP_401`, `HTTP_403`.
`isMicrophoneErrorCode(code)` checks the `MICROPHONE_` prefix.
`isAgentClearableError(code)` is true for a non-empty code that is neither fatal
nor a microphone code. `setVoiceError(state, code)` writes the code unless the
current code is fatal and the new one is not; it never clears.
`microphoneErrorCode(error)` maps through `errorCode` and falls back to
`MICROPHONE_UNAVAILABLE` when the result is not a microphone code.
`errorCode(error)` returns `Error.message` when it matches `^[A-Z0-9_]+$`, maps
`NotAllowedError`/`SecurityError` to `MICROPHONE_PERMISSION_DENIED`, maps
`NotFoundError`/`OverconstrainedError` to `MICROPHONE_NOT_FOUND`, and otherwise
returns `API_UNAVAILABLE`.

### Invariants and gotchas

- Fatal errors keep the error overlay and the reconnect action; every other error
  is a notice over the live phase "so a denied microphone cannot paint the orb red
  for the rest of the call" (module comment).
- "Fatal codes may only be replaced by another fatal code. Clearing is an
  explicit recovery path and never goes through this helper." (comment on
  `setVoiceError`).
- `SESSION_ENDED`, `SESSION_EXPIRED` and `TOKEN_EXPIRED` are reserved: the module
  comment states no web producer exists for them.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `isFatalVoiceError(code)` | Is the code in the fatal set? | string -> `boolean` | Fixed set; no dynamic registration. |
| `isMicrophoneErrorCode` | Is it a `MICROPHONE_*` code? | string -> `boolean` | Prefix test. |
| `isAgentClearableError(code)` | Can a healthy agent event clear it? | string -> `boolean` | Non-empty, non-fatal, non-microphone. |
| `setVoiceError(state, code)` | Write a code with precedence. | state, code -> `void` | Fatal is replaced only by fatal; never clears. |
| `microphoneErrorCode(error)` | Keep a microphone code or fall back. | unknown -> `string` | Always returns a `MICROPHONE_*` code. |
| `errorCode(error)` | Map a thrown value to a code. | unknown -> `string` | Regex, DOMException names, else `API_UNAVAILABLE`. |

## voice/meters.ts

### Purpose

Turn the local microphone stream and the remote audio analyser into the two
0–1 levels the orb consumes.

### Where it sits

Created by `studio.ts`; `setupMeters` runs at the end of a successful attempt,
`teardownMeters` on a drop or end, and the microphone half is controlled by
`voiceControls.ts`. It calls `createEnvelopeMeter` from
`../../../../apps/web/src/lib/orb/audioEnvelope.ts` and
`runtime.microphoneStream()`/`runtime.remoteAudioLevel()`.

### Walkthrough

`createMeterController(levels, getRuntime, getLive, getMuted)` keeps one
`EnvelopeMeter` and one interval. `startMicMeter` stops any existing meter and
returns unless the call is live and unmuted; it takes the runtime stream and
creates the envelope meter. `stopMicMeter` disposes it and zeros `micLevel`.
`startOutputMeter` returns early when the interval already exists; otherwise an
80 ms interval writes `levels.micLevel = micMeter?.level() ?? 0` and
`levels.outputLevel = runtime.remoteAudioLevel?.() ?? 0`. `stopOutputMeter`
clears the interval and zeros `outputLevel`. `setupMeters` starts both;
`teardownMeters` stops both.

### Invariants and gotchas

- Only one output interval ever exists.
- The output interval also assigns `micLevel`, so a meter started after the
  interval still reaches the orb.
- A muted call has no microphone meter; the orb keeps the assistant envelope
  from the output analyser (`voice-lifecycle.spec.ts` pins the muted-envelope
  case).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `LevelState` | Writable levels. | — | `micLevel` and `outputLevel`, 0–1. |
| `MeterController` | The surface the connection uses. | — | `startMicMeter`, `stopMicMeter`, `startOutputMeter`, `stopOutputMeter`, `setupMeters`, `teardownMeters`. |
| `createMeterController(levels, getRuntime, getLive, getMuted)` | Builds the controller. | levels, getters -> `MeterController` | Refuses a mic meter when not live or muted; one interval. |

## voice/pageLifecycle.ts

### Purpose

Bind the runtime event stream to the page and clean everything up on unmount or
`pagehide`, with a poll for an expired session.

### Where it sits

Called by `studio.ts` (`bindVoicePage`). It subscribes to the runtime, runs the
bootstrap callback, installs the `pagehide` handler and the 2.5-second interval,
and returns the cleanup the composition root calls.

### Walkthrough

`bindVoicePage(options)` subscribes with a wrapper that drops any event whose
`epoch` differs from `options.runtime.epoch`, then fires `options.bootstrap()`
without awaiting it. It adds the `pagehide` handler: stop the greeting, and if a
session is live POST `/api/v1/voice/sessions/<id>/end` with `keepalive` and a
JSON content type, swallowing failures. The interval runs every 2500 ms: a live
session whose `expires_at` is at or before `Date.now()` triggers `endExpired`,
otherwise a live session triggers `refresh`.

The returned cleanup stops the greeting, removes the listener, clears the
interval, unsubscribes, fires `runtime.disconnect()` without awaiting it, and
POSTs the end request through `api.request` when a session is live.

### Invariants and gotchas

- Epoch filtering is a second line of defence after the runtime's own `active`
  checks.
- The page-hide fetch is best effort; the code comment says "best effort: worker
  departure remains the fallback".
- The cleanup never throws: both network calls drop errors.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `PageLifecycleOptions` | Page wiring inputs. | — | `runtime`, `onEvent`, `bootstrap`, `getLive`, `endExpired`, `refresh`, optional `stopGreeting`. |
| `bindVoicePage(options)` | Subscribes, bootstraps, polls and returns cleanup. | options -> `() => void` | Drops stale epochs; end requests are best effort. |

## voice/catalog.ts

### Purpose

The voice-picker store: a paged catalog search plus the server-owned saved
voice, with one revision-conflict retry.

### Where it sits

Created by `studio.ts`, which feeds `onSettings` into the page's hydration and
prefetches greetings for the saved voice, and `onVoiceSaved` into the command
store. The page calls `load`, `load(true)` and `remember`; the connection calls
`loadSettings` through `resyncSettings` and `onVoiceFallback`.

### Walkthrough

`load(more)` returns while loading, sets `loading`, and requests
`voices?search=...` (adding `next_page_token` for a later page). A later page
merges with `mergeVoices`; a fresh search replaces the list. It stores
`nextPage` and `loadedSearch`, and puts the error message (or
`VOICE_CATALOG_UNAVAILABLE`) in `state.error`.

`loadSettings()` fetches the authoritative settings and calls `applySettings`,
which writes `revision`, `savedVoiceId`, `voiceId` (the saved voice) and clears
`settingsError`, then calls `onSettings`. A failure is silent: "The server still
resolves its configured default when a call starts."

`remember()` returns while saving or when the picker already equals the saved
id; otherwise it calls `save(state.voiceId)`. On
`SETTINGS_REVISION_CONFLICT` it reloads settings and retries once; a second
failure reverts `voiceId` to `previous`, captured from `savedVoiceId` at entry —
the last server-confirmed voice, not the pre-attempt picker value — and writes
the error. Any other failure reverts to the same value and writes the error.

`save(voiceId)` builds the request id `voice:<revision>:<voiceId|default>`,
calls `saveVoiceSelection`, applies the returned settings, and emits a synthetic
`CommandResult` through `onVoiceSaved`: action `SelectApprovedVoice`, kind
`executed` or `unchanged`, with the spoken copy "Voice set to X." or "X is already your voice."

### Invariants and gotchas

- "Load the authoritative server settings. Never fall back to localStorage."
  (code comment).
- A picker change during a call takes over at Sarjy's next reply: the worker reads the saved voice from each
  turn's settings and switches the live voice (#112).
- The conflict retry exists so another tab's committed revision is adopted
  instead of leaving the picker stale until reload.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CatalogState` | Picker and settings state. | — | `voiceId`, `savedVoiceId`, `revision`, `voices`, `search`, `loadedSearch`, `nextPage`, `loading`, `saving`, `error`, `settingsError`. |
| `initialCatalogState` | Empty state. | initial id -> `CatalogState` | `savedVoiceId` starts equal to the supplied id. |
| `createCatalogStore(state, options?)` | Builds the store. | state, callbacks -> `{load, loadSettings, remember}` | One revision-conflict retry; settings failures are silent. |

## voice/conversations.ts

### Purpose

The conversation list and history store: epoch-guarded loads and refreshes,
title polling while a chat has the sentinel title, delete, and a bounded
automatic retry of the list.

### Where it sits

Created by `studio.ts`; `connection.ts` uses it through `ConnectionDeps`
(`ensureConversation`, `getConversationId`, `refresh`, optional
`newConversation`); `selection.ts` drives selection; the page and the history
panel read `state`.

### Walkthrough

`load(scheduleOnFailure)` returns when disposed, cancels any auto retry, takes a
new `listEpoch`, clears the error and sets `loading`, then GETs
`conversations`. A response whose epoch is stale is dropped. On failure it
records `errorCode(error)` and schedules an auto retry only when the call asked
for one, the code is not an auth code and the visible list is empty. `finally`
clears `loading` only when the epoch still matches.

`scheduleAutoRetry` walks `AUTO_RETRY_DELAYS_MS` (`1500`, then `4000`), setting
`listRetrying`; it stops when disposed or when the delays are exhausted.
`reload` restarts the schedule; `retry` is the manual path and starts no new
schedule. `dispose` sets `disposed`, bumps `listEpoch` and cancels the timer.

`refresh()` reads `state.current`, takes a new `selectionEpoch` and returns when
there is no current chat. It checks whether the selected chat still carries
`UNTITLED_TITLE`; only a refresh that also fetches the list bumps `listEpoch`.
It fetches history (`fetchConversation`) and, when needed, the list in parallel,
and writes turns, tool calls and the list only when the selection epoch and the
list epoch still match.

`createChat()` POSTs a conversation and prepends it to the list.
`ensureConversation()` calls `createChat`, selects the new id, and sets empty
turns and tool calls without a refresh, because "the create response is already
the whole state". `select(id)` ends a live call first, then sets `current` and
refreshes. `remove(id)` bumps `listEpoch`, deletes, removes locally, clears the
selection and history when it was current, and reloads; a failed refresh is
swallowed because "The delete is confirmed".

### Invariants and gotchas

- "a stale list on screen is better than a retry loop" (code comment on the
  retry condition).
- Auth codes never auto-retry: `AUTH_ERROR_CODES` includes
  `ACCOUNT_SESSION_REQUIRED`,
  `DEMO_SESSION_REQUIRED`, `HTTP_401`, `HTTP_403`.
- Title polling stops as soon as the chat no longer has the sentinel title.
- `refresh` does not catch its own errors; callers (`endCall`, the poll) swallow
  them.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ConversationState` | List, selection and history. | — | `loading` starts true; `listRetrying` marks a scheduled auto retry. |
| `initialConversationState()` | Empty state. | — -> `ConversationState` | No current chat; loading true. |
| `createConversationStore(state, deps)` | Builds the store. | state, `{getLive, endVoice}` -> `ConversationStore` | Epoch guards on every write; bounded auto retry. |
| `ConversationStore` | Store return type. | — | `ReturnType<typeof createConversationStore>`. |

## voice/selection.ts

### Purpose

Conversation switching and creation while a call may be live or connecting,
using a pending-intent confirmation dialog.

### Where it sits

The page creates the controller; `studio.bootStudio`'s `newConversation` uses
`create()`. It calls `cancelConnect`, `endVoice`, the conversation store's
`select`, `createChat`, `refresh` and `remove`, and wraps every action in
`deps.run`.

### Walkthrough

`requestSelect(id)` is a no-op for the current id. With a live call it stores
`{type: 'switch', id}` as the pending intent (the stage shows the dialog). While
connecting it cancels the attempt and then selects; when idle it selects
directly, both inside `deps.run`.

`confirmSwitch()` clears the pending intent, ends the live call, then either
creates and selects a new chat (`type: 'create'`) or sets `current` and
refreshes (`type: 'switch'`).

`create()` returns false and stores `{type: 'create'}` when a call is live. While
connecting it cancels, creates and selects; otherwise it creates and selects.
It returns whether a chat was created.

`remove(id)` runs the store's delete and returns the error code, or `''` on
success.

### Invariants and gotchas

- A switch or create while connecting cancels first, so the new chat never
  inherits the old admission.
- `create()` returning false is the page's signal that the dialog is open, not
  that creation failed.
- All store work runs through `deps.run`, so the page can serialize busy work and
  surface a failure.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `SelectionDeps` | Page services for selection. | — | `voice`, `getPending`/`setPending`, `run`, `cancelConnect`, `endVoice`, `getConversations`. |
| `createSelectionController(deps)` | Builds selection actions. | deps -> `{requestSelect, confirmSwitch, create, remove}` | Live call defers to the dialog; connecting call is cancelled first. |

## voice/stageView.ts

### Purpose

The pure projection from `VoiceState` to the stage: phase, interrupt flag, error
text and the orb presentation. It is the only place that decides phase
precedence for the UI.

### Where it sits

Called by `+page.svelte` as
`deriveStage(voice, devOverlay, theme)`. It calls
`phaseFromAgentState`/`phaseFromTransportStatus` and `friendlyVoiceError` from
`../../../../apps/web/src/lib/audio/livekitAdapter.ts`, and
`deriveOrbPresentation` from `orbState.ts`.

### Walkthrough

The phase is `'disconnected'` when `connectionLost`, otherwise the agent-state
mapping if an agent state exists, otherwise the transport mapping, otherwise
`'idle'`. `hasError` is a non-empty code; `hasFatalError` uses
`isFatalVoiceError`; `errorOverlay` is true only when the call is not live or
the error is fatal.

The overlay passed to the orb is the explicit dev overlay when it is not
`'none'`, else `'error'` for an error overlay, else `'muted'` when the call is
live and muted, else `'none'`. The orb state also gets `micActive` (live and
unmuted), `sessionId`, `connectionReady` (live and not lost) and the two levels.

The status label is overridden to the disconnected label when the connection is
lost, to `RECONNECTING_LABEL` while a live transport is reconnecting, and
otherwise uses the presentation label. `canInterrupt` is true only for
`thinking` and `speaking`; `errorText` is the friendly copy or `''`.

### Invariants and gotchas

- "A lost connection outranks whatever the agent or transport last reported:
  otherwise the orb keeps its previous colour while the UI says 'Connection
  lost'." (code comment).
- "A fatal error takes the error state (red) and offers retry. A recoverable
  error is only a notice: the live phase keeps its own overlay and actions, so
  the orb cannot stay red (and offer reconnect) for the rest of the call."
- The page live region reads this label, so it must match the visible stage
  wording instead of saying "Connecting…" or "Something went wrong".

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `StageView` | Projection result. | — | `phase`, `canInterrupt`, `errorText`, `presentation`. |
| `deriveStage(voice, overlay, theme)` | Derives the whole stage. | state, dev overlay, theme -> `StageView` | Pure; lost connection wins; fatal error wins the overlay. While `voice.connecting` and not live, an idle or disconnected transport reads as `connecting`, so the stage says "Connecting…" from the press rather than "Ready" during the microphone, conversation and session steps. |

## voice/studio.ts

### Purpose

The composition root: builds the runtime, meters, catalog, connection,
conversation store and page binding from the page's reactive state, and returns
them plus one cleanup.

### Where it sits

Called only by `+page.svelte` in `onMount`. It calls `createVoiceRuntime`,
`createMeterController`, `createCatalogStore`, `createVoiceConnection`,
`createConversationStore` and `bindVoicePage`, and `request` for the bootstrap.

### Walkthrough

`bootStudio(options)` first applies dev-only query fixtures in a dev build:
`?phase=` sets a transport status (`idle`, `disconnected`, `connecting`) or an
agent state (`listening`, `thinking`, `speaking`), and `?overlay=` sets the dev
overlay. It reads `browserStorage()` and removes the retired `sarjy-voice-id` key
("Voice selection is server-owned").

It creates the runtime, the meters over `voice`, a catalog store whose
`onSettings` hydrates settings and prefetches greetings for the approved voice
and whose `onVoiceSaved` forwards to the command store, then the connection.
The connection's `resyncSettings` and `onVoiceFallback` both call
`catalogStore.loadSettings`; `getVoice` returns the picker's id and display
name; `getConversationId` reads `conversation.current`; `ensureConversation`
and `refresh` close over the conversation store declared afterwards, which is
safe because they run later.

The conversation store is created with `getLive` reading `voice.live` and
`endVoice` calling `connection.end`. `bindVoicePage` gets the bootstrap that
POSTs `demo-session`, loads settings and reloads the list, but selects no
chat: the page opens on a new conversation that the first call or message
creates (`ensureConversation`; owner, 2 Dec; pinned by `test/history.spec.ts`
"opening Sarjy starts a new conversation…"); `endExpired` calls `connection.end`; `refresh` refreshes history;
`stopGreeting` calls the connection's stop.

It returns `{runtime, connection, conversations, catalogStore, cleanup}`, where
`cleanup` disposes the conversation store, invalidates command effects, tears
down meters and runs the page cleanup.

### Invariants and gotchas

- The dev fixtures only exist under `import.meta.env.DEV`; production ignores
  the query string.
- "Blocked storage must not abort mount: these are presentation preferences and
  every default below matches the missing-storage behaviour." (code comment).
- `ensureConversation` closes over a later `const`, safe only because the
  connection calls it after `bootStudio` returns.
- Bootstrap failures go through `options.run`, which owns the page's error
  reporting.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `DevOverlay` | Dev-only overlay selector. | — | `'none'`, `'memory_work'`, `'confirming'`, `'muted'`, `'error'`. |
| `StudioBoot` | Page state and callbacks. | — | `voice`, `catalog`, `conversation`, `hydrateSettings`, `applyCommand`, `newConversation`, `setDevOverlay`, `run`, `getLanguage`, `onVoiceError`. |
| `bootStudio(options)` | Wires every store and returns them. | options -> `{runtime, connection, conversations, catalogStore, cleanup}` | One runtime per page; cleanup is idempotent through its parts. |

## voice/commandEffects.ts

### Purpose

Run the browser-owned effects of whole-utterance voice commands (`EndCall`,
`MuteMicrophone`, `NewConversation`) with a safety cap for the effects that wait
on the spoken reply, and make a replayed request id a no-op.

### Where it sits

`connectionActions.handleEvent` sends `command` events to `apply` and calls
`onAgentState` for agent status and transport `disconnected`; `dispose` is the
connection's dispose.

### Walkthrough

`createVoiceCommandEffects(deps)` keeps one `pending` effect and a `generation`
counter; `invalidate` bumps the counter, clears the pending timer and drops the
effect. `schedule(run)` invalidates first, takes a token, arms a timer for
`END_AFTER_SPEECH_CAP_MS` whose callback clears `pending` and runs only for the
same token, and records the current agent state so only a
`speaking -> other` transition fires it.

`apply(result)` sends any non-client action, or any result that is not
`executed`, straight to `deps.apply`. For a client action it revises the spoken
copy when there is no live call (`There is no call to end.` or `There is no call
to mute.`), calls `deps.apply(revised)` and returns when that reports `false`
(the store already applied that request id). `EndCall` schedules `deps.end` only
when live. `MuteMicrophone` mutes once when live and unmuted; it never toggles.
`NewConversation` without a live call creates immediately; with a live call it
schedules `end`, refuses to create when the token changed or `state.live`
survived, creates the chat, and reconnects with `connect(true)` only when
creation did not return false and the token still matches.

`onAgentState()` returns without a pending effect; when `state.live` is null it
invalidates because the user ended first; otherwise it fires the effect when the
recorded state was `speaking` and the new one is not.

### Invariants and gotchas

- "The cap owns the fire when no agent-state transition arrives." (code
  comment).
- `deps.apply` owns idempotency; a replayed request id applies no second effect.
- "Only a call that was live reconnects; the new empty chat stays selected and
  the normal error UI reports a failed reconnect." (code comment).
- A failed release restores the old session, so the async continuation checks
  `state.live` before creating a chat.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `END_AFTER_SPEECH_CAP_MS` | Cap while waiting for the reply to end. | — (`6_000`) | Fires the effect if no state transition arrives. |
| `VoiceCommandEffectDeps` | Effect callbacks and seams. | — | `state`, `apply`, `end`, `connect`, `mute`, `newConversation`, optional timers. |
| `createVoiceCommandEffects(deps)` | Builds the effect controller. | deps -> `{apply, onAgentState, cancelPending, dispose}` | One pending effect; generation invalidates timers and async continuations. |

## Tests

- `../../../../apps/web/src/lib/voice/callTiming.test.ts`,
  `connection-timing.test.ts` — timing marks and the report.
- `../../../../apps/web/src/lib/voice/connection-parallel.test.ts`,
  `../../../../apps/web/test/voice-lifecycle.spec.ts` — parallel startup and
  microphone probe.
- `../../../../apps/web/src/lib/voice/voiceControls.test.ts`,
  `../../../../apps/web/test/call-state.spec.ts` — mute, interrupt, retry,
  replacement guards.
- `../../../../apps/web/src/lib/voice/errors.test.ts`,
  `stageView.test.ts` — error precedence and mapping.
- `../../../../apps/web/test/call-state.spec.ts`,
  `../../../../apps/web/test/calm-centre.spec.ts` — meters through the orb.
- `../../../../apps/web/test/voice-lifecycle.spec.ts`,
  `voice-races.spec.ts` — session lifecycle and concurrent attempts.
- `../../../../apps/web/src/lib/voice/catalog.test.ts`,
  `../../../../apps/web/test/chat.spec.ts` — picker search, paging and save.
- `../../../../apps/web/src/lib/voice/conversations.test.ts`,
  `conversations.retry.test.ts`, `../../../../apps/web/test/history-retry.spec.ts`
  — list and history.
- `../../../../apps/web/src/lib/voice/selection.test.ts`,
  `../../../../apps/web/test/voice-races.spec.ts` — switching while connecting.
- `../../../../apps/web/src/lib/voice/stageView.test.ts`,
  `../../../../apps/web/test/calm-centre.spec.ts`,
  `../../../../apps/web/test/english-first.spec.ts` — stage projection.
- `../../../../apps/web/test/chat.spec.ts` — boot and proxy.
- `../../../../apps/web/src/lib/voice/commandEffects.test.ts`,
  `commandEffects.wiring.test.ts`,
  `../../../../apps/web/test/voice-call-commands.spec.ts`,
  `../../../../apps/web/test/voice-command-parity.spec.ts` — client effects.
