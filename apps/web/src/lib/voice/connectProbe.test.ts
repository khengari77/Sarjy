import { afterEach, describe, expect, it, vi } from 'vitest';
import { edgeUrl, greetingTiming, measureRtt, resetConnectProbe, startConnectProbe } from './connectProbe';
import { PROBE_BASE_MS, PROBE_ROUND_TRIPS } from './greetingSchedule';

afterEach(() => {
  resetConnectProbe();
  vi.unstubAllGlobals();
});

function stubStorage(history: { ms: number; at: number }[] = []) {
  const map = new Map([['sarjy-connect-history', JSON.stringify(history)]]);
  vi.stubGlobal('window', {
    localStorage: { getItem: (key: string) => map.get(key) ?? null, setItem: (k: string, v: string) => map.set(k, v) },
  });
}

describe('connect probe', () => {
  it('turns the LiveKit URL into its HTTPS edge root', () => {
    expect(edgeUrl('wss://sarjy-abc.livekit.cloud')).toBe('https://sarjy-abc.livekit.cloud/');
    expect(edgeUrl('ws://localhost:7880/rtc?x=1')).toBe('http://localhost:7880/');
    expect(edgeUrl('not a url')).toBeNull();
  });

  it('takes the faster of two timed requests (the first also warms DNS and TLS)', async () => {
    const times = [0, 400, 400, 520];
    const fetchImpl = vi.fn(async () => undefined);
    expect(await measureRtt('https://edge/', fetchImpl, () => times.shift()!)).toBe(120);
    expect(fetchImpl).toHaveBeenCalledWith('https://edge/', expect.objectContaining({ method: 'HEAD' }));
  });

  it('does nothing while the switch is off', async () => {
    stubStorage();
    const fetchImpl = vi.fn();
    await startConnectProbe(async () => ({ enabled: false }), fetchImpl);
    expect(fetchImpl).not.toHaveBeenCalled();
    expect(greetingTiming()).toBeNull();
  });

  it('estimates from the probe until there is history, then from the history', async () => {
    stubStorage();
    vi.stubGlobal('navigator', {});
    const times = [0, 300, 300, 400];
    vi.stubGlobal('performance', { now: () => times.shift() ?? 400 });
    await startConnectProbe(
      async () => ({ enabled: true, livekit_url: 'wss://edge.livekit.cloud' }),
      async () => undefined,
    );
    expect(greetingTiming()).toEqual({
      expectedMs: PROBE_BASE_MS + PROBE_ROUND_TRIPS * 100,
      source: 'probe',
      probeRttMs: 100,
    });
    const now = Date.now();
    stubStorage([4000, 5000, 6000].map((ms) => ({ ms, at: now })));
    expect(greetingTiming()).toMatchObject({ expectedMs: 6000, source: 'history' });
  });

  it('keeps working when the edge cannot be reached', async () => {
    stubStorage();
    vi.stubGlobal('navigator', { connection: { rtt: 250 } });
    await startConnectProbe(
      async () => ({ enabled: true, livekit_url: 'wss://edge.livekit.cloud' }),
      async () => {
        throw new Error('offline');
      },
    );
    expect(greetingTiming()).toMatchObject({ probeRttMs: 250, source: 'probe' });
  });
});
