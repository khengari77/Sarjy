# Audio runtime and the LiveKit adapter

`apps/web/src/lib/audio/` owns the LiveKit `Room`. `voice-runtime.ts` translates
room callbacks and agent attributes into the app's `VoiceEvent` vocabulary and
exposes the microphone, interrupt, control and text operations the voice layer
calls. The surrounding modules each cover one concern: agent startup polling,
RPC and data publication, untrusted payload parsing, speaker attribution,
microphone permission, output metering, resource disposal, room listener
hygiene, and the pure mapping from unstable SDK strings to app phases and copy.

Files covered in this doc:

- `../../../../apps/web/src/lib/audio/voice-runtime.ts`
- `../../../../apps/web/src/lib/audio/runtime-factory.ts`
- `../../../../apps/web/src/lib/audio/agentStartup.ts`
- `../../../../apps/web/src/lib/audio/agentRpc.ts`
- `../../../../apps/web/src/lib/audio/controlPayload.ts`
- `../../../../apps/web/src/lib/audio/transcriptSpeaker.ts`
- `../../../../apps/web/src/lib/audio/microphone.ts`
- `../../../../apps/web/src/lib/audio/outputAnalyser.ts`
- `../../../../apps/web/src/lib/audio/disposeAudio.ts`
- `../../../../apps/web/src/lib/audio/roomLifecycle.ts`
- `../../../../apps/web/src/lib/audio/livekitAdapter.ts`

## voice-runtime.ts

### Purpose

Own the `Room`, translate LiveKit callbacks into app events, and implement the
`VoiceRuntime` seam that the call machine uses. It is the only module that talks
to `livekit-client`.

### Where it sits

Created once by `studio.bootStudio` through `runtime-factory.ts`. Every voice
module reaches it through `ConnectionDeps`: the connection, the attempt, the
microphone controls, the meters, cancel/end and the page binding. It is on the
critical path on every call start, every transcript, every caption and every orb
level.

### Walkthrough

`LiveKitVoiceRuntime` keeps the current `room`, a set of attached media
elements, an output analyser, a handler set, `sessionEpoch`, a
`sawTranscriptionSegments` flag, the current `StartupSignal` and a room-binding
disposer. `subscribe(handler)` adds a handler and returns an unsubscribe.
`emit(body)` fans out `{...body, epoch}` to every handler. `active(room, epoch)`
is `this.room === room && this.sessionEpoch === epoch` and guards every
callback.

`connect(config, timing?)` first awaits `disconnect()` with errors swallowed
("A failed previous-call teardown must never fail the call replacing it"), bumps
`sessionEpoch`, resets `sawTranscriptionSegments`, creates a `StartupSignal`,
creates a `Room` and binds:

- `TrackSubscribed`: audio only; marks `first_agent_audio`, attaches the track,
  appends the element to `document.body` and connects it to the output analyser.
- `ActiveSpeakersChanged`: marks `agent_speaking` when any speaker is the agent.
- `TrackUnsubscribed`: detaches every element the track returns, removes each
  from the analyser and the DOM, and forgets it.
- `AudioPlaybackStatusChanged`: emits `audio-blocked` with
  `AUDIO_PLAYBACK_BLOCKED` when the room cannot play audio.
- `Reconnecting` and `Reconnected`: transport `reconnecting` or `connected`.
- `Disconnected`: transport `disconnected`, then wakes the startup signal with a
  `CONNECTION_LOST` error.
- `ParticipantAttributesChanged`: emits the `lk.agent.state` attribute as an
  agent status.
- `DataReceived`: agent participants only; parses the topic and payload with
  `controlEvent` and emits the result.
- `MediaDevicesError`: `MICROPHONE_UNAVAILABLE`.
- `TranscriptionReceived`: sets `sawTranscriptionSegments` and emits one
  transcript event per segment, with speaker `assistant` when the participant is
  the agent and `user` otherwise.

