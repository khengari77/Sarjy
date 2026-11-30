# Turn lifecycle

This page follows the two paths a reader usually asks about: how a call starts,
and how one spoken turn becomes an answer. It names the functions in the order
they run and points at the area page that explains each one. The worker-only
detail is in [voice-worker/main/call-lifecycle.md](voice-worker/main/call-lifecycle.md)
and [voice-worker/main/turn-lifecycle.md](voice-worker/main/turn-lifecycle.md);
the browser-only detail is in [web/voice-and-chat/call-connection.md](web/voice-and-chat/call-connection.md)
and [web/voice-and-chat/session-attempt.md](web/voice-and-chat/session-attempt.md).

## Call start

### 1. The browser presses the orb

The press reaches `activateOrb` in `apps/web/src/lib/orb/orbActions.ts`, which
runs the presentation's primary action. In the idle phase that action is a
microphone start, so the page calls `connect(true)` on the action object built
by `createVoiceConnection`. A text-only call uses `connect(false)`.

`connect` is the only admission path. It refuses when `state.live` is set and
when `state.connecting` is already true. For a microphone call it calls
`greetingPlayer.prepare()` synchronously inside the click so the browser permits
later audio playback. It then bumps the ownership counter `generation`, starts
the call timer with `startCallTimer`, clears the previous report and calls
`prepareStartup`. That setup creates or selects the conversation and probes the
microphone. A denied microphone becomes a `MICROPHONE_*` code and no server
session is admitted. See [web/voice-and-chat/call-connection.md](web/voice-and-chat/call-connection.md)
and [web/voice-and-chat/voice-support.md](web/voice-and-chat/voice-support.md).

### 2. The browser asks for a session through the proxy

`connect` awaits `startSessionAttempt` in `apps/web/src/lib/voice/sessionAttempt.ts`.
For a microphone call it starts the greeting hold with `createGreetingHold`
before the request, so a slow response cannot delay the clip past its deadline.
The attempt calls `startVoiceSession` in `apps/web/src/lib/chat/session.ts`,
which posts `voice/sessions` through `api.request`.

The request goes to the SvelteKit route `apps/web/src/routes/api/[...path]/+server.ts`.
That route checks the origin, resolves the target with `resolveProxyTarget` and
calls `proxyFetch` with the session-creation deadline. The proxy forwards only
`content-type`, `cookie` and `idempotency-key` and adds the web-service secret.
See [web/voice-and-chat/proxy-fetch.md](web/voice-and-chat/proxy-fetch.md).

### 3. The API admits the call

The API handler is `start_voice` in `apps/api/app/routes/voice.py`. In order it:

1. checks conversation ownership through the `owned` dependency;
2. refuses a non-English language with `TTS_LANGUAGE_UNSUPPORTED`;
3. validates the pipeline and resolves the call voice with
   `_resolve_call_voice`, falling back to the default voice when a saved voice
   is no longer usable;
4. takes the `session_gate` row and runs `_admission_rejection`, which reaps
   expired sessions and enforces the one-live-call-per-owner and system-wide
   caps;
5. decides only a browser-delivered greeting with `_plan_intro`, which returns
   nothing unless `body.intro_delivery == "browser"`; worker delivery is decided
   later when `bootstrap` calls `intro_for`;
6. inserts a `VoiceSession` with status `starting`, dispatches the agent through
   `lk.agent_dispatch.create_dispatch` using the session id as metadata, and
   mints a room-scoped LiveKit JWT;
7. returns the room URL, token, expiry, resolved voice and, for browser
   delivery, the intro.

Dispatch or token failure marks the session `failed` and returns
`VOICE_DISPATCH_FAILED`. See
[api/routes/voice-sessions.md](api/routes/voice-sessions.md) and
[api/platform/README.md](api/platform/README.md).

### 4. LiveKit starts the worker

LiveKit accepts the dispatch and starts the worker's `entrypoint` in
`services/voice-agent/main.py` with a job whose metadata contains the session
id. `entrypoint` reads the worker environment, requires `API_INTERNAL_URL` and
`AGENT_SERVICE_SECRET`, builds the `x-agent-secret`, `x-session-id` and
`x-room-name` headers and opens `backend_client`.

`bootstrap_with_connection` runs `POST /internal/agent/bootstrap` and
`ctx.connect()` concurrently; whichever finishes first does not wait for the
other. The API handler `bootstrap` flips the session to `active`, copies the
stored pipeline and returns the pipeline, instructions, expiry and, for worker
delivery, the intro. Once both are done, `build_providers` constructs the STT,
LLM, TTS and optional fallback plugins, `SarjyAgent` is created, and
`AgentSession.start` begins the call. See
[voice-worker/main/call-lifecycle.md](voice-worker/main/call-lifecycle.md) and
[api/routes/worker-routes.md](api/routes/worker-routes.md).

