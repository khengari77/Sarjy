# Call connection and teardown

This group is the voice-call state machine and its teardown ledger. `connection.ts`
owns the admission transitions, the attempt counter, the pending server session,
the greeting hold handle and the timed call-start report, and it hands the page
one action object. The modules it drives write the state fields for their own
phases: `sessionAttempt.ts` sets the live session, mute and greeting fields,
`connectionEvents.ts` reduces runtime events, and `voiceControls.ts` sets mute
and agent fields. The smaller modules around `connection.ts` perform one decided
side effect each: fan out runtime events, reset state, cancel an attempt, end a
call, release a server session, or record a release that failed.

## voice/connection.ts (HOT)

### Purpose

Owns the whole call state machine: start, cancel, end, reconnect, the runtime
event fan-out and attempt ownership. It owns the admission and teardown
transitions and decides which attempt may act; the attempt, the event reducer
and the voice controls write the state for their own phases.

### Where it sits

Constructed once by `bootStudio` in `../../../../apps/web/src/lib/voice/studio.ts`;
the page calls the returned `VoiceConnection` for every call action. It calls
`prepareStartup`, `startSessionAttempt`, `createConnectionActions`,
`cancelAttempt`/`endCall`, `createSessionReleaser`, `clearOwnedLive`,
`toggleVoiceMute` and `clearGreeting`. It is on the critical path to first
audio: `connect()` runs on every start and the returned `handleEvent` runs on
every runtime event.

### Walkthrough

`createVoiceConnection(state, deps)` captures the reactive state object and the
app services in `ConnectionDeps`. It creates one session releaser
(`createSessionReleaser`) and one greeting player (`deps.greetingPlayer` or
`createBrowserGreetingPlayer`), so every attempt shares one audio element.
Closure variables hold the ownership counter `generation`, the
`endingSessions` set, `pendingSession`, the greeting-hold handle and the pending
timed report.

`connect(microphone)` is the only admission path:

1. If `state.live` is set, it stops a playing greeting and, for a microphone
   call while muted, calls `toggleVoiceMute`; then it returns. A second press
   never admits a second session.
2. If `state.connecting` is set it returns; only one attempt may run.
3. For a microphone call it calls `greetingPlayer.prepare()` synchronously,
   inside the click's call stack, so iOS/Safari permit later playback.
4. It bumps `generation`, records `pressedAt`, starts `startCallTimer`, clears
   any previous report, stores the new timer in `pendingReport`, resets
   `pendingSession`, sets `connecting`, and clears `voiceErrorCode` and
   `connectionLost`.
5. It awaits `prepareStartup(deps, microphone, timer)`; a superseded attempt
   returns without touching state, a null setup throws
   `CONVERSATION_UNAVAILABLE`, and a `micError` writes `errorCode(micError)` and
   returns without admitting a session.
6. It awaits `startSessionAttempt` with `isCurrent` defined as "this attempt
   still owns `generation` and the selected conversation has not changed".
7. When the attempt resolves with `state.live` set it clears `pendingSession`.
8. On a thrown error, when the attempt is still current, it writes
   `errorCode(error)` and `transportStatus = 'disconnected'`.
9. In `finally`, when the attempt is still current it clears `connecting` and,
   if the call never went live, calls `timer.report()` (a failed startup never
   reaches first agent audio) and clears `pendingReport`; a superseded attempt
   cancels its timer. Every path calls `releaseHold(attempt)`.

`cancelConnect()` and `end()` build a fresh `TeardownContext` with `teardown()`
and delegate to `cancelAttempt` or `endCall`. The context is rebuilt per call so
`isReplacing` reads the live `generation` and `pendingSession` rather than a
stale closure.

`createConnectionActions` turns the internal functions into the public action
surface: `connect`, `dispose`, `reconnect`, `cancelConnect`, `end`,
`retryCleanup`, `retryMicrophone`, `toggleMute`, `interrupt`, `sendText`,
`stopGreeting` and `handleEvent`.

### State diagram

