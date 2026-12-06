/**
 * When to start the pre-recorded greeting on a slow network (ADAPTIVE_GREETING_ENABLED). Pure.
 *
 * Silence before the greeting reads as the call dialling; silence after it reads as a broken call. So the short
 * "Hi again" clip starts late enough to end about when Sarjy is expected to be ready, never earlier than the fixed
 * rule (1.5 s) and never later than a cap, so nobody waits long in silence. Sarjy becoming ready still starts the
 * clip at once. The full introduction (13 to 21 s) already covers a slow start, so it keeps the fixed rule.
 */

import type { GreetingIntro } from './greeting';

/** The fixed rule's hold, kept as the floor. */
export const MIN_HOLD_MS = 1500;
/** The longest silent hold before the clip starts anyway. */
export const MAX_HOLD_MS = 6000;
/** The short clips run 1.8 to 2.7 s across the voices; 2.3 s for the default voice. */
export const SHORT_CLIP_MS = 2300;
/** The clip should end a moment before Sarjy is ready, so the first words follow without a gap. */
export const LEAD_MS = 300;

/** No history yet: a fixed start-up cost plus the network round trips a call start makes (signal, ICE, DTLS, agent). */
export const PROBE_BASE_MS = 2000;
export const PROBE_ROUND_TRIPS = 6;

export type GreetingKind = GreetingIntro['kind'];

/** Expected ms from the hold start to Sarjy being ready: the history first, then the probe, else unknown. */
export function expectedReadyMs(historyMs: number | null, probeRttMs: number | null): number | null {
  if (historyMs !== null) return historyMs;
  if (probeRttMs !== null) return PROBE_BASE_MS + PROBE_ROUND_TRIPS * probeRttMs;
  return null;
}

/** How long to hold the clip after the hold starts, for a clip of this kind (null: not known yet). */
export function holdDelayMs(expectedMs: number | null, kind: GreetingKind | null): number {
  if (expectedMs === null || kind === 'full') return MIN_HOLD_MS;
  const delay = expectedMs - SHORT_CLIP_MS - LEAD_MS;
  return Math.round(Math.min(MAX_HOLD_MS, Math.max(MIN_HOLD_MS, delay)));
}