### 5. The greeting and the microphone

There are two greeting paths. With worker delivery, `play_greeting` waits for a
participant, speaks the intro with `session.say` and marks a full intro through
`POST /internal/agent/intro-played` only when it played out completely. With
browser delivery, the API returns the intro to the browser, `hold.responded`
gives it to the hold, and the browser plays the clip. The worker's `bootstrap`
returns no intro in that case, so `play_greeting` returns `skipped`.

On the browser side, `LiveKitVoiceRuntime.connect` connects the room, starts
audio and waits for the agent's `lk.agent.state` to become `listening`,
`thinking` or `speaking`. When it resolves, `startSessionAttempt` sets
`state.live`, marks the call muted while a browser clip plays, waits for the
clip with `GREETING_MAX_WAIT_MS`, and then calls `runtime.startMicrophone` when
the call is still live and the call is a microphone call. A full browser intro
that ended is reported with `markIntroComplete`. See
[web/voice-and-chat/session-attempt.md](web/voice-and-chat/session-attempt.md)
and [web/voice-and-chat/greeting.md](web/voice-and-chat/greeting.md).

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant B as Browser
    participant P as SvelteKit proxy
    participant API as Python API
    participant LK as LiveKit
    participant W as Voice worker

    User->>B: press the orb
    B->>B: activateOrb -> connect(true)
    B->>B: greetingPlayer.prepare, prepareStartup
    B->>P: POST /api/v1/voice/sessions
    P->>API: proxyFetch with the web-service secret
    API->>API: start_voice: ownership, voice, admission, intro
    API->>LK: lk.agent_dispatch.create_dispatch
    API-->>B: SessionConfig with url, token, voice, intro
    LK->>W: entrypoint with session id metadata
    W->>API: POST /internal/agent/bootstrap
    W->>LK: ctx.connect
    API-->>W: pipeline, instructions, expiry, intro
    W->>W: build_providers, AgentSession.start
    alt worker greeting
        W->>LK: play_greeting -> session.say
    else browser greeting
        B->>B: hold.responded(intro), play the clip
    end
    B->>LK: LiveKitVoiceRuntime.connect, room and audio
    LK-->>B: agent state listening
    B->>B: state.live, wait for the clip
    B->>LK: startMicrophone when still live
    B->>P: markIntroComplete after a full clip
