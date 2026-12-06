/**
 * Start the browser greeting at the first of a connected room or the hold
 * deadline, so a slow connect never leaves silence after a short clip.
 */

import type { CallTimer } from './callTiming';
import type { VoiceState } from './connection';
import { GREETING_MAX_HOLD_MS, type ActiveGreeting, type GreetingIntro, type GreetingPlayer } from './greeting';

export interface StartedGreeting {
  greeting: ActiveGreeting;
  promise: Promise<'ended' | 'failed'>;
}

export function startBrowserGreeting(
  state: VoiceState,
  intro: GreetingIntro,
  attempt: number,
  player: GreetingPlayer,
  timer: CallTimer | undefined,
  warn: () => void,
  onOutcome: (outcome: 'ended' | 'failed') => void,
): StartedGreeting {
  const greeting: ActiveGreeting = { text: intro.text, kind: intro.kind, attempt, asset: intro.asset };
  state.greeting = greeting;
  timer?.mark('greeting_started');
  // Runs while room.connect() and agent startup proceed; never awaited here.
  const promise = player.play('/greetings/' + intro.asset, () => timer?.mark('greeting_audio_playing'));
  void promise.then((outcome) => {
    onOutcome(outcome);
    // A deliberate stop clears the caption first; only a real failure warns.
    const owned = state.greeting?.attempt === greeting.attempt;
    if (owned) state.greeting = null;
    timer?.mark('greeting_ended');
    if (outcome === 'failed') {
      timer?.mark('greeting_failed');
      if (owned) warn();
    }
  });
  return { greeting, promise };
}

export type GreetingHoldReason = 'connected' | 'timeout';

export interface GreetingHoldDeps {
  state: VoiceState;
  player: GreetingPlayer;
  timer?: CallTimer;
  attempt: number;
  /** `Date.now()` when the caller pressed, so the deadline is measured from the click. */
  pressedAt: number;
  warn(): void;
  onOutcome(outcome: 'ended' | 'failed'): void;
  now?(): number;
  maxHoldMs?: number;
  /** The intro remembered from the previous successful call. */
  remembered?(): GreetingIntro | null;
  /**
   * Adaptive timing (ADAPTIVE_GREETING_ENABLED): the hold for a clip of this kind (null: not known yet), measured
   * from `pressedAt`. Absent, every clip uses `maxHoldMs` exactly as before.
   */
  delayFor?(kind: GreetingIntro['kind'] | null): number;
}

export interface GreetingHold {
  readonly greeting: ActiveGreeting | null;
  readonly promise: Promise<'ended' | 'failed'> | null;
  readonly outcome: 'ended' | 'failed' | null;
  /** When the clip started (the hold's clock), or null before it does. */
  readonly startedAt: number | null;
  /** The room connected: start the held clip now, if one is known. */
  connected(): void;
  /** The session response arrived; null means it carries no intro. */
  responded(intro: GreetingIntro | null): void;
  /** Stop the hold timer; no clip may start afterwards. */
  cancel(): void;
}

export function createGreetingHold(deps: GreetingHoldDeps): GreetingHold {
  const now = deps.now ?? (() => Date.now());
  const maxHoldMs = deps.maxHoldMs ?? GREETING_MAX_HOLD_MS;
  let greeting: ActiveGreeting | null = null;
  let promise: Promise<'ended' | 'failed'> | null = null;
  let outcome: 'ended' | 'failed' | null = null;
  // Resolved means the hold is decided (a clip started or there is none to play).
  let resolved = false;
  let cancelled = false;
  let serverIntro: GreetingIntro | null | undefined;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let startedAt: number | null = null;

  const clearTimer = () => {
    if (timer !== undefined) clearTimeout(timer);
    timer = undefined;
  };

  const play = (intro: GreetingIntro, reason: GreetingHoldReason) => {
    if (cancelled || greeting) return;
    startedAt = now();
    deps.timer?.mark(`greeting_hold_released_${reason}`);
    const started = startBrowserGreeting(
      deps.state,
      intro,
      deps.attempt,
      deps.player,
      deps.timer,
      deps.warn,
      (value) => {
        outcome = value;
        deps.onOutcome(value);
      },
    );
    greeting = started.greeting;
    promise = started.promise;
  };

  const release = (intro: GreetingIntro, reason: GreetingHoldReason) => {
    if (cancelled || resolved) return;
    resolved = true;
    clearTimer();
    play(intro, reason);
  };

  const deadline = () => {
    timer = undefined;
    if (cancelled || resolved) return;
    // A response that already arrived wins; otherwise replay the remembered
    // clip and let the late response reconcile below.
    const intro = serverIntro ?? deps.remembered?.() ?? null;
    if (!intro) return; // nothing to play yet: wait for the response
    resolved = true;
    play(intro, 'timeout');
  };

  const holdFor = (kind: GreetingIntro['kind'] | null) => (deps.delayFor ? deps.delayFor(kind) : maxHoldMs);
  const arm = (kind: GreetingIntro['kind'] | null) => {
    clearTimer();
    const remaining = deps.pressedAt + holdFor(kind) - now();
    if (remaining <= 0) deadline();
    else timer = setTimeout(deadline, remaining);
  };
  arm(deps.delayFor ? (deps.remembered?.()?.kind ?? null) : null);

  return {
    get greeting() {
      return greeting;
    },
    get promise() {
      return promise;
    },
    get outcome() {
      return outcome;
    },
    get startedAt() {
      return startedAt;
    },

    connected() {
      if (cancelled || resolved) return;
      if (serverIntro) release(serverIntro, 'connected');
      else {
        resolved = true;
        clearTimer();
      }
    },

    responded(intro) {
      if (cancelled) return;
      serverIntro = intro ?? null;
      if (resolved) {
        // A remembered clip may already play. Keep it when it is the same clip (same kind and voice); otherwise
        // swap to the server's clip once the old playback settles, so the greeting never uses an old voice.
        if (!greeting) return;
        if (serverIntro && serverIntro.kind === greeting.kind && serverIntro.asset === greeting.asset) return;
        // The same greeting already finished in another voice: never say it twice.
        if (outcome === 'ended' && serverIntro && serverIntro.kind === greeting.kind) return;
        const previous = promise;
        const owned = deps.state.greeting?.attempt === deps.attempt;
        if (owned) {
          deps.player.stop();
          deps.state.greeting = null;
        }
        greeting = null;
        promise = null;
        outcome = null;
        if (!serverIntro) return;
        const swap = () => play(serverIntro as GreetingIntro, 'timeout');
        if (previous) void previous.then(swap);
        else swap();
        return;
      }
      if (!serverIntro) {
        resolved = true;
        clearTimer();
        return;
      }
      // Adaptive timing: the kind is known now, so a pending hold is re-armed for it (a full intro keeps the floor,
      // a short clip may wait longer so it ends near Sarjy being ready).
      if (deps.delayFor && timer !== undefined) {
        arm(serverIntro.kind);
        return;
      }
      // The timer is gone either because the deadline passed or because the
      // hold was never armed; either way the clip starts on arrival.
      if (timer === undefined) release(serverIntro, 'timeout');
    },

    cancel() {
      cancelled = true;
      clearTimer();
    },
  };
}
