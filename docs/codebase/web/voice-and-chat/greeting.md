# Browser greeting

The browser can play the greeting clip itself while the LiveKit room is still
connecting. `greeting.ts` is the audio seam: a `GreetingPlayer` interface, one
`HTMLAudioElement`-backed implementation, the last-intro memory and the
prefetch. `greetingStart.ts` decides when the clip may start (a connected room
or a 1.5-second hold deadline) and reconciles a late server intro with a clip
that already started.

The greeting exists because the worker is silent for these sessions, so the clip
is the only thing masking its cold start. It is not a transcript and it is not
spoken by the agent.

## voice/greeting.ts (HOT)

### Purpose

Provide the greeting player, its play cap, the remember/read pair for the last
server intro, and the prefetch of the two clip files. It never decides when to
play; that is `greetingStart.ts`.

### Where it sits

`connection.ts` creates the player once per connection and calls
`clearGreeting`; `sessionAttempt.ts` calls `readLastIntro` and
`rememberLastIntro`; `greetingStart.ts` calls `player.play`; `studio.ts` calls
`prefetchGreetings`; `VoiceStage.svelte` and `CaptionBubble.svelte` import the
types only. It is on the critical path to first audio because the microphone is
held while a clip plays.

### Walkthrough

`createBrowserGreetingPlayer(options)` keeps one lazily created
`HTMLAudioElement`, one active playback record and a `playToken`. The audio
element is created on first use with `preload = 'auto'`; if the `Audio`
constructor is missing or throws, `play` resolves `'failed'` and `prepare` does
nothing.

`prepare()` is called synchronously inside the click. When no playback is
active it sets the element muted, points it at the one-frame silent WAV
(`SILENT_AUDIO`), loads it and plays it; the promise is ignored. This unlocks
the element for later playback on iOS/Safari.

`play(url, onPlaying)` calls `finish('failed')` for any previous playback,
bumps `playToken`, pauses the element, and returns a new promise. It installs
`ended`, `error` and `playing` listeners that are valid only for the current
token, arms the `maxPlayMs` timeout, stores the playback record, un-mutes the
element, sets `src`, and calls `audio.play()`. A synchronous throw, a rejected
`play()` promise or the timeout all call `finish('failed')` for the current
token. The first `playing` event calls `onPlaying` once. `finish` clears the
timeout, removes the listeners and resolves the promise.

`stop()` finishes the active playback as `'failed'`, pauses the element,
removes the `src` attribute and calls `load()`. The `playing` getter is
`active !== null`.

`rememberLastIntro(intro)` stores `{asset, kind, text}` as JSON under
`sarjy-last-intro` through `browserStorage`; a null intro or a storage failure
is ignored. `readLastIntro()` parses that value and returns it only when
`asset` and `text` are strings and `kind` is `full` or `short`.

`retargetLastIntro()` (voice id) rewrites the stored intro's `asset` to
`<voice>/<kind>.mp3` for the owner's saved voice (the default voice when none is
saved). `catalog.ts` calls it whenever settings load or a voice is saved, and
`commandSession.svelte.ts` when a voice command changes the voice, so a
slow-start replay greets in the current voice, not the one from the last call
(owner, 3 Dec: a changed voice greeted in the old voice and answered in the new).

`clearGreeting(state, player)` stops the player and nulls `state.greeting`.

`prefetchGreetings(voiceId)` requests `/greetings/<voice>/full.mp3` and
`/greetings/<voice>/short.mp3` with `cache: 'force-cache'` and
`priority: 'low'`, swallowing failures. The default voice is the constant
`aura-2-thalia-en`; it is a provider voice id, not a secret.

### Player state diagram