```

### 6. Ending the call

`end()` on the browser calls `endCall` in
`apps/web/src/lib/voice/connectionTeardown.ts`, which deduplicates by session
id, disconnects the room and calls `releaseSession` from
`apps/web/src/lib/voice/sessionRelease.ts`. That posts
`POST /api/v1/voice/sessions/{id}/end`. The API handler `end_voice` marks the
session `ended` and calls `cleanup_room`, which commits before the network call
and deletes the LiveKit room under a timeout. A failed release never reports a clean idle:
a normal end-call failure restores the session as `state.live`, muted, with
`voiceErrorCode` `SESSION_RELEASE_FAILED` and `transportStatus` `disconnected`
so End retries; `state.pendingCleanup` holds the old admission only when a
replacement call owns the UI or a startup cleanup failed.
See [web/voice-and-chat/call-connection.md](web/voice-and-chat/call-connection.md)
and [api/routes/voice-sessions.md](api/routes/voice-sessions.md).

## One voice turn

### 1. The final transcript arrives

LiveKit emits `user_input_transcribed` with `is_final` set. The worker's
`note_transcript` stores the normalized segment in `recent_finals` when
preemptive generation is enabled. For typed input there is no transcript event;
the SDK still calls the turn hook with the user message.

### 2. The turn hook freezes the context

`SarjyAgent.on_user_turn_completed` is the SDK turn hook. It clears the old
final segments, adopts an early turn if one matches or retires it, and checks
`is_command`. An exact client command is added to `suppressed` and returns
without an API call or a model call. Otherwise it starts the model reservation
with `_prepay_generation`, then awaits `compile`.

`compile` posts `/internal/agent/turn/start` once per message id through
`_post_turn_start`. The API handler `turn_start`:

1. resolves the live session and locks the conversation;
2. replays the stored turn if the same request id already exists;
3. starts the early UI classification;
4. reads the permitted history, memories and tool results with
   `read_context_inputs(..., combined_read=True)`;
5. compiles the context with `compile_turn_context`;
6. stores the user `Turn` with its snapshot, including the weather policy and
   the memory-proposal lookup key;
7. returns the turn id, frozen context and proposal metadata.

`compile` then binds the turn id, applies the speaking speed and resolves the
memory-consent state. See
[voice-worker/main/turn-lifecycle.md](voice-worker/main/turn-lifecycle.md),
[api/context/context-assembly.md](api/context/context-assembly.md) and
[api/routes/worker-routes.md](api/routes/worker-routes.md).

### 3. The command is looked up

`llm_node` enters `_serve`. `_start_reply_early` may already start a held model
reply before the command answer is known; that held stream is discarded if the
turn turns out to be a command. `command_for` then posts
`/internal/agent/command` once per message id. The API handler
`finalized_command` calls `handle_finalized_utterance`, which resolves in this
order: a pending memory-consent decision (`_handle_memory_confirmation`), a
memory mutation, the discard of a stale pending proposal, the exact command
grammar (`parse_exact_command`), voice names (`_voice_selection`), and only on a
full miss the UI classifier (`_jev_ui_action`). A command result replaces the
model answer; a null result means the turn stays conversational. A consent
decision blocks the command lookup for its own turn. See
[api/commands-and-budget/README.md](api/commands-and-budget/README.md)
and [voice-worker/main/tools-memory-and-commands.md](voice-worker/main/tools-memory-and-commands.md).

### 4. The reply streams and is spoken

`_reply` chooses the answer in this order: a command line through
`_command_speech`, a fixed deterministic line through `_fixed_reply`, a due
memory question, or the model request. The model path builds the request from
the frozen snapshot, streams the primary provider through `_stream_attempt`,
and may use one fallback before any output. `tts_node` charges every forwarded
character to `SpeechBudget.take` before the TTS provider sees it. Audio frames
and the assistant transcript travel back through LiveKit to the browser. See
[voice-worker/main/reply-pipeline.md](voice-worker/main/reply-pipeline.md) and
[voice-worker/modules/generation-and-streaming.md](voice-worker/modules/generation-and-streaming.md).

### 5. The browser applies what the worker sent

The browser's LiveKit runtime raises events, `controlEvent` parses a data
payload and `createConnectionActions.handleEvent` applies it. A
`sarjy.command` event is validated by `normalizeCommandResult` and applied by
`createVoiceCommandEffects`; `sarjy.wordle` updates the Wordle bridge;
`sarjy.error` is accepted only for the two budget codes. Transcription segments
set the provisional caption and are cleared by the final segment. See
[web/voice-and-chat/audio-runtime.md](web/voice-and-chat/audio-runtime.md),
[web/voice-and-chat/chat-stores.md](web/voice-and-chat/chat-stores.md) and
[web/memory-and-context/commands-and-undo.md](web/memory-and-context/commands-and-undo.md).

### 6. The turn is persisted and measured

`_schedule_persistence` starts one background task per speech handle. The task
calls `_playout_result` to wait for playout and classify the result, strips a
reassurance filler, posts `/internal/agent/turn/finalize` through
`_finalize_turn`, and posts `/internal/agent/turn/metrics` through
`_send_turn_metrics`. The API handler `finalize` stores the assistant turn;
`turn_metrics` stores the stage map. Metrics have a short timeout and never
gate the finalize. See
[voice-worker/main/turn-lifecycle.md](voice-worker/main/turn-lifecycle.md) and
[api/routes/worker-routes.md](api/routes/worker-routes.md).

```mermaid
sequenceDiagram
    autonumber
    participant U as User
    participant LK as LiveKit
    participant W as Voice worker
    participant API as Python API
    participant P as Provider
    participant B as Browser

    U->>LK: speech
    LK->>W: user_input_transcribed (final)
    W->>W: note_transcript
    LK->>W: on_user_turn_completed
    W->>W: compile -> _post_turn_start
    W->>API: POST /internal/agent/turn/start
    API->>API: read_context_inputs, compile_turn_context
    API-->>W: turn id, frozen snapshot, proposal
    W->>W: llm_node -> _serve
    W->>API: POST /internal/agent/command
    API->>API: handle_finalized_utterance
    API-->>W: command or null
    alt command turn
        W->>W: _command_speech
        W->>LK: assistant audio and transcript
    else conversational turn
        W->>P: _stream_attempt (reservation, fallback)
        P-->>W: text, tool and usage events
        W->>W: tts_node -> SpeechBudget.take
        W->>LK: assistant audio and transcript
    end
    LK-->>B: audio, captions and data events
    B->>B: controlEvent, handleEvent
    W->>API: _finalize_turn -> POST /internal/agent/turn/finalize
    W->>API: _send_turn_metrics -> POST /internal/agent/turn/metrics
```

## Related pages

- [architecture.md](architecture.md) for components and trust boundaries.
- [api/routes/README.md](api/routes/README.md) for every endpoint named here.
- [voice-worker/main/README.md](voice-worker/main/README.md) for the worker's
  symbol map.
- [web/voice-and-chat/README.md](web/voice-and-chat/README.md) for the browser
  modules that drive the call.
