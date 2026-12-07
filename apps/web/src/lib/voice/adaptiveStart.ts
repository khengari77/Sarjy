import type { SessionConfig } from '../api';
import { sendStartTiming } from '../chat/session';
import type { VoiceState } from './connection';
import { recordConnect } from './connectHistory';
import { greetingTiming, type GreetingTiming } from './connectProbe';
import { holdDelayMs, type GreetingKind } from './greetingSchedule';

/** After the clip ended with Sarjy still not ready, this long until the label says the line is slow. */
export const SLOW_CONNECT_AFTER_MS = 8_000;

/**
 * One call start's adaptive greeting timing (ADAPTIVE_GREETING_ENABLED), or null while it is off. It tells the hold
 * how long to wait for each clip, labels the wait after a clip that ended too early, and, once Sarjy is ready, keeps
 * the start in the connect history and reports the timings for tuning.
 */
export function createAdaptiveStart(
  state: VoiceState,
  options: { microphone: boolean; greetingTiming?: GreetingTiming | null; isCurrent(): boolean },
) {
  const given = options.greetingTiming;
  const timing = options.microphone ? (given !== undefined ? given : greetingTiming()) : null;
  if (!timing) return null;
  const holdStartedAt = Date.now();
  let sessionResponseAt: number | null = null;
  let greetingEndedAt: number | null = null;
  let slowTimer: ReturnType<typeof setTimeout> | undefined;
  /** Whether this attempt raised the label. Only the current attempt touches it: a superseded one was already
   *  cleared by cancel/end, and the label on screen now belongs to a newer call. */
  let labelled = false;

  const clearWait = () => {
    clearTimeout(slowTimer);
    const mine = labelled && options.isCurrent();
    labelled = false;
    if (!mine) return;
    state.waitingAfterGreeting = false;
    state.slowConnect = false;
  };
  const since = (at: number | null) => (at === null ? undefined : Math.max(0, Math.round(at - holdStartedAt)));

  return {
    /** The hold's clock starts now: a microphone prompt may already have taken seconds since the press. */
    holdStartedAt,
    delayFor: (kind: GreetingKind | null) => holdDelayMs(timing.expectedMs, kind),
    responded() {
      sessionResponseAt = Date.now();
    },
    /** The clip settled; if it ended with Sarjy still connecting, say so, and later that the line is slow. */
    greetingSettled(outcome: 'ended' | 'failed') {
      greetingEndedAt = Date.now();
      if (outcome !== 'ended' || !options.isCurrent() || state.live !== null || !state.connecting) return;
      labelled = true;
      state.waitingAfterGreeting = true;
      slowTimer = setTimeout(() => {
        if (labelled && options.isCurrent() && state.waitingAfterGreeting) state.slowConnect = true;
      }, SLOW_CONNECT_AFTER_MS);
    },
    /** Sarjy is ready: this start becomes history, so the next call on this network waits about as long. */
    ready(config: SessionConfig, greetingStartedAt: number | null, kind: GreetingKind | null) {
      clearWait();
      const readyAt = Date.now();
      recordConnect(readyAt - holdStartedAt);
      const timings = {
        session_response_ms: since(sessionResponseAt),
        agent_ready_ms: since(readyAt),
        greeting_started_ms: since(greetingStartedAt),
        greeting_ended_ms: since(greetingEndedAt),
        estimate_ms: timing.expectedMs ?? undefined,
        probe_rtt_ms: timing.probeRttMs ?? undefined,
      };
      void sendStartTiming(config.id, {
        timings: Object.fromEntries(
          Object.entries(timings).filter((entry): entry is [string, number] => entry[1] !== undefined),
        ),
        greeting_kind: kind ?? config.intro?.kind ?? 'none',
        source: timing.source,
      }).catch(() => undefined);
    },
    /** Every exit of the attempt (ready, failure, cancel, superseded) ends here; safe to call twice. */
    finish: clearWait,
  };
}

export type AdaptiveStart = NonNullable<ReturnType<typeof createAdaptiveStart>>;