```mermaid
stateDiagram-v2
    [*] --> Idle
    Idle --> Connecting: connect() sets connecting
    Connecting --> Idle: microphone denied, error code, no session
    Connecting --> Connecting: session admitted, pendingSession set
    Connecting --> Live: room connected, state.live set, muted unless microphone call without clip
    Connecting --> Idle: cancelConnect, attempt superseded
    Connecting --> Idle: startup error, transport disconnected
    Live --> Live: greeting ended, microphone opened
    Live --> Live: transport drop, connectionLost, muted
    Live --> Idle: end, release ok
    Live --> Live: end, release failed, SESSION_RELEASE_FAILED
    Live --> Connecting: reconnect after successful end
    Live --> Live: reconnect refused while live survived
    Idle --> Idle: retryCleanup release retry
    note right of Idle
        Idle means no live call; transportStatus may be
        disconnected after a startup error.
    end note
```

### Sequence

```mermaid
sequenceDiagram
    participant Page
    participant Conn as connection.ts
    participant Teardown as connectionTeardown.ts
    participant Cancel as cancelConnection.ts
    participant Release as sessionRelease.ts
    participant Runtime

    Page->>Conn: end()
    Conn->>Teardown: endCall(teardown())
    Teardown->>Teardown: dedupe by endingSessions, nextEpoch
    Teardown->>Runtime: disconnect()
    Teardown->>Release: releaseSession(session)
    Release-->>Teardown: true or false
    alt release succeeded
        Teardown-->>Conn: state reset and refreshed
    else release failed and no replacement
        Teardown->>Conn: applyFailedRelease restores live and SESSION_RELEASE_FAILED
    end
    Page->>Conn: cancelConnect()
    Conn->>Teardown: cancelAttempt(teardown())
    Teardown->>Cancel: cancelConnection(context)
    Cancel->>Runtime: cancelConnect(), not awaited before release
    Cancel->>Release: releaseSession(taken session)
    Release-->>Cancel: true or false
    Cancel->>Cancel: applyFailedRelease only when not replacing
```

### Invariants and gotchas

- **Ownership epoch.** The code comment on `generation` reads "Ownership epoch:
  bumped before admission so an attempt owns the connection state." Every
  asynchronous continuation re-checks `attempt === generation` or the
  `isCurrent` closure, including `finally`, `ownPendingSession` and
  `releaseHold`.
- **Greeting is unlocked inside the click.** The comment on
  `greetingPlayer.prepare()` reads "Called synchronously inside the click so
  iOS/Safari allow later playback."
- **A denied microphone consumes no session.** `connect` surfaces the
  microphone code before calling `startSessionAttempt`; the comment reads "A
  denied microphone consumes no session: surface the same code first."
- **One in-flight attempt.** `connect` returns early when `state.connecting` is
  set; tests in `connection-attempt-ownership.test.ts` and
  `connection-connecting-replacement.test.ts` pin the ownership rules.
- **A superseded attempt must not report.** `clearReport` and
  `releaseHold(attempt)` use the attempt number, so a stale attempt cannot clear
  a newer hold or emit a newer report.
- **The teardown context is rebuilt per call.** The comment reads "Built per
  call so the closures read the live epoch and pending session."
- **`liveSessionId` reads through.** The helper comment reads "Read through a
  call so a session set while a release was awaited is visible."