```mermaid
stateDiagram-v2
    [*] --> Empty
    Empty --> Armed: prepare() plays silent audio muted
    Empty --> Playing: play(url)
    Armed --> Playing: play(url)
    Playing --> Ended: ended event, token current
    Playing --> Failed: error, rejected play, stop, or maxPlayMs
    Ended --> Playing: play(new url), old token finished first
    Failed --> Playing: play(new url)
    Playing --> Playing: play(new url) finishes old as failed
    Ended --> [*]
    Failed --> [*]
```

### Hold sequence

```mermaid
sequenceDiagram
    participant Attempt as sessionAttempt.ts
    participant Hold as createGreetingHold
    participant Player as GreetingPlayer
    participant State as VoiceState
    participant API as Python API
    participant Runtime as LiveKit runtime

    Attempt->>Hold: createGreetingHold(pressedAt, remembered)
    Hold->>Hold: timer = pressedAt + 1500 ms or immediate deadline
    API-->>Attempt: SessionConfig with intro
    Attempt->>Hold: responded(intro)
    Hold->>Hold: record serverIntro, keep waiting
    Runtime-->>Attempt: runtime.connect resolves
    Attempt->>Hold: connected()
    alt serverIntro known
        Hold->>Player: play('/greetings/' + intro.asset)
        Player-->>Hold: promise ended or failed
        Hold->>State: greeting set, then cleared on settle
        Hold-->>Attempt: onOutcome ended or failed
    else no intro known
        Hold->>Hold: resolved, timer cleared, no clip
        Note over Hold: a later responded(intro) is dropped in this case
    end
    alt deadline first
        Hold->>Player: play(serverIntro or remembered)
        Note over Hold: a late intro of another kind swaps after the old promise settles
    end
```

### Invariants and gotchas

- `play()` "Resolve on the ended event, or 'failed' on error, rejection, 404,
  stop or a stalled clip. Never rejects." (interface comment). Callers never
  need a try/catch.
- "Stop the previous clip before swapping sources so its queued events cannot
  resolve the new playback." (code comment). `greeting.test.ts` pins "a stale
  ended from the previous source cannot resolve the new playback".
- The play cap comment reads "Well over twice the longest clip (~20 s), so only
  a genuinely stalled clip hits it."
- The hold comment reads: "The clip plays at the first of this deadline and a
  connected room, so a slow connect never leaves silence after a short
  returning-user clip."
- `SILENT_AUDIO` is a one-frame WAV data URI used only to unlock playback. The
  audio element is shared by every attempt of one connection, which is why the
  attempt id is stored on `ActiveGreeting`: "the attempt id survives Svelte's
  state proxying".