It also registers the `lk.transcription` text-stream handler. That handler reads
all text and emits a transcript only when the room is still active **and** no
real segments were seen; it reads the final flag, segment id and speaker from
`transcriptMetadata`, and emits `TRANSCRIPT_UNAVAILABLE` on a read failure.

The connection then emits transport `connecting`, awaits
`room.connect(config.url, config.token)` (marking `room_joined`), re-checks
activity and any startup error, awaits `room.startAudio()`, re-checks, emits
`starting`, and awaits `waitForAgent` with an `onReady` that marks
`agent_state_first`. The `finally` clears `this.startup` only when it is still
this attempt's signal.

`disconnect()` bumps `sessionEpoch` and calls `disconnectRoom`. That private
method wakes the startup waiter, nulls `startup`, takes the room and nulls
`this.room`, takes the analysers and audio context from the output analyser,
replaces the audio set, calls `disposeAudioResources` synchronously, releases
the room bindings, and calls `disconnectRoomInBackground(room)`.

`microphoneStream()` reads the local microphone publication's
`mediaStreamTrack` and wraps it in a new `MediaStream`, or returns null.
`remoteAudioLevel()` reads the analyser; `startMicrophone` and `stopMicrophone`
toggle the local participant's microphone; `sendText` uses
`sendChatText`; `say` uses `speakExact`; `sendControl` uses
`publishControlFlag`; `interrupt` uses `interruptAgent`; `resumeAudio` starts
room audio.

### Invariants and gotchas

- Every room callback begins with `active(room, epoch)`; a callback from a room
  that has been replaced cannot write state.
- "LiveKit exposes real partial/final segments. Prefer them and keep the
  text-stream reader only as a fallback for publishers that send no segments;
  mixing both would duplicate each utterance." (code comment).
- "Detach resource ownership before awaiting the old room. A replacement
  connection may start while disconnect is pending or rejecting, so the
  outgoing microphone and playback stop synchronously here first." (code
  comment on `disconnectRoom`).
- `TrackUnsubscribed` loops `track.detach()` because LiveKit may return several
  elements.
- A `Disconnected` event during agent startup rejects the wait with
  `CONNECTION_LOST` instead of waiting for the 45-second timeout.