- **Replacement detection.** `replacingSession` returns true when the epoch
  moved, or when a live or pending session other than the one being torn down
  exists.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ProvisionalTranscript` | In-flight caption segment shape. | — | `id` is the runtime segment id; `speaker` is `'user'` or `'assistant'`. |
| `VoiceState` | All mutable call state the UI reads. | — | `muted` starts `true`, `transportStatus` starts `'idle'`, `pendingCleanup` holds an admission whose release failed. |
| `initialVoiceState()` | Builds a fresh state object. | — -> `VoiceState` | All ids null, levels 0, `audioBlocked` false. |
| `ConnectionDeps` | The app services the connection needs. | — | `greetingPlayer` and `greetingMaxWaitMs` are injectable test seams; `onVoiceFallback` fires only for `removed` or `transient`. |
| `createVoiceConnection(state, deps)` | Builds the connection closure and returns the action object. | `VoiceState`, `ConnectionDeps` -> `VoiceConnection` | Creates one releaser and one greeting player; mutates `state` during `connect` and teardown. |
| `VoiceConnection` | The action surface type. | — | `ReturnType<typeof createVoiceConnection>`. |
| `liveSessionId` (internal) | Reads `state.live?.id`. | `VoiceState` -> `string \| null` | Read through so a concurrent set is visible. |
| `replacingSession` (internal) | Is a teardown obsolete? | generation, pending, state, epoch, session id -> `boolean` | True when the epoch moved or another session owns the state. |
| `startCallTimer` (internal) | Starts the dev/opt-in stopwatch. | — -> `CallTimer` | Marks `press`, arms `reportOn('first_agent_audio', CALL_REPORT_MAX_MS)`. |
| `connect` (internal) | One admission. | `boolean` (microphone) -> `Promise<void>` | Never throws; errors become a code; single in-flight attempt. |
| `cancelConnect` (internal) | Supersede and cancel the current attempt. | — -> `Promise<void>` | Delegates to `cancelAttempt`. |
| `end` (internal) | End the live or admitted call. | — -> `Promise<void>` | Delegates to `endCall`. |
| `teardown` (internal) | Builds a `TeardownContext`. | — -> `TeardownContext` | Fresh per call; shares `releaseSession`, `endingSessions`, `stopGreeting`. |
| `ownPendingSession` (internal) | Registers the server session for cancel/end. | session, attempt -> `void` | Only when `attempt === generation`. |
| `releaseHold` (internal) | Clears the greeting hold timer. | `attempt?` -> `void` | Ignores a mismatched attempt. |
| `clearReport` (internal) | Drops a pending timed report. | — -> `void` | Prevents a superseded attempt from emitting. |
| `stopGreeting` (internal) | Stops the clip and drops its caption. | — -> `void` | Calls `clearGreeting`. |

## voice/connectionActions.ts

### Purpose

The public action surface and the event fan-out. It adapts the connection's
operations, adds the whole-utterance command effects, and makes any user action
during the greeting stop the clip first.

### Where it sits

Called by `createVoiceConnection`; the page reaches it through
`VoiceConnection`. It calls `createVoiceCommandEffects`, `handleVoiceEvent`,
`retryFailedCleanup`, `toggleVoiceMute`, `interruptVoice`, `retryVoiceMicrophone`
and `sendVoiceText`.

### Walkthrough

`createConnectionActions` builds one `createVoiceCommandEffects` with
`deps.applyCommand`, the connection's `end` and `connect`, a mute call and
`deps.newConversation`. It returns:

- `connect`: the internal connect unchanged.
- `dispose`: invalidates pending and running command effects; the page teardown
  belongs to `bindVoicePage`.
- `reconnect`: cancels a pending command, calls `end`, and returns without
  connecting if `state.live` survived a failed release, because "connect() would
  only unmute that dead session, so refuse instead." Otherwise it calls
  `connect(true)`.
- `cancelConnect` and `end`: cancel a pending command first, because "The user
  ended or cancelled first: a pending command end is obsolete."
- `retryCleanup`: delegates to `retryFailedCleanup`.
- `retryMicrophone`: stops a playing greeting, then uses
  `retryVoiceMicrophone` when live or `connect(true)` otherwise.
- `toggleMute`, `interrupt`, `sendText`: each stops a playing greeting first and
  then calls the matching control.
- `stopGreeting`: the connection's stop function.
- `handleEvent`: a `command` event goes to `commandEffects.apply`; everything
  else goes to `handleVoiceEvent`, and `commandEffects.onAgentState()` runs only
  for an agent status or a transport `disconnected` status.

### Invariants and gotchas

- A transport `reconnecting` or `connected` status clears `agentState` through
  `handleVoiceEvent`, but it must not release a pending command whose spoken
  reply is still running; hence the guarded `onAgentState` call.
- `retryCleanup` is the only action that can clear `SESSION_RELEASE_FAILED`
  while a cleanup is pending.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `createConnectionActions(context)` | Builds the action object and the command-effect controller. | state, deps, connect, cancelConnect, end, releaseSession, stopGreeting, isEnding -> action object | Greeting is stopped before mute, interrupt, sendText and retryMicrophone; reconnect refuses while live. |

## voice/connectionEvents.ts

### Purpose

A small reducer from one `VoiceEvent` to `VoiceState` writes. It performs no
I/O except `deps.refresh()` after a final transcript and
`deps.resyncSettings()` on a resync event.

### Where it sits

Called only by `connectionActions.handleEvent`. It calls `setVoiceError` and
`isAgentClearableError` from `errors.ts`.

### Walkthrough

`handleVoiceEvent(state, deps, event, isEnding, stopGreeting)`:

- `status` with `source: 'agent'`: writes `agentState`. A healthy text
  (`idle`, `listening`, `thinking`, `speaking`) clears an agent-clearable error.
- `status` from any other source: clears `agentState` and writes
  `transportStatus`. On `disconnected` with a live session that the user has not
  already ended (`isEnding` false), it stops the greeting, tears down the
  meters, sets `muted`, sets `connectionLost` and clears `provisional`.
- `error`: `setVoiceError`, which lets a fatal code be replaced only by a fatal
  code.
- `audio-blocked`: sets `audioBlocked`; the page's Enable audio handler clears
  it.
- `resync`: calls `deps.resyncSettings`.
- `transcript` final: clears `provisional` and fires `deps.refresh()`.
- `transcript` partial: stores `{id: segmentId, text, speaker}` as
  `provisional`.

### Invariants and gotchas

- A deliberate end or cancel must not be reported as a lost connection, which
  is why `isEnding(sessionId)` is checked; `endCall` keeps the id in
  `endingSessions` until the backend release finishes.
- "A healthy agent event only clears errors caused by the agent/transport.
  Microphone errors clear on a successful unmute/retry, not a turn boundary:
  the microphone is still off." (code comment).
- A final transcript clears `provisional` before refreshing, so a late refresh
  cannot resurrect a caption.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `handleVoiceEvent(state, deps, event, isEnding, stopGreeting)` | Reduces one runtime event into state writes. | state, deps, event, predicate, stop function -> `void` | Calls `refresh` for finals and `resyncSettings` for resync; never throws. |

## voice/connectionState.ts

### Purpose

Two state resets: one that clears only a session the caller still owns, and one
full idle reset.

### Where it sits

`clearOwnedLive` is used by `connection.ts`, `sessionAttempt.ts`,
`connectionTeardown.ts` and `cancelConnection.ts`; `resetCallState` is used by
`endCall`.

### Walkthrough

`clearOwnedLive(state, deps, sessionId)` returns immediately unless
`state.live?.id === sessionId`; otherwise it tears down the meters and clears
`live`, `muted`, `activeVoiceName`, `connectionLost`, `provisional` and
`greeting`. `resetCallState(state)` sets `connecting` false, `live` null,
`muted` true, `connectionLost` false, clears `provisional` and `greeting`, and
resets `transportStatus` to `'idle'`, `agentState` to null, `activeVoiceName`
to `''` and `voiceErrorCode` to `''`.

### Invariants and gotchas

- `resetCallState` deliberately does not touch `pendingCleanup`, `micLevel`,
  `outputLevel` or `audioBlocked`: a pending cleanup must survive an end, and
  the page owns the audio-blocked notice.
- `clearOwnedLive` is ownership-checked so a late teardown cannot clear a
  replacement call.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `clearOwnedLive(state, deps, sessionId)` | Clears the live session only when it still has that id. | state, deps, id -> `void` | Tears down meters; leaves `pendingCleanup` alone. |
| `resetCallState(state)` | Full idle reset. | state -> `void` | Does not touch cleanup, levels or `audioBlocked`. |

## voice/connectionTeardown.ts

### Purpose

The two teardown entry points, each bumping the ownership epoch before doing
anything else.

### Where it sits

Called by `connection.ts` (`cancelConnect` and `end`). `cancelAttempt` calls
`cancelConnection`; `endCall` calls `resetCallState`, `applyFailedRelease` and
the runtime disconnect.

### Walkthrough

`cancelAttempt(ctx)` takes a new epoch, releases the hold, clears the report,
stops the greeting, builds a `CancelContext` from the connection closures and
awaits `cancelConnection`.

`endCall(ctx)` takes `state.live ?? ctx.takePending()`, returns early when that
session id is already in `endingSessions`, otherwise adds it, takes a new epoch,
clears the pending session, the hold, the report and the greeting, tears down
the meters, resets call state, awaits `runtime.disconnect()` (errors swallowed),
awaits the release, applies `applyFailedRelease` when the release failed, and
awaits `deps.refresh()` (errors swallowed). The `finally` always deletes the id
from `endingSessions`.

### Invariants and gotchas

- "Teardown ownership follows the session, not the module: ending call A must
  never make End a no-op for a replacement call B." (code comment on the
  dedupe).
- The epoch is taken after the session is claimed, so `isReplacing` compares
  against the state as it was when this teardown began.
- A failed release does not throw: it restores the session so End can retry.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `TeardownContext` | Everything teardown needs from the connection closure. | — | `nextEpoch`, `takePending`, `setPending`, `releaseHold`, `clearReport`, `stopGreeting`, `releaseSession`, `clearOwnedLive`, `isReplacing`. |
| `cancelAttempt(ctx)` | Cancel the current attempt. | context -> `Promise<void>` | Bumps epoch first; releases a live or pending session. |
| `endCall(ctx)` | End and release the live or pending session. | context -> `Promise<void>` | Dedupe by `endingSessions`; always deletes the id in `finally`. |

## voice/cancelConnection.ts

### Purpose

Cancel an attempt, including one that already became live.

### Where it sits

Called only by `cancelAttempt`. It calls `clearOwnedLive`, `runtime.cancelConnect`
and the shared `releaseSession`, and applies `applyFailedRelease` on failure.

### Walkthrough

`cancelConnection(ctx)` clears `connecting`, `voiceErrorCode`,
`transportStatus` (to `'idle'`) and `agentState`; takes the live or pending
session and clears it when owned; starts the local `runtime.cancelConnect()`
without awaiting it; releases the backend session; applies
`applyFailedRelease` when the release failed and no replacement owns the state;
then awaits the local cancel.

### Invariants and gotchas

- "Start the local teardown without awaiting it: media detach happens
  synchronously inside cancelConnect(), while a stalled transport must not gate
  the backend release (that would leak the admitted session)." (code comment).
- "A cancel can land after connect() resolved, so a live session is taken and
  released too." (code comment).
- A replacement can be live or still connecting while the release is in
  flight; `isReplacing` keeps it from being overwritten.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CancelContext` | Inputs for a cancel. | — | `takeSession`, `releaseSession`, `clearOwnedLive`, `isReplacing`. |