- The prefetch path `/greetings/<voice>/<kind>.mp3` and the play path
  `'/greetings/' + intro.asset` imply `asset` is `'<voice>/<kind>.mp3'`; the
  `greetingHarness` fixtures use exactly that shape.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoiceGreeting` | Caption shape of a clip. | — | `text` plus `kind` `full` or `short`. |
| `ActiveGreeting` | Greeting plus the attempt that owns it. | — | `attempt` survives state proxying. |
| `GreetingPlayer` | Injectable audio seam. | — | `prepare` inside the click; `play` never rejects; `stop`; `playing`. |
| `GREETING_MAX_PLAY_MS` | Hard clip cap. | — (`45_000`) | Only a stalled clip reaches it. |
| `GREETING_MAX_HOLD_MS` | Delay before the clip may start anyway. | — (`1500`) | Measured from the press. |
| `GreetingIntro` | Intro fields needed for playback. | — | `Pick<SessionIntro, 'asset' \| 'kind' \| 'text'>`. |
| `rememberLastIntro(intro)` | Store the last intro. | intro or null -> `void` | Best effort; a storage failure is ignored. |
| `readLastIntro()` | Read and validate the stored intro. | — -> `GreetingIntro \| null` | Rejects wrong types, unknown kind and bad JSON. |
| `retargetLastIntro(voiceId)` | Point the stored intro at the saved voice. | voice id or empty -> `void` | Called from `catalog.ts` `applySettings`; no-op without a stored intro. |
| `GreetingPlayerOptions` | Optional play cap. | — | Test seam; defaults to `GREETING_MAX_PLAY_MS`. |
| `clearGreeting(state, player)` | Stop the clip and drop the caption. | state, player -> `void` | Used on every user action during the greeting. |
| `createBrowserGreetingPlayer(options)` | The real player on one audio element. | options -> `GreetingPlayer` | Token-guarded events; no throw escapes. |
| `prefetchGreetings(voiceId)` | Warm the full and short clips. | voice id or null -> `void` | Best effort; low priority; default voice when none saved. |

## voice/greetingStart.ts

### Purpose

Start the clip at the first of a connected room and the hold deadline, and
reconcile the server intro that arrives after a clip already started.

### Where it sits

Called by `startHold` in `sessionAttempt.ts`. It calls `startBrowserGreeting`
in `greeting.ts` and marks the `CallTimer`.

### Walkthrough

`startBrowserGreeting(state, intro, attempt, player, timer, warn, onOutcome)`
builds the `ActiveGreeting`, writes `state.greeting`, marks
`greeting_started`, calls `player.play('/greetings/' + intro.asset, ...)`, and
attaches a `then` that records the outcome, clears the caption only when this
attempt still owns it, marks `greeting_ended` and, on failure,
`greeting_failed` plus a warning only when owned. It returns the greeting and
the promise; the playback is never awaited by the caller.

`createGreetingHold(deps)` keeps `greeting`, `promise`, `outcome`, `resolved`,
`cancelled`, `serverIntro`, and the timer. The deadline is
`pressedAt + maxHoldMs - now()`; a non-positive remaining time calls `deadline`
immediately, otherwise a timer is set.

- `play(intro, reason)` refuses when cancelled or a clip already exists, marks
  `greeting_hold_released_<reason>`, and calls `startBrowserGreeting`.
- `release(intro, reason)` refuses when cancelled or resolved, sets `resolved`,
  clears the timer and plays.
- `deadline()` clears the timer handle and refuses when cancelled or resolved;
  it takes `serverIntro ?? remembered()`; if neither exists it returns without
  resolving ("nothing to play yet: wait for the response"), otherwise it
  resolves and plays with reason `timeout`.
- `connected()` refuses when cancelled or resolved; with a `serverIntro` it
  releases with reason `connected`, otherwise it resolves and clears the timer
  without playing.
- `responded(intro)` records `serverIntro`. When the hold is already resolved
  and a clip exists, it keeps the clip for the same kind; for a different
  non-null kind it stops the owned clip, clears the greeting, promise and
  outcome, and plays the server clip only after the previous promise settles. A
  null intro in that state stops the owned clip and plays nothing (`if
  (!serverIntro) return;`). When the hold is unresolved and `intro` is null it
  resolves without a clip; when the timer is already gone (the deadline passed
  with nothing to play) it releases the server clip immediately.
- `cancel()` sets `cancelled` and clears the timer; no clip may start after it.

### Invariants and gotchas

- `play()` is guarded by `if (cancelled || greeting) return`, so two release
  paths cannot start two clips.
- The deadline deliberately does not resolve when there is nothing to play;
  `responded` detects that state through `timer === undefined` and plays the
  server clip on arrival. By contrast, a room that connects with no server intro
  resolves the hold with no clip, and a server intro arriving after that is
  dropped because the hold is resolved and has no clip to swap.
- The swap order matters: the new clip starts only in `previous.then(swap)`, so
  a `failed` from the stopped clip cannot resolve the new playback.
- Only an owned greeting is stopped: a superseded attempt must not stop the
  newer attempt's shared player.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `StartedGreeting` | Greeting plus its playback promise. | — | — |
| `startBrowserGreeting(state, intro, attempt, player, timer, warn, onOutcome)` | Writes the greeting and starts playback. | state, intro, attempt, player, timer, warn, outcome callback -> `StartedGreeting` | Marks started, playing, ended and failed; clears the caption on settle. |
| `GreetingHoldReason` | Why the hold released. | — | `'connected'` or `'timeout'`; used in a timer mark. |
| `GreetingHoldDeps` | Hold inputs. | — | `pressedAt` anchors the deadline; `remembered`, `now` and `maxHoldMs` are injectable. |
| `GreetingHold` | Hold handle. | — | `connected`, `responded`, `cancel`; getters `greeting`, `promise`, `outcome`. |
| `createGreetingHold(deps)` | Implements the hold. | deps -> `GreetingHold` | At most one clip; a cancelled hold can never play. With `deps.delayFor` (adaptive timing) the deadline is per clip kind: armed from the remembered kind, and re-armed when the server's intro names its kind. `startedAt` reports when the clip began. |

## Adaptive greeting timing (`ADAPTIVE_GREETING_ENABLED`)

**The problem.** On a slow network the fixed rule starts the short "Hi again"
clip (1.8–2.7 s) at 1.5 s. The clip ends long before Sarjy is ready, leaving
silence under "Connecting…" with the microphone still closed. Silence before
the greeting reads as the call dialling; silence after it reads as a broken
call. So with the switch on, the clip is scheduled to end about when Sarjy is
expected to be ready.

**Off.** The connect hint is `{enabled: false}`, so no probe runs,
`greetingTiming()` is null, the hold gets no `delayFor`, and everything stays
as described above.

**Pieces:**
- [`voice/connectHistory.ts`](../../../../apps/web/src/lib/voice/connectHistory.ts):
  - It stores this browser's recent call starts in localStorage
    (`CONNECT_HISTORY_KEY`, `ConnectSample`): the milliseconds from the hold's
    start to Sarjy listening.
  - `MAX_SAMPLES` is 8, `MAX_SAMPLE_AGE_MS` is 7 days, and samples over 60 s
    are dropped as failed starts.
  - `recordConnect` keeps one sample and `readConnectHistory` reads them.
  - `historyEstimateMs` returns the 75th percentile once there are
    `MIN_SAMPLES` (3).
- [`voice/connectProbe.ts`](../../../../apps/web/src/lib/voice/connectProbe.ts):
  - `startConnectProbe` runs once per page, called from `studio.ts` after the
    settings load. It asks `GET /v1/voice/connect-hint` (`ConnectHint`).
  - When adaptive timing is on, `measureRtt` times two HEAD requests to the
    LiveKit edge (`edgeUrl` turns `wss://` into `https://`) and keeps the
    faster. The first warms DNS and TLS, which also speeds the real call's
    connect. `navigator.connection.rtt` is the fallback.
  - `greetingTiming()` returns a `GreetingTiming`: the expected readiness, its
    source (`history`, `probe` or `fixed`) and the probe round trip.
  - `resetConnectProbe` is for tests.