- The `wordle` event variant is emitted for the Wordle UI, which subscribes to
  the same runtime directly; the connection reducer ignores it.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoiceEventBody` | Union of runtime events. | — | `status`, `error`, `audio-blocked`, `command`, `resync`, `wordle`, `transcript`. |
| `VoiceEvent` | Runtime event plus epoch. | — | Epoch is stamped at emit time. |
| `VoiceRuntime` | The seam the voice layer uses. | — | `epoch`, `connect`, microphone, interrupt, text, say, control, disconnect, cancelConnect, subscribe, optional audio helpers. |
| `LiveKitVoiceRuntime` | The concrete runtime. | — | Private room, audio set, analyser, handlers, epoch, segment flag, startup signal, binding disposer. |
| `LiveKitVoiceRuntime.epoch` | Current session epoch. | — -> `number` | Increments on every `connect` and `disconnect`. |
| `LiveKitVoiceRuntime.subscribe(handler)` | Register an event handler. | handler -> `() => void` | Returns the unsubscribe. |
| `LiveKitVoiceRuntime.connect(config, timing?)` | Connect a room and wait for the agent. | config, timer -> `Promise<void>` | Tears down the previous room first; a disconnect during startup rejects. |
| `LiveKitVoiceRuntime.resumeAudio()` | Start room audio (Enable audio). | — -> `Promise<void>` | No-op without a room. |
| `LiveKitVoiceRuntime.remoteAudioLevel()` | Smoothed output level. | — -> `number` | 0 when analysis is unavailable. |
| `LiveKitVoiceRuntime.microphoneStream()` | Wrap the local mic track. | — -> `MediaStream \| null` | Null when the track is absent. |
| `LiveKitVoiceRuntime.startMicrophone()` | Enable the local microphone. | — -> `Promise<void>` | No-op without a room. |
| `LiveKitVoiceRuntime.stopMicrophone()` | Disable the local microphone. | — -> `Promise<void>` | No-op without a room. |
| `LiveKitVoiceRuntime.sendText(text)` | Send a chat message. | text -> `Promise<void>` | Throws `CALL_REQUIRED` without a room. |
| `LiveKitVoiceRuntime.say(text)` | Speak exact text through the agent. | text -> `Promise<void>` | No LLM turn. |
| `LiveKitVoiceRuntime.sendControl(event)` | Publish a control flag. | object -> `Promise<void>` | Dropped unless the room is connected. |
| `LiveKitVoiceRuntime.interrupt()` | Ask the agent to stop speaking. | — -> `Promise<void>` | A room without an agent is already quiet. |
| `LiveKitVoiceRuntime.cancelConnect()` | Abort an in-flight connect. | — -> `Promise<void>` | Delegates to `disconnect`. |
| `LiveKitVoiceRuntime.disconnect()` | Bump the epoch and tear down. | — -> `Promise<void>` | Disposes audio and bindings synchronously. |

## runtime-factory.ts

### Purpose

Create the production runtime, or a DEV-injected fake for browser tests.

### Where it sits

Called only by `studio.bootStudio`.

### Walkthrough

`createVoiceRuntime()` returns
`globalThis.__SARJY_VOICE_RUNTIME_FACTORY__()` when that global is a function in
a dev build, and otherwise constructs `new LiveKitVoiceRuntime()`.

### Invariants and gotchas

- The injection exists only behind `import.meta.env.DEV`, so a production build
  always uses LiveKit.
- The fake must implement the whole `VoiceRuntime` surface; `greetingHarness.ts`
  has a smaller `FakeRuntime` for unit tests that is cast to the interface.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `createVoiceRuntime()` | Builds the runtime. | — -> `VoiceRuntime` | DEV injection wins when present and callable. |

## agentStartup.ts

### Purpose

Wait until the agent participant reports a live conversational state, with one
deadline and an immediate wake on disconnect.

### Where it sits

Called by `voice-runtime.connect`. It reads `Room.remoteParticipants` and the
`lk.agent.state` attribute.

### Walkthrough

`waitForAgent(options)` computes `deadline = Date.now() + 45000` and creates
`aborted`, a promise whose resolver is stored on `startup.wake` so a room
disconnect can wake the loop. While the room is active and before the deadline
it throws `startup.error` if set, finds the agent participant, reads its
`lk.agent.state`, and returns after calling `onReady` and `emit(state)` when the
state is `listening`, `thinking` or `speaking`. Otherwise it races a 100 ms
sleep against `aborted`. After the loop it returns silently when the room is no
longer active, throws `startup.error` when set, and otherwise throws
`AGENT_START_TIMEOUT`.

### Invariants and gotchas

- The 45-second deadline is independent of the proxy's 45-second session-start
  deadline.
- `voice-runtime.test.ts` pins "rejects promptly after a disconnect instead of
  waiting for the 45-second timeout".
- Reconnecting and reconnected events do not abort the wait.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `StartupSignal` | Shared startup state. | — | `epoch`, `error`, `wake`. |
| `AgentStartupOptions` | Wait inputs. | — | `room`, `epoch`, `startup`, `isActive`, `emit`, optional `onReady`. |
| `waitForAgent(options)` | Poll until the agent is live. | options -> `Promise<void>` | Throws `startup.error` or `AGENT_START_TIMEOUT`; returns silently when inactive. |

## agentRpc.ts

### Purpose

The non-conversational RPCs and the control data publication: speak exact text,
interrupt, send chat text, publish a control flag.

### Where it sits

Called by `voice-runtime.ts` only. Both RPCs are best-effort transports; the
caller decides whether a missing room is an error.

### Walkthrough

`agentParticipant(room)` returns the first remote participant with `isAgent`.
`speakExact(room, text)` finds the agent, throws `CALL_REQUIRED` without a room
or agent, and performs `sarjy.say` with `{text}`. `interruptAgent(room)` returns
silently without a room or agent and otherwise performs `sarjy.interrupt` with an
empty payload. `sendChatText(room, text)` throws `CALL_REQUIRED` without a room
and calls `localParticipant.sendText(text, {topic: 'lk.chat'})`.
`publishControlFlag(room, event)` drops the flag unless the room state is the
string `'connected'`, and otherwise publishes reliable JSON on
`sarjy.control`.

### Invariants and gotchas

- The comment on control publication explains that publishing while the room is
  still connecting left livekit-client unable to send data for the rest of the
  call ("PC manager is closed"); flags are re-sent on later status events, so
  nothing is lost.
- The room state is compared as a string so the module stays type-only on
  `livekit-client`.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `agentParticipant` | First remote agent. | room or null -> `Participant \| undefined` | — |
| `speakExact(room, text)` | `sarjy.say` RPC. | room, text -> `Promise<void>` | Throws `CALL_REQUIRED`; never invokes the LLM. |
| `interruptAgent(room)` | `sarjy.interrupt` RPC. | room -> `Promise<void>` | Silently no-ops without an agent. |
| `sendChatText(room, text)` | Chat message on `lk.chat`. | room, text -> `Promise<void>` | Throws `CALL_REQUIRED` without a room. |
| `publishControlFlag(room, event)` | Reliable JSON on `sarjy.control`. | room, object -> `Promise<void>` | Dropped unless the room is connected. |

## controlPayload.ts

### Purpose

Parse untrusted room data-channel payloads into typed events, or drop them.

### Where it sits

Called by the runtime's `DataReceived` handler. It uses
`normalizeCommandResult` from `../../../../apps/web/src/lib/commands/commandStore.ts`.

### Walkthrough

`decode(text)` decodes UTF-8 JSON and returns a plain object, or null for bad
JSON, arrays, primitives and null. `controlEvent(topic, payload)` handles three
topics:

- `sarjy.command`: `{resync: true}` becomes `{type:'resync'}`; any object
  accepted by `normalizeCommandResult` becomes `{type:'command', command}`.
- `sarjy.wordle`: `confirm_guess` is accepted only when `word` matches
  `^[A-Z]{5}$`; `open`, `refresh`, `close` and `confirm_reset` are accepted
  without a payload field.
- `sarjy.error`: accepted only when `code` is `DAILY_BUDGET_EXHAUSTED` or
  `BUDGET_SERVICE_UNAVAILABLE`.

Any other topic returns null.

### Invariants and gotchas

- "A signal only: the client refetches the authoritative board, so this message
  can never carry (or leak) game state. confirm_guess carries only the user's own
  spoken guess, which the client reads back for a yes." (code comment).
- Only the two budget codes become UI errors; every other `sarjy.error` code is
  dropped on purpose.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `controlEvent(topic, payload)` | Map a topic and bytes to an event. | topic, `Uint8Array` -> `VoiceEventBody \| null` | Exact topics; malformed or unrecognised payloads are dropped. |

## transcriptSpeaker.ts

### Purpose

Decide who spoke a transcript segment and read the text-stream headers.

### Where it sits

Used by the runtime's text-stream fallback for `lk.transcription`.

### Walkthrough

`speakerForTranscribedTrack(room, transcribedTrackId)` returns `'user'` when the
id matches a `trackSid` among the local participant's track publications, and
`'assistant'` otherwise (including a missing id).
`transcriptMetadata(room, info)` returns `final` as false only when
`lk.transcription_final === 'false'` (an omitted flag means final), `segmentId`
as `lk.segment_id || info.id`, and the speaker from the helper above.

### Invariants and gotchas

- "Publisher identity is not a speaker signal." (code comment). The transcribed
  track id names the audio track the segment came from.
- "treat an omitted flag as final but never force a provisional stream into a
  final assistant turn." (code comment).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `speakerForTranscribedTrack` | Attribute a segment. | room, id -> `'user' \| 'assistant'` | Missing or unknown id is assistant. |
| `transcriptMetadata(room, info)` | Read final, segment id and speaker. | room, stream info -> `{final, segmentId, speaker}` | Omitted final flag means final. |

## microphone.ts

### Purpose

Preflight microphone permission before a voice session is admitted, so a denial
cannot consume a session slot or start a room with no capture.

### Where it sits

Called by `prepareStartup` in `voice/startupSetup.ts`.

### Walkthrough

`ensureMicrophoneAccess()` throws `MicrophoneError('MICROPHONE_UNAVAILABLE')`
when `navigator.mediaDevices.getUserMedia` is missing, otherwise awaits
`getUserMedia({audio:true})`, stops every probe track immediately and maps a
rejection through `microphoneErrorCode` into a `MicrophoneError`. The
`MicrophoneError` class carries the code as both its message and a readonly
`code`. `microphoneErrorCode(error)` maps `NotAllowedError`/`SecurityError` to
permission denied, `NotFoundError`/`OverconstrainedError` to not found, and
everything else to unavailable.

### Invariants and gotchas

- "The probe stream is stopped immediately; LiveKit opens its own track later."
  (module comment).
- Permission is requested before the session POST, so the API never admits a
  call for a browser that cannot capture.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ensureMicrophoneAccess()` | Probe permission and stop the tracks. | — -> `Promise<void>` | Throws `MicrophoneError` on failure. |
