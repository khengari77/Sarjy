# Session attempt

`voice/sessionAttempt.ts` is the body of one call start. It admits the server
session, plays the browser greeting while the microphone is held, connects the
LiveKit room, waits for the agent, opens the microphone and marks the intro
seen. It is also the only place that decides whether a clip counts as "heard in
full", and it must release its exact session on every exit path, including a
superseded attempt and a startup failure.

## voice/sessionAttempt.ts (HOT)

### Purpose

Run one startup attempt from the already-selected conversation to a live,
unmuted call. A `startVoiceSession` rejection rethrows after the hold is
cancelled (the outer `connect` catches it); every other exit path releases its
admitted session, and a failed release stays recorded in `state.pendingCleanup`.

### Where it sits

Called only by `connect` in `../../../../apps/web/src/lib/voice/connection.ts`.
It calls `startVoiceSession` and `markIntroComplete` in
`../../../../apps/web/src/lib/chat/session.ts`, `readLastIntro`/`rememberLastIntro`
in `greeting.ts`, `createGreetingHold` in `greetingStart.ts`,
`errorCode` in `errors.ts`, and the runtime through `deps.getRuntime()`. It is
on the critical path to the first audio of every call.

### Walkthrough

`startSessionAttempt(state, deps, context)` reads the display-only voice name
from `deps.getVoice()`, creates a one-shot greeting warner
(`greetingWarner`), and starts the hold with `startHold` when the call is a
microphone call. `stopMine` stops a clip only when it belongs to this attempt.
It marks `session_request_start`, then awaits `startVoiceSession(conversationId,
language, microphone)`; a rejection cancels the hold and rethrows.

On the response it marks `session_response`, remembers the intro with
`rememberLastIntro`, reports `saved_voice_unavailable` through
`deps.onVoiceFallback` and registers the session with
`context.onSessionCreated(config, context.attempt)` **before** the transport
await, so Cancel and End can release it even while `runtime.connect` is
pending. The local `release(path)` closure calls `context.releaseSession`; on
failure it logs the session id and the abandoning path, stores
`state.pendingCleanup ??= config`, and returns false.

It then calls `hold.responded(config.intro ?? null)` and checks `isCurrent()`.
A superseded attempt cancels the hold and releases with path
`'superseded-before-connect'`.

Inside the `try` it writes `transportStatus = 'connecting'` and
`agentState = null`, awaits `runtime.connect(config, context.timer)` and marks
`room_connected`. A superseded attempt cancels the hold, stops its own clip and
releases with `'superseded-during-connect'`.

On a successful connect it calls `hold.connected()`, sets `state.live = config`,
`state.activeVoiceName = voice.name` and
`state.muted = !context.microphone || hold?.greeting != null`: the microphone is
marked muted while a clip plays even though the call is live. If a clip exists,
`waitForGreetingOutcome` awaits it with `greetingMaxWaitMs ??
GREETING_MAX_WAIT_MS` and returns `'ended'` or `'failed'`.

After the clip it re-checks ownership (`'superseded-after-greeting'` clears the
owned live state first), computes
`callLive = isCurrent() && !connectionLost && live.id === config.id`, and only
then awaits `runtime.startMicrophone()` for a microphone call. A superseded
attempt releases with `'superseded-during-microphone'`.

Because a transport drop can land during the microphone await, it re-reads
liveness into `stillLive`. Only when `microphone && stillLive` does it set
`muted = false` and mark `mic_started`. The intro is marked seen only when
`stillLive`, the clip kind was `full`, and the outcome was `'ended'`;
`markIntroComplete(config.id)` is fire-and-forget with a warning on failure
("it will replay next call"). Finally it calls `deps.meters.setupMeters()`.

The `catch` computes
`greetingPlayed = state.live?.id !== config.id && greetingOutcome === 'ended'`,
cancels the hold and stops this attempt's clip. When the attempt is still
current it clears the owned live session, sets `muted = true`,
`activeVoiceName = ''`, `connectionLost = false`, `provisional = null`,
`transportStatus = 'disconnected'`, `agentState = null`, chooses
`GREETING_UNCONNECTED` when the clip was heard in full and `errorCode(error)`
otherwise, and awaits `runtime.disconnect()` with errors swallowed. It then
awaits `release('startup-failed')` outside the current-attempt check, so a
superseded attempt still releases.

Helper behaviour:

- `waitForGreeting(promise, maxWaitMs)` races the clip against a timer; a
  non-positive `maxWaitMs` disables the timer and awaits the clip.
- `greetingWarner()` returns a function that warns once.
- `greetingEnded(outcome)` is `outcome === 'ended'`; `'failed'` and `null` are
  not a heard intro.
- `stopOwnedGreeting(state, greeting, player)` compares
  `state.greeting?.attempt` and stops only its own clip.
- `waitForGreetingOutcome` runs `waitForGreeting`; on a timeout it stops the clip
  only when the attempt still owns `state.greeting`, otherwise returns
  `'failed'` without touching the newer attempt's shared player. On its own
  timeout it clears the caption, marks `greeting_ended` and `greeting_failed`,
  warns, and returns `'failed'`.
- `startHold` returns `null` for a text-only call: "Only a microphone call has
  the browser player standing by to mask the cold start; text-only keeps the
  worker greeting." It registers the hold's `cancel` through
  `context.registerHold`.