| `cancelConnection(ctx)` | Cancels state, transport and session. | context -> `Promise<void>` | Local cancel is fire-and-forget until after the release. |

## voice/sessionRelease.ts

### Purpose

Idempotent, bounded, in-flight-sharing release of server sessions.

### Where it sits

`connection.ts` creates one releaser and passes it to attempts and teardown;
`connectionActions.retryCleanup` reaches the same function through
`retryFailedCleanup`. It calls `endVoiceSession` in
`../../../../apps/web/src/lib/chat/session.ts`.

### Walkthrough

`createSessionReleaser()` keeps a `Set` of acknowledged ids (bounded to 32,
oldest evicted) and a `Map` of in-flight promises. The returned
`releaseSession(session)` resolves `true` for a null or already-released
session, joins an existing in-flight attempt, otherwise POSTs the end request,
remembers the id on success, logs a warning with the session id and error name
on failure, and always removes the in-flight entry.

### Invariants and gotchas

- "an evicted id can be released again, and the server release is expected to
  be idempotent" (code comment).
- A failed release is never remembered, so it stays retryable.
- The POST to `voice/sessions/<id>/end` is on the proxy's exact repeatable
  allow-list (`proxyFetch.ts`).

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `createSessionReleaser()` | Builds the release function. | — -> `(SessionConfig \| null) => Promise<boolean>` | Bounded memory 32; shares in-flight work; warns once per failed attempt. |