| `MicrophoneError` | Typed microphone error. | code -> `Error` | `code` is readonly and equals the message. |
| `MicrophoneErrorCode` | Allowed microphone codes. | — | Denied, not found, unavailable. |
| `microphoneErrorCode(error)` | Map a DOMException name to a code. | unknown -> `MicrophoneErrorCode` | Unknown names become unavailable. |

## outputAnalyser.ts

### Purpose

Measure the remote playback level for the orb, kept out of the runtime.

### Where it sits

Created by `LiveKitVoiceRuntime`; `attach` runs on `TrackSubscribed`, `detach`
on `TrackUnsubscribed`, `level` from the meters, and `take` from
`disconnectRoom` for disposal.

### Walkthrough

`createOutputAnalyser()` lazily creates one `AudioContext` (with a
`webkitAudioContext` fallback) on the first attach. Each attached element gets a
media-element source, an `AnalyserNode` with `fftSize = 256`, and a source →
analyser → destination chain; the per-element record keeps the source, analyser
and a preallocated float buffer. `level()` averages RMS across all elements,
scales by 4 and clamps to 1. `detach` disconnects and forgets one element.
`take()` returns the current map and context and resets both to empty, so
teardown owns them.

### Invariants and gotchas

- "Analysis is cosmetic: never let it stop remote audio playback." (code
  comment on the empty catch).
