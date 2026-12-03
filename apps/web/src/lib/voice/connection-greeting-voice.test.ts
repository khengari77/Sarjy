import { afterEach, describe, expect, it, vi } from 'vitest';
import type { SessionConfig } from '../api';
import { full, deferred, harness, short } from './greetingHarness';
import { GREETING_MAX_HOLD_MS } from './greeting';

const mocks = vi.hoisted(() => ({
  start: vi.fn(),
  mark: vi.fn(async () => {}),
  end: vi.fn(async () => {}),
}));

vi.mock('../chat/session', () => ({
  startVoiceSession: mocks.start,
  markIntroComplete: mocks.mark,
  endVoiceSession: mocks.end,
}));

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

// A changed voice must never greet in the old one (owner, 3 Dec): the clip remembered for slow starts follows the
// saved voice, and a late server answer in another voice replaces it.
describe('greeting voice follows the saved voice', () => {
  function rememberedStore(intro: { asset: string; kind: 'full' | 'short'; text: string } | null) {
    const stored = new Map<string, string>();
    if (intro) stored.set('sarjy-last-intro', JSON.stringify(intro));
    vi.stubGlobal('window', {
      localStorage: {
        getItem: (key: string) => stored.get(key) ?? null,
        setItem: (key: string, value: string) => stored.set(key, value),
      },
    });
    return stored;
  }

  it('keeps the remembered clip when the late response is the same clip', async () => {
    vi.useFakeTimers();
    rememberedStore({ asset: 'voice-1/short.mp3', kind: 'short', text: 'Welcome back.' });
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    session.resolve(short);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.stop).not.toHaveBeenCalled();
    expect(player.play).toHaveBeenCalledTimes(1);

    player.finish('ended');
    await connecting;
  });

  it('never replays a finished greeting just because the late response names another voice', async () => {
    vi.useFakeTimers();
    rememberedStore({ asset: 'voice-9/short.mp3', kind: 'short', text: 'Welcome back.' });
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    player.finish('ended');
    await vi.advanceTimersByTimeAsync(0);
    session.resolve(short);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.play).toHaveBeenCalledTimes(1);

    await connecting;
  });

  it('a saved voice retargets the remembered clip to that voice', async () => {
    const stored = rememberedStore({ asset: 'voice-9/short.mp3', kind: 'short', text: 'Welcome back.' });
    const { retargetLastIntro, readLastIntro } = await import('./greeting');
    retargetLastIntro('voice-1');
    expect(readLastIntro()).toEqual({ asset: 'voice-1/short.mp3', kind: 'short', text: 'Welcome back.' });
    retargetLastIntro('');
    expect(JSON.parse(stored.get('sarjy-last-intro') ?? '{}').asset).toBe('aura-2-thalia-en/short.mp3');
  });

  it('swaps to the server clip when the late response has a different kind', async () => {
    vi.useFakeTimers();
    rememberedStore({ asset: 'voice-9/short.mp3', kind: 'short', text: 'Welcome back.' });
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    expect(player.play).toHaveBeenCalledTimes(1);

    session.resolve(full);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.stop).toHaveBeenCalled();
    expect(player.play).toHaveBeenLastCalledWith('/greetings/voice-1/full.mp3', expect.any(Function));

    player.finish('ended');
    await connecting;
  });
});
