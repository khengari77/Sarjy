# Browser voice and chat

This area is the browser half of Sarjy's voice conversation: the SvelteKit page
`apps/web/src/routes/+page.svelte` boots one voice runtime, one call state
machine, one conversation store and one orb, and the modules under
`apps/web/src/lib/` supply the pieces. `apps/web/src/lib/voice/` owns call
setup and teardown, `apps/web/src/lib/audio/` adapts LiveKit, `apps/web/src/lib/orb/`
turns call state into the visual orb, `apps/web/src/lib/chat/` holds the stage
components and the REST client, and `apps/web/src/lib/proxyFetch.ts` plus
`apps/web/src/routes/api/[...path]/+server.ts` form the only HTTP door from the
browser to the Python API. Nothing here resolves voices, parses commands or
stores transcripts: those are server-owned, and the browser applies what the
server sends.

## How one call runs, in plain English

**1. Mount.** `+page.svelte` calls `bootStudio` from
`../../../../apps/web/src/lib/voice/studio.ts`. `bootStudio` creates the runtime
through `createVoiceRuntime`, the meters through `createMeterController`, the
voice catalog through `createCatalogStore`, the connection through
`createVoiceConnection`, the conversation store through
`createConversationStore`, and binds the runtime event stream with
`bindVoicePage`. Bootstrap then POSTs `demo-session`, loads server settings,
loads the conversation list for the sidebar and selects nothing: opening Sarjy
always starts a new conversation, created by the first call or message
(`ensureConversation`; owner, 2 Dec). The page keeps one
reactive `VoiceState` object and derives the whole stage from it with
`deriveStage`.

**2. Press.** The orb button calls `activateOrb` from
`../../../../apps/web/src/lib/orb/orbActions.ts`, which performs
`presentation.primaryAction`. In idle that action is `start`, so the page calls
`connection.connect(true)` for a microphone call. The composer's send path calls
`connect(false)` for a text-only call. `connect` refuses while a call is live or
while another attempt is already connecting.

**3. Prepare.** `connect` unlocks the browser audio element synchronously inside
the click (`greetingPlayer.prepare()`), bumps the ownership counter `generation`
and calls `prepareStartup`. That runs conversation creation (`ensureConversation`)
and a microphone permission probe (`ensureMicrophoneAccess`) in parallel. A
denied microphone becomes a `MICROPHONE_*` code and no server session is
admitted.

**4. Token mint through the proxy.** `startSessionAttempt` calls
`startVoiceSession` in `../../../../apps/web/src/lib/chat/session.ts`, which
POSTs `voice/sessions` with the conversation id, the language, the automatic
response preference and an `intro_delivery` of `browser` or `worker`. It never
sends a voice id. The request goes to `api.request`, then to the SvelteKit proxy
route `../../../../apps/web/src/routes/api/[...path]/+server.ts`, which checks
the origin, resolves the path with `resolveProxyTarget`, adds the web-service
secret, forwards only `content-type`, `cookie` and `idempotency-key`, and calls
`proxyFetch` with a 45-second deadline for `POST v1/voice/sessions` (15 seconds
otherwise). The API answers with a `SessionConfig` carrying the LiveKit `url`,
a short-lived `token`, `expires_at`, the resolved `voice` and, for a
browser-greeting call, an `intro` of kind `full` or `short`.

**5. Greeting hold.** For a microphone call, `createGreetingHold` starts a
1.5-second hold at the press. The greeting clip starts at the earlier of a
connected room and that deadline; before the server response, a deadline can
only replay the last intro remembered in `window.localStorage` under
`sarjy-last-intro`. The server response calls `hold.responded(intro)`, and the
connected room calls `hold.connected()`. A late intro of a different kind or a
different clip (another voice) replaces a clip that started from the remembered
one, so a changed voice never greets in the old voice. A remembered clip that
already finished is not replayed for a same-kind answer in another voice (no
double greeting).

**6. Room connect and agent startup.** `startSessionAttempt` registers the
session with the connection before it awaits `runtime.connect`, so Cancel and
End can release it even while the transport is still connecting. The runtime
disconnects any previous room, increments its own `sessionEpoch`, binds every
LiveKit callback behind an `active(room, epoch)` check, connects the room,
starts audio, and waits up to 45 seconds for the agent's `lk.agent.state` to
become `listening`, `thinking` or `speaking`. A room connect or agent-start
failure is a startup error.