- A browser that has no `AudioContext` returns before creating nodes, so the
  element still plays normally.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `OutputAnalyser` | Meter surface. | — | `attach`, `detach`, `level`, `take`. |
| `createOutputAnalyser()` | Builds the analyser. | — -> `OutputAnalyser` | Failures swallowed; one context per analyser. |

## disposeAudio.ts

### Purpose

Synchronous, best-effort disposal of media elements, analyser nodes and the
audio context.

### Where it sits

Called by `LiveKitVoiceRuntime.disconnectRoom` after it has stolen ownership of
the resources.

### Walkthrough

`disposeAudioResources(audio, analysers, context)` visits every element: it
disconnects the element's source and analyser (when present), pauses the
element, clears `srcObject`, removes it from the DOM. Each step is wrapped in
`attempt`, which logs a debug line and continues. It then clears both
collections and fires `context.close()` without awaiting it.

### Invariants and gotchas

- "Playback is stopped above. Browser context closure must not gate teardown."
  (code comment).
- `disposeAudio.test.ts` pins "returns synchronously while browser context
  closure is pending"; `voice-runtime.test.ts` pins "releases audio even when
  room disconnect rejects".

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `disposeAudioResources(audio, analysers, context)` | Dispose all local audio. | set, map, context -> `void` | Every step guarded; context close is fire-and-forget. |

## roomLifecycle.ts

### Purpose

Bind and unbind room listeners, and tear a room down without throwing.

