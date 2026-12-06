import { request } from '../api';
import { historyEstimateMs } from './connectHistory';
import { expectedReadyMs } from './greetingSchedule';

/**
 * The adaptive greeting's network probe (ADAPTIVE_GREETING_ENABLED). Once per page, when the browser is idle, it
 * asks the API whether adaptive timing is on and, if so, times two HEAD requests to the LiveKit edge the rooms live
 * on. The first warms DNS and TLS (which also speeds the real call's connect); the faster one is the round trip.
 * With the switch off the API names no URL and nothing is probed.
 */

export interface ConnectHint {
  enabled: boolean;
  livekit_url?: string | null;
}

export interface GreetingTiming {
  /** Expected ms from the hold start to Sarjy being ready, or null when unknown (the fixed rule applies). */
  expectedMs: number | null;
  source: 'history' | 'probe' | 'fixed';
  probeRttMs: number | null;
}

type Fetch = (input: string, init?: RequestInit) => Promise<unknown>;

interface ProbeState {
  enabled: boolean;
  rttMs: number | null;
}

let state: ProbeState = { enabled: false, rttMs: null };
let started = false;

/** wss://x.livekit.cloud → https://x.livekit.cloud/ (the edge answers HEAD on its root). */
export function edgeUrl(livekitUrl: string): string | null {
  try {
    const url = new URL(livekitUrl);
    url.protocol = url.protocol === 'ws:' ? 'http:' : 'https:';
    url.pathname = '/';
    url.search = '';
    url.hash = '';
    return url.toString();
  } catch {
    return null;
  }
}

/** The faster of two timed HEAD requests, in ms, or null when the edge cannot be reached. */
export async function measureRtt(url: string, fetchImpl: Fetch = fetch, now = () => performance.now()) {
  const samples: number[] = [];
  for (let attempt = 0; attempt < 2; attempt += 1) {
    const started = now();
    try {
      await fetchImpl(url, { method: 'HEAD', mode: 'no-cors', cache: 'no-store', credentials: 'omit' });
    } catch {
      return samples.length ? Math.min(...samples) : null;
    }
    samples.push(now() - started);
  }
  return Math.round(Math.min(...samples));
}

function networkHintRtt(): number | null {
  const rtt = (navigator as Navigator & { connection?: { rtt?: number } }).connection?.rtt;
  return typeof rtt === 'number' && rtt > 0 ? rtt : null;
}

/** Run once per page, off the critical path. Never throws. */
export function startConnectProbe(
  loadHint: () => Promise<ConnectHint> = () => request<ConnectHint>('voice/connect-hint'),
  fetchImpl: Fetch = fetch,
): Promise<void> {
  if (started) return Promise.resolve();
  started = true;
  return (async () => {
    let hint: ConnectHint;
    try {
      hint = await loadHint();
    } catch {
      return;
    }
    if (!hint.enabled) return;
    state = { enabled: true, rttMs: networkHintRtt() };
    const url = hint.livekit_url ? edgeUrl(hint.livekit_url) : null;
    if (!url) return;
    const rtt = await measureRtt(url, fetchImpl);
    if (rtt !== null) state = { enabled: true, rttMs: rtt };
  })().catch(() => undefined);
}

/** The timing for the call starting now, or null while adaptive timing is off (or not known yet). */
export function greetingTiming(): GreetingTiming | null {
  if (!state.enabled) return null;
  const history = historyEstimateMs();
  const expectedMs = expectedReadyMs(history, state.rttMs);
  return {
    expectedMs,
    source: history !== null ? 'history' : state.rttMs !== null ? 'probe' : 'fixed',
    probeRttMs: state.rttMs,
  };
}

/** Tests only. */
export function resetConnectProbe(next: ProbeState = { enabled: false, rttMs: null }): void {
  state = next;
  started = false;
}
