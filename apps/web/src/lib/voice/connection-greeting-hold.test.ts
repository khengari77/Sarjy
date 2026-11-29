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

describe('greeting hold deadline', () => {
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

  it('plays at connect when the room is ready before the deadline', async () => {
    vi.useFakeTimers();
    mocks.start.mockResolvedValueOnce(full);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.play).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    expect(player.play).toHaveBeenCalledTimes(1);

    player.finish('ended');
    await connecting;
  });

  it('plays at exactly 1.5 s when the room is still connecting', async () => {
    vi.useFakeTimers();
    mocks.start.mockResolvedValueOnce(full);
    const { runtime, player, connection } = harness();
    const gate = deferred();
    runtime.connectGate = gate.promise;

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.play).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS - 1);
    expect(player.play).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(player.play).toHaveBeenCalledWith('/greetings/voice-1/full.mp3', expect.any(Function));

    gate.resolve();
    player.finish('ended');
    await connecting;
  });

  it('plays the remembered intro at the deadline when the response is late', async () => {
    vi.useFakeTimers();
    const remembered = { asset: 'voice-9/short.mp3', kind: 'short' as const, text: 'Welcome back.' };
    rememberedStore(remembered);
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    expect(player.play).toHaveBeenCalledWith('/greetings/voice-9/short.mp3', expect.any(Function));

    // Same kind, different asset: the clip already playing stays.
    session.resolve(short);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.stop).not.toHaveBeenCalled();
    expect(player.play).toHaveBeenCalledTimes(1);

    player.finish('ended');
    await connecting;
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

  it('plays on arrival when the deadline passes without a remembered intro', async () => {
    vi.useFakeTimers();
    rememberedStore(null);
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    expect(player.play).not.toHaveBeenCalled();

    session.resolve(short);
    await vi.advanceTimersByTimeAsync(0);
    expect(player.play).toHaveBeenCalledWith('/greetings/voice-1/short.mp3', expect.any(Function));

    player.finish('ended');
    await connecting;
  });

  it('cancel during the hold plays nothing and leaves no timer', async () => {
    vi.useFakeTimers();
    rememberedStore({ asset: 'voice-9/full.mp3', kind: 'full', text: 'Welcome back.' });
    const session = deferred<SessionConfig>();
    mocks.start.mockReturnValueOnce(session.promise);
    const { player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(500);
    await connection.cancelConnect();
    await vi.advanceTimersByTimeAsync(5000);

    expect(player.play).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
    session.resolve(full);
    await connecting;
  });

  it('session failure during the hold plays nothing', async () => {
    vi.useFakeTimers();
    rememberedStore({ asset: 'voice-9/full.mp3', kind: 'full', text: 'Welcome back.' });
    mocks.start.mockRejectedValueOnce(new Error('VOICE_UNAVAILABLE'));
    const { state, player, connection } = harness();

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(GREETING_MAX_HOLD_MS);
    await connecting;

    expect(player.play).not.toHaveBeenCalled();
    expect(state.voiceErrorCode).toBe('VOICE_UNAVAILABLE');
  });
});