- [`voice/greetingSchedule.ts`](../../../../apps/web/src/lib/voice/greetingSchedule.ts) (pure):
  - `expectedReadyMs` uses the history first, then
    `PROBE_BASE_MS + PROBE_ROUND_TRIPS × rtt`, else unknown.
  - `holdDelayMs` keeps `MIN_HOLD_MS` (1.5 s) for an unknown estimate or the
    full introduction.
  - For a short clip (`GreetingKind`) it returns
    the expected time minus `SHORT_CLIP_MS` (2.3 s) and `LEAD_MS` (0.3 s), clamped between `MIN_HOLD_MS` and
    `MAX_HOLD_MS` (6 s).
  - Sarjy becoming ready still releases the clip at once.

**During a call**
([`voice/adaptiveStart.ts`](../../../../apps/web/src/lib/voice/adaptiveStart.ts),
used by `sessionAttempt.ts`): `createAdaptiveStart` returns an `AdaptiveStart`
for a microphone call while adaptive timing is on, and null otherwise.
- The hold's clock starts when the hold does, after any microphone prompt, not
  at the press.
- When Sarjy is ready, the start is recorded with `recordConnect`, and the
  timings are sent with `sendStartTiming` (`StartTimingReport`).
- If the clip ended first, `waitingAfterGreeting` makes the stage say "Almost
  ready…". After `SLOW_CONNECT_AFTER_MS` (8 s), `slowConnect` says "Slow
  connection, still connecting…".