## voice/releaseOutcome.ts

### Purpose

Decide what the UI shows after a failed release, and retry a leftover
admission.

### Where it sits

Called by `endCall`, `cancelConnection` and `connectionActions.retryCleanup`,
which passes the shared releaser.

### Walkthrough

`applyFailedRelease(state, session, replacing)` warns and stores
`state.pendingCleanup ??= session` when a replacement owns the UI; otherwise it
restores `state.live = session` with `muted = true`,
`voiceErrorCode = 'SESSION_RELEASE_FAILED'` and `transportStatus =
'disconnected'`, so End can retry instead of pretending the call is idle.
`retryFailedCleanup(state, release)` reads `pendingCleanup`, clears the error,
awaits the release and clears `pendingCleanup` only when it still holds the same
id; on failure it sets `SESSION_RELEASE_FAILED`.

### Invariants and gotchas

- `pendingCleanup` is written with `??=`, so an earlier admission that is still
  pending is never replaced by a later failure.
- The retry checks the id before clearing, so a concurrent replacement is not
  silently dropped.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `applyFailedRelease(state, session, replacing)` | Records a failed release. | state, session, boolean -> `void` | Replacement keeps the live call and stores `pendingCleanup`. |
| `retryFailedCleanup(state, release)` | Retries the pending admission. | state, release fn -> `Promise<void>` | Clears the code on success; sets `SESSION_RELEASE_FAILED` on failure. |