**7. Live, muted only as needed.** Only after `runtime.connect` resolves does
the attempt set `state.live` and `activeVoiceName`. `state.muted` follows
`!microphone || greeting != null`: true for a text-only call or while a browser
clip plays, false for a microphone call with no clip. A clip that ends in full
marks the intro seen with `markIntroComplete`, so the next call gets the short
intro. A 25-second watchdog measured from the room becoming live stops a stalled
clip and treats it as failed; the call continues.

**8. Microphone on.** If the call is still live and the user did not lose the
transport during the clip, the attempt calls `runtime.startMicrophone`, sets
`muted = false`, marks `mic_started`, and starts the meters with
`setupMeters`. The meters feed `micLevel` and `outputLevel` into the orb.

**9. Data channel.** The agent publishes control messages that `controlEvent`
parses: `sarjy.command` becomes a `CommandResult`, a `resync`, or an `active-voice` event (the worker switched
the live voice, #112; stored as `VoiceState.activeVoiceId`), `sarjy.wordle`
becomes a board signal, and `sarjy.error` is accepted only for the two budget
codes. `handleEvent` sends commands to `createVoiceCommandEffects`. `MuteMicrophone`
mutes a live call immediately (and replies that there is no call when none is
live), and `NewConversation` without a live call creates the chat immediately;
`EndCall` and a live-call `NewConversation` wait for the spoken reply to leave
`speaking` (with a 6-second cap). Every other event goes to `handleVoiceEvent`,
which updates `VoiceState`.

**10. Captions and transcripts.** LiveKit transcription segments are preferred:
each `TranscriptionReceived` segment is attributed by the publishing
participant (`participant?.isAgent ? 'assistant' : 'user'`). The
`lk.transcription` text stream is a fallback only when no real segments were
seen; there the speaker comes from `transcriptMetadata`, which calls
`speakerForTranscribedTrack` and treats a segment as the user's only when its
`lk.transcribed_track_id` matches one of the local participant's published
tracks. A partial sets `state.provisional`, which the
`CaptionBubble` and the transcript panel show; a final clears it and refetches
history. The caption bubble shows the greeting text first, then the live
partial, then the last assistant turn; the status line under the orb shows the
phase label.

**11. Orb states.** `deriveStage` projects `VoiceState` into a `VoicePhase`, an
error text and an `OrbPresentation`. `deriveOrbPresentation` resolves the
effective phase, colour, motion, labels, enabled actions and accessible name.
The orb button performs the one action its accessible name advertises. The
offered set follows the phase: `start` in idle, `cancel` while connecting,
`mute`/`unmute` when listening or muted, `interrupt` when thinking or speaking,
`retry` on error, `reconnect` when the connection is lost, and `end` in
listening, thinking, speaking and the confirming overlay. The separate
`CallControls` carries End.

**12. Mute, interrupt, end.** Mute (`toggleVoiceMute`) stops or restarts the
LiveKit microphone track and the mic meter; captions and the orb's
speaking/thinking label keep working. Interrupt performs the `sarjy.interrupt`
RPC. End (`endCall`) deduplicates by session id, bumps the ownership counter,
stops the greeting, resets call state, disconnects the room locally and releases
the server session. A failed release leaves the session live with
`SESSION_RELEASE_FAILED` so End can retry instead of showing a clean idle.
Cancel while connecting bumps the counter, clears the hold and the timed
report, stops the clip and releases an already-admitted session even if the
transport is still pending.

**13. Failure and retry.** A startup error becomes a friendly code from
`errorCode`. A fatal code (`GREETING_UNCONNECTED`, `SESSION_RELEASE_FAILED`,
`CONNECTION_LOST`, `HTTP_401`, `HTTP_403`, `ACCOUNT_SESSION_REQUIRED`) takes the
error overlay and offers retry or reconnect; a recoverable error is a notice
over the live phase and a healthy agent status or a successful control clears
it. A transport drop sets `connectionLost`, tears down the meters and offers
Reconnect. Reconnect ends first; if a failed release left the old session live,
`reconnect` refuses to connect rather than unmute a dead call. A microphone
error on a live call is a notice over the live phase and does not paint the orb
red; a pre-admission microphone error leaves `state.live` null, so it takes the
error overlay together with the Retry microphone button.

**14. Unload.** The page binding returned by `bindVoicePage` stops the greeting,
removes listeners, disconnects the runtime and POSTs the end request. `pagehide`
sends the same end request with `keepalive` as a best-effort fallback.

## Call lifecycle sequence

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant Page as +page.svelte
    participant Conn as voice/connection.ts
    participant Attempt as voice/sessionAttempt.ts
    participant Greet as voice/greeting.ts
    participant Runtime as audio/voice-runtime.ts
    participant Proxy as SvelteKit proxy route
    participant API as Python API
    participant LK as LiveKit room
    participant Orb as orb/VoiceOrb.svelte

    User->>Page: press the orb
    Page->>Conn: connect(true)
    Conn->>Greet: prepare() inside the click
    Conn->>Conn: generation++ and prepareStartup
    Conn->>Conn: prepareStartup creates the chat and probes the microphone
    Conn->>Attempt: startSessionAttempt
    Attempt->>Greet: createGreetingHold, deadline 1.5 s from press
    Attempt->>Proxy: POST voice/sessions
    Proxy->>API: proxyFetch with 45 s deadline
    API-->>Attempt: SessionConfig with url, token, intro
    Attempt->>Greet: responded(intro)
    Attempt->>Runtime: connect(config)
    Runtime->>LK: room.connect and startAudio
    Runtime->>LK: poll lk.agent.state up to 45 s
    LK-->>Runtime: agent listening
    Runtime-->>Attempt: connect resolves
    Attempt->>Conn: state.live set, muted for text-only or while a clip plays
    Greet-->>Attempt: clip ended or failed
    Attempt->>Attempt: 25 s cap stops a stalled clip
    Attempt->>Runtime: startMicrophone when still live
    Attempt->>Conn: muted = false, setupMeters
    Attempt->>Proxy: markIntroComplete when full clip ended
    Runtime-->>Orb: events through connection and state
    User->>Page: mute or interrupt or end
    Page->>Conn: toggleMute, interrupt, end
    Conn->>Runtime: stopMicrophone, sarjy.interrupt, disconnect
    Conn->>Proxy: release through the proxy voice/sessions/id/end
```

## The docs in this directory

| doc | what it covers |
| --- | --- |
| [`call-connection.md`](call-connection.md) | `voice/connection.ts` (HOT), `connectionActions.ts`, `connectionEvents.ts`, `connectionState.ts`, `connectionTeardown.ts`, `cancelConnection.ts`, `sessionRelease.ts`, `releaseOutcome.ts`. |
| [`session-attempt.md`](session-attempt.md) | `voice/sessionAttempt.ts` (HOT): one startup attempt, the greeting wait, the microphone gate, release paths. |
| [`greeting.md`](greeting.md) | `voice/greeting.ts` (HOT), `voice/greetingStart.ts`, `voice/greetingHarness.ts`: browser clip player, last-intro memory, hold and swap logic, test fixtures. |
| [`voice-support.md`](voice-support.md) | `voice/callTiming.ts`, `startupSetup.ts`, `voiceControls.ts`, `errors.ts`, `meters.ts`, `pageLifecycle.ts`, `catalog.ts`, `conversations.ts`, `selection.ts`, `stageView.ts`, `studio.ts`, `commandEffects.ts`. |
| [`proxy-fetch.md`](proxy-fetch.md) | `apps/web/src/lib/proxyFetch.ts` (HOT), `proxy-path.ts`, `proxy-deadline.ts`, `api.ts`, `storage.ts`, and the route `apps/web/src/routes/api/[...path]/+server.ts`. |
| [`audio-runtime.md`](audio-runtime.md) | `audio/voice-runtime.ts`, `runtime-factory.ts`, `agentStartup.ts`, `agentRpc.ts`, `controlPayload.ts`, `transcriptSpeaker.ts`, `microphone.ts`, `outputAnalyser.ts`, `disposeAudio.ts`, `roomLifecycle.ts`, `livekitAdapter.ts`. |
| [`orb-state.md`](orb-state.md) | `orb/orbState.ts` (HOT), `labels.ts`, `orbActions.ts`, `palette.ts`, `rendererTier.ts`, `staticGlyph.ts`, `audioEnvelope.ts`. |
| [`orb-render.md`](orb-render.md) | `orb/VoiceOrb.svelte` and `orb/render/{types,colors,backingSize,renderer,canvasLoop,webgl,shaders}.ts`. |
| [`chat-components.md`](chat-components.md) | `chat/VoiceStage.svelte`, `CaptionBubble.svelte`, `CallControls.svelte`, `Composer.svelte`, `TranscriptPanel.svelte`, `ToolTraceChip.svelte`, `ConversationList.svelte`, `VoiceSettings.svelte`, `ChangeToast.svelte`, `chat.css`. |
| [`chat-stores.md`](chat-stores.md) | `chat/session.ts`, `voice-state.ts`, `words.ts`, `intent.ts`, `announcement.svelte.ts`, `changeToastTiming.ts`. |
| [`tests.md`](tests.md) | Every unit test and Playwright spec that pins this area, and the shared browser harnesses. |

## Which source file is documented where

| source file | doc |
| --- | --- |
| `apps/web/src/lib/voice/connection.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/connectionActions.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/connectionEvents.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/connectionState.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/connectionTeardown.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/cancelConnection.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/sessionRelease.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/releaseOutcome.ts` | [`call-connection.md`](call-connection.md) |
| `apps/web/src/lib/voice/sessionAttempt.ts` | [`session-attempt.md`](session-attempt.md) |
| `apps/web/src/lib/voice/greeting.ts` | [`greeting.md`](greeting.md) |
| `apps/web/src/lib/voice/greetingStart.ts` | [`greeting.md`](greeting.md) |
| `apps/web/src/lib/voice/greetingHarness.ts` | [`greeting.md`](greeting.md) |
| `apps/web/src/lib/voice/callTiming.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/startupSetup.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/voiceControls.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/errors.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/meters.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/pageLifecycle.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/catalog.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/conversations.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/selection.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/stageView.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/studio.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/voice/commandEffects.ts` | [`voice-support.md`](voice-support.md) |
| `apps/web/src/lib/proxyFetch.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/lib/proxy-path.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/lib/proxy-deadline.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/lib/api.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/lib/storage.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/routes/api/[...path]/+server.ts` | [`proxy-fetch.md`](proxy-fetch.md) |
| `apps/web/src/lib/audio/voice-runtime.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/runtime-factory.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/agentStartup.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/agentRpc.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/controlPayload.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/transcriptSpeaker.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/microphone.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/outputAnalyser.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/disposeAudio.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/roomLifecycle.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/audio/livekitAdapter.ts` | [`audio-runtime.md`](audio-runtime.md) |
| `apps/web/src/lib/orb/orbState.ts`, `labels.ts`, `orbActions.ts`, `palette.ts`, `rendererTier.ts`, `staticGlyph.ts`, `audioEnvelope.ts` | [`orb-state.md`](orb-state.md) |
| `apps/web/src/lib/orb/VoiceOrb.svelte` | [`orb-render.md`](orb-render.md) |
| `apps/web/src/lib/orb/render/types.ts`, `colors.ts`, `backingSize.ts`, `renderer.ts`, `canvasLoop.ts`, `webgl.ts`, `shaders.ts` | [`orb-render.md`](orb-render.md) |
| `apps/web/src/lib/chat/VoiceStage.svelte`, `CaptionBubble.svelte`, `CallControls.svelte`, `Composer.svelte`, `TranscriptPanel.svelte`, `ToolTraceChip.svelte`, `ConversationList.svelte`, `VoiceSettings.svelte`, `ChangeToast.svelte`, `chat.css` | [`chat-components.md`](chat-components.md) |
| `apps/web/src/lib/chat/session.ts`, `voice-state.ts`, `words.ts`, `intent.ts`, `announcement.svelte.ts`, `changeToastTiming.ts` | [`chat-stores.md`](chat-stores.md) |

## Terms

- **Call**: one admitted voice session, identified by `SessionConfig.id`.
- **Attempt**: one `connect()` invocation, identified by the connection's
  `generation` counter.
- **Epoch**: the runtime's own counter (`VoiceRuntime.epoch`), stamped on every
  event so listeners can drop stale ones.
- **Hold**: the 1.5-second window in which the browser greeting waits for the
  room to connect before playing the remembered clip anyway.
- **Pending cleanup**: an admission whose end request failed while a replacement
  call owns the UI; retryable from the stage.
