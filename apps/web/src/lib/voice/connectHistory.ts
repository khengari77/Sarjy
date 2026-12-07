import { browserStorage, type BrowserStorage } from '../storage';

/**
 * How long this browser's recent calls took to become ready (ADAPTIVE_GREETING_ENABLED): from the moment the
 * greeting hold started (after the microphone and the conversation were ready) until Sarjy reported it was
 * listening. The adaptive greeting starts its clip so it ends near that moment.
 */

export const CONNECT_HISTORY_KEY = 'sarjy-connect-history';
/** Samples kept, newest last. */
export const MAX_SAMPLES = 8;
/** Older samples describe another network (another place, another day) and are dropped. */
export const MAX_SAMPLE_AGE_MS = 7 * 24 * 60 * 60 * 1000;
/** Below this many recent samples the history is not trusted; the probe estimate is used instead. */
export const MIN_SAMPLES = 3;
/** A sample longer than this is a failed or abandoned start, not a slow network. */
const MAX_SAMPLE_MS = 60_000;

export interface ConnectSample {
  /** Milliseconds from the hold start to agent-ready. */
  ms: number;
  /** When it was measured (epoch ms). */
  at: number;
}

function valid(value: unknown): value is ConnectSample {
  const item = value as Partial<ConnectSample> | null;
  return (
    !!item &&
    typeof item.ms === 'number' &&
    Number.isFinite(item.ms) &&
    item.ms >= 0 &&
    item.ms <= MAX_SAMPLE_MS &&
    typeof item.at === 'number' &&
    Number.isFinite(item.at)
  );
}

export function readConnectHistory(now = Date.now(), storage: BrowserStorage = browserStorage()): ConnectSample[] {
  let parsed: unknown;
  try {
    parsed = JSON.parse(storage.getItem(CONNECT_HISTORY_KEY) ?? '[]');
  } catch {
    return [];
  }
  if (!Array.isArray(parsed)) return [];
  return parsed.filter(valid).filter((sample) => now - sample.at <= MAX_SAMPLE_AGE_MS);
}

/** Keep one measured start; malformed or absurd values are ignored. */
export function recordConnect(ms: number, now = Date.now(), storage: BrowserStorage = browserStorage()): void {
  const sample = { ms: Math.round(ms), at: now };
  if (!valid(sample)) return;
  const samples = [...readConnectHistory(now, storage), sample].slice(-MAX_SAMPLES);
  storage.setItem(CONNECT_HISTORY_KEY, JSON.stringify(samples));
}

/** The 75th percentile of the recent samples, or null with too few of them. */
export function historyEstimateMs(now = Date.now(), storage: BrowserStorage = browserStorage()): number | null {
  const values = readConnectHistory(now, storage)
    .map((sample) => sample.ms)
    .sort((a, b) => a - b);
  if (values.length < MIN_SAMPLES) return null;
  return values[Math.min(values.length - 1, Math.ceil(values.length * 0.75) - 1)];
}