## Tests

Unit tests next to the source:

- `../../../../apps/web/src/lib/voice/connection.test.ts` — server-owned voice
  resolution and terminal startup cleanup.
- `../../../../apps/web/src/lib/voice/connection-attempt-ownership.test.ts` —
  which attempt owns the state.
- `../../../../apps/web/src/lib/voice/connection-attempt-release.test.ts` —
  release on superseded attempts.
- `../../../../apps/web/src/lib/voice/connection-cancel.test.ts` and
  `connection-cancel-release.test.ts` — cancel with and without a session.
- `../../../../apps/web/src/lib/voice/connection-cleanup-retry.test.ts` —
  `retryFailedCleanup`.
- `../../../../apps/web/src/lib/voice/connection-connecting-replacement.test.ts`
  — a replacement while connecting.
- `../../../../apps/web/src/lib/voice/connection-greeting.test.ts`,
  `connection-greeting-failure.test.ts`, `connection-greeting-hold.test.ts`,
  `connection-greeting-lifecycle.test.ts` — greeting interaction with the
  connection.
- `../../../../apps/web/src/lib/voice/connection-ledger-review.test.ts` —
  teardown ledger ordering.
- `../../../../apps/web/src/lib/voice/connection-parallel.test.ts` — parallel
  startup steps.
- `../../../../apps/web/src/lib/voice/connection-session-release.test.ts` —
  release outcomes.
- `../../../../apps/web/src/lib/voice/connection-timing.test.ts` — timing marks.
- `../../../../apps/web/src/lib/voice/sessionRelease.test.ts` — idempotency,
  in-flight sharing, bounded memory, retry after failure.
- `../../../../apps/web/src/lib/voice/commandEffects.wiring.test.ts` — action
  surface wiring.

Browser specs:

- `../../../../apps/web/test/voice-lifecycle.spec.ts`
- `../../../../apps/web/test/voice-races.spec.ts`
- `../../../../apps/web/test/voice-races-cleanup.spec.ts`
- `../../../../apps/web/test/voice-cleanup-retry.spec.ts`
- `../../../../apps/web/test/call-state.spec.ts`
- `../../../../apps/web/test/calm-centre.spec.ts`