### State diagram

```mermaid
stateDiagram-v2
    [*] --> Requesting: hold armed from pressedAt
    Requesting --> Failed: startVoiceSession rejects, hold cancelled
    Requesting --> Admitted: SessionConfig received
    Admitted --> Released: superseded before connect
    Admitted --> Connecting: runtime.connect
    Connecting --> Released: superseded during connect
    Connecting --> Live: connect resolves, state.live set, muted
    Live --> Releasing: superseded after greeting
    Live --> WaitingClip: clip exists
    WaitingClip --> Live: ended or failed or 25 s watchdog
    Live --> Microphone: startMicrophone when live and microphone
    Microphone --> Releasing: superseded during microphone
    Microphone --> Unmuted: still live, muted false, mic_started
    Unmuted --> Complete: markIntroComplete when full clip ended, setupMeters
    Live --> Failed: throw, GREETING_UNCONNECTED only when clip ended
    Failed --> Released: runtime.disconnect and release startup-failed
    Released --> [*]
    Complete --> [*]
```

### Invariants and gotchas

- The server session is registered before the transport await: "Register the
  server session before awaiting the transport so cancel/end can release it
  even while runtime.connect() is still pending."
- `state.live` is set before the greeting wait, so the UI shows a live call
  while muted. Cancelling in that window must still release the session
  (`connection-greeting-lifecycle.test.ts`).
- "Keep the microphone marked muted while the greeting plays, even live."
- A transport drop during the clip leaves `state.live` set; `callLive` and
  `stillLive` prevent opening the microphone or marking the intro against a
  dead call.
- "A live room does not open the microphone while the greeting still plays. A
  stalled clip must not stall the call: cap the wait from this moment." The
  comment on `GREETING_MAX_WAIT_MS` says it is "Measured from the room becoming
  live, not from when the clip started."
- "Only a startup-boundary failure after the whole clip ended can be 'did not
  connect'; a live-call failure (such as the microphone) keeps its own code, and
  a clip cut off mid-way is an ordinary startup error."
- A failed release does not throw and does not remove `pendingCleanup`; the
  stage offers the retry.
- `saved_voice_unavailable` only triggers a settings resync; the call continues
  with the server-chosen fallback voice.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `GREETING_MAX_WAIT_MS` | Watchdog once the room is live. | — (`25_000`) | At most one clip wait per attempt; on timeout the clip stops and the call continues. |
| `SessionAttemptContext` | Everything one attempt needs from the connection. | — | `isCurrent()` is the ownership predicate; `registerHold` lets cancel/end clear the hold on every path. |
| `startSessionAttempt(state, deps, context)` | The whole attempt. | state, deps, context -> `Promise<void>` | Rethrows a `startVoiceSession` rejection after cancelling the hold; releases its admitted session on every other exit; writes state while `isCurrent()`, and `release()` may still write `state.pendingCleanup` on a superseded path. |
| `waitForGreeting` (internal) | Race the clip against a timeout. | promise, ms -> `Promise<'ended' \| 'failed' \| 'timeout'>` | `maxWaitMs <= 0` awaits the clip without a timer. |
| `greetingWarner` (internal) | One-shot warning. | — -> `() => void` | Warns at most once per attempt. |
| `greetingEnded` (internal) | Is the clip heard in full? | outcome -> `boolean` | Only `'ended'` counts. |
| `stopOwnedGreeting` (internal) | Stop a clip only when this attempt owns it. | state, greeting, player -> `void` | Compares `attempt`; clears `state.greeting` only when it stops. |
| `waitForGreetingOutcome` (internal) | Await the clip with the cap. | state, greeting, promise, player, timer, ms, warn -> `Promise<'ended' \| 'failed'>` | On timeout it never stops a newer attempt's shared player. |
| `startHold` (internal) | Create the greeting hold for a microphone call. | state, context, warn, onOutcome -> `GreetingHold \| null` | Returns null for a text-only call. |

### Adaptive greeting timing

With `context.greetingTiming` (from `greetingTiming()`; null while the switch
is off), the attempt does four things:
- It passes `delayFor` to the hold, and starts the hold's clock now rather
  than at the press.
- When Sarjy is ready, it records the start in the connect history and sends
  the browser timings to `POST …/start-timing`.
- If the clip ended while still connecting, it sets `waitingAfterGreeting`,
  then `slowConnect` after `SLOW_CONNECT_AFTER_MS`.
- It clears both flags on ready and on every other exit (failure, cancel,
  superseded), through a `finally` around `runSessionAttempt`.

See [greeting.md](greeting.md#adaptive-greeting-timing-adaptive_greeting_enabled).

## Tests

- `../../../../apps/web/src/lib/voice/connection-attempt-release.test.ts`
- `../../../../apps/web/src/lib/voice/connection-parallel.test.ts`
- `../../../../apps/web/src/lib/voice/connection-timing.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-failure.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-hold.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-lifecycle.test.ts`
- `../../../../apps/web/src/lib/voice/connection.test.ts` (terminal startup
  cleanup)
- `../../../../apps/web/test/call-greeting.spec.ts`
- `../../../../apps/web/test/voice-lifecycle.spec.ts`