### Where it sits

Used by `voice-runtime.connect` and `disconnectRoom`.

### Walkthrough

`bindRoomEvents(room)` returns `{on, dispose}`. `on(event, handler)` registers
on the room and records an off-handler. `dispose()` runs every recorded
off-handler (splicing the list) and then unregisters the
`lk.transcription` text-stream handler; each step goes through `attempt`, which
logs a debug line and continues. `disconnectRoomInBackground(room)` returns for
a null room, stops the local microphone publication's track in a guarded
`attempt`, then fires `room.disconnect()` and swallows its rejection.

### Invariants and gotchas

- Local cleanup failures are never thrown; they are logged with
  `console.debug`.
- The background disconnect is fire-and-forget because the runtime has already
  detached media synchronously.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `bindRoomEvents` | Track listener registrations. | room -> `{on, dispose}` | Dispose is idempotent through `splice`. |
| `disconnectRoomInBackground` | Stop the mic and disconnect the room. | room or null -> `void` | Swallows every failure. |

## livekitAdapter.ts

### Purpose

The pure mapping from unstable LiveKit and agent strings to app phases, and
from error codes to bilingual copy.

### Where it sits

`stageView.ts` uses the phase mappings and `friendlyVoiceError`;
`chat/words.ts` uses the audio-blocked copy; `VoiceSettings.svelte` uses the
friendly copy for picker and settings errors.

### Walkthrough

`phaseFromTransportStatus(status)` maps `idle` to idle,
`connecting`/`reconnecting`/`starting` to connecting, `connected` to listening,
`disconnected` to disconnected, and anything else to null.
`phaseFromAgentState(state)` maps `initializing`/`connecting` to connecting,
`listening` to listening, `thinking` to thinking, `speaking` to speaking, `idle`
to listening, and anything else to null. `friendlyVoiceError(code, arabic)`
looks the code up in a fixed copy table and returns a generic
"Something went wrong. Try again or end the session." fallback.

### Invariants and gotchas

- "Keep this module pure so mapping rules can be unit-tested without a room."
  (module comment).
- Unknown SDK strings return null, so the orb is never painted with an invented
  phase.
- "Plain-language copy; never leaks keys, provider names or billing details."
  (comment on the copy table).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `phaseFromTransportStatus(status)` | Map a transport status. | string -> `VoicePhase \| null` | Unknown is null. |
| `phaseFromAgentState(state)` | Map an agent state. | string or null -> `VoicePhase \| null` | `idle` is listening. |
| `friendlyVoiceError(code, arabic)` | Bilingual error copy. | code, boolean -> `string` | Fixed table plus a generic fallback. |

## Tests

- `../../../../apps/web/src/lib/audio/voice-runtime.test.ts` — connect order,
  audio attachment, disconnect during startup, teardown on a rejected room
  disconnect.
- `../../../../apps/web/src/lib/audio/voice-runtime-wordle.test.ts` — wordle
  events and the rejected `confirm_guess`.
- `../../../../apps/web/src/lib/audio/controlPayload.test.ts` — topic parsing.
- `../../../../apps/web/src/lib/audio/controlFlag.test.ts` — control
  publication gating.
- `../../../../apps/web/src/lib/audio/transcriptMetadata.test.ts` — speaker and
  final-flag rules.
- `../../../../apps/web/src/lib/audio/microphone.test.ts` — permission mapping
  and probe cleanup.
- `../../../../apps/web/src/lib/audio/disposeAudio.test.ts` — synchronous
  disposal.
- `../../../../apps/web/src/lib/audio/roomLifecycle.test.ts` — binding cleanup.
- `../../../../apps/web/src/lib/audio/livekitAdapter.test.ts` — phase mapping
  and copy.
- `../../../../apps/web/test/voice-lifecycle.spec.ts`,
  `voice-races.spec.ts`, `voice-races-cleanup.spec.ts` — runtime through the
  browser.
- `../../../../apps/web/test/call-state.spec.ts` — an assistant envelope while
  muted.