- `responded`, `greetingSettled`, `ready` and `finish` are the attempt's hooks
  into it. `startSessionAttempt` calls `finish` in a `finally`, so a cancelled,
  failed or superseded attempt never leaves its label behind. Only the attempt
  that raised the label, and only while it is still current, clears it; cancel
  (`cancelConnection`) and `resetCallState` clear both flags themselves.

## voice/greetingHarness.ts

### Purpose

Shared fixtures for the greeting and connection unit tests. It is a `.ts` file
under `voice/` but imports `vitest`, so it must never be imported by app code.

### Where it sits

Imported by `connection-greeting.test.ts`, `connection-greeting-hold.test.ts`,
`connection-greeting-failure.test.ts` and
`connection-greeting-lifecycle.test.ts`.

### Walkthrough

`config` is a base `SessionConfig` (`sess-1`, a fake WebSocket URL, 60-second
expiry, voice `voice-1`). `full` and `short` add an intro whose asset is
`voice-1/full.mp3` or `voice-1/short.mp3`, confirming the asset shape expected
by `startBrowserGreeting`. `deferred<T>()` returns a promise with its resolve
and reject. `fakePlayer()` is a `GreetingPlayer` spy whose `play` stays pending
until `finish('ended' | 'failed')` or `stop()` (which resolves `failed`);
`harness(player, greetingMaxWaitMs)` builds `initialVoiceState` and a real
`createVoiceConnection` with fixed deps (`c1`, language `en`, voice `v1`, stub
meters), and `allowMicrophone()` stubs `navigator.mediaDevices.getUserMedia`.
`FakeRuntime` counts connects, microphone calls and starts, interrupts,
disconnects and texts, and exposes `connectGate`, `micGate` and `micError` to
gate and fail async steps; `harness` casts it to `VoiceRuntime`.

### Invariants and gotchas

- `fakePlayer.stop()` resolves the in-flight `play` with `failed`, matching the
  production `stop()`; tests rely on that to end a hanging greeting.
- The harness points `getConversationId` at `c1` and uses a stub
  `meters` object, so the tests observe state without media.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `config` | Base session fixture. | — | Fake URL, 60-second expiry, voice `voice-1`. |
| `full` | Fixture with a full intro. | — | Asset `voice-1/full.mp3`. |
| `short` | Fixture with a short intro. | — | Asset `voice-1/short.mp3`. |
| `deferred` | Manually settled promise. | — -> `{promise, resolve, reject}` | — |
| `fakePlayer()` | Controllable player spy. | — -> `GreetingPlayer` plus `finish` | `stop` resolves the in-flight play as `failed`. |
| `FakeRuntime` | Runtime double with counters and gates. | — | `micError` makes `startMicrophone` throw after the gate. |
| `harness` | Builds a connection with fixed deps. | player, wait -> `{state, runtime, player, connection}` | Stubs the microphone and meters. |
| `allowMicrophone()` | Stubs `getUserMedia`. | — -> `void` | Probe stream has no tracks to stop. |

## Tests

- `../../../../apps/web/src/lib/voice/greeting.test.ts` — play cap, the first
  `playing` mark, stale events from a previous source, remembered-intro round
  trip and malformed storage.
- `../../../../apps/web/src/lib/voice/connection-greeting.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-hold.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-failure.test.ts`
- `../../../../apps/web/src/lib/voice/connection-greeting-lifecycle.test.ts`
- `../../../../apps/web/test/call-greeting.spec.ts`
