import { afterEach, describe, expect, it, vi } from 'vitest';
import type { GreetingPlayer } from './greeting';
import { createGreetingHold } from './greetingStart';
import { holdDelayMs, MIN_HOLD_MS } from './greetingSchedule';
import type { VoiceState } from './connection';

afterEach(() => vi.useRealTimers());

const SHORT = { asset: 'v/short.mp3', kind: 'short' as const, text: 'Hi again.' };
const FULL = { asset: 'v/full.mp3', kind: 'full' as const, text: 'Hello…' };

function player(): GreetingPlayer & { play: ReturnType<typeof vi.fn> } {
  return {
    prepare: vi.fn(),
    play: vi.fn(() => new Promise<'ended' | 'failed'>(() => {})),
    stop: vi.fn(),
    playing: false,
  } as never;
}

function hold(expectedMs: number | null, remembered: typeof SHORT | null) {
  const audio = player();
  const h = createGreetingHold({
    state: { greeting: null } as unknown as VoiceState,
    player: audio,
    attempt: 1,
    pressedAt: Date.now(),
    warn: vi.fn(),
    onOutcome: vi.fn(),
    remembered: () => remembered,
    delayFor: (kind) => holdDelayMs(expectedMs, kind),
  });
  return { h, audio };
}

describe('adaptive greeting hold', () => {
  it('holds a short clip until it would end near Sarjy being ready', async () => {
    vi.useFakeTimers();
    const { audio } = hold(6000, SHORT);
    await vi.advanceTimersByTimeAsync(MIN_HOLD_MS);
    expect(audio.play).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(holdDelayMs(6000, 'short') - MIN_HOLD_MS);
    expect(audio.play).toHaveBeenCalledWith('/greetings/v/short.mp3', expect.any(Function));
  });

  it('starts at once when Sarjy is ready first', async () => {
    vi.useFakeTimers();
    const { h, audio } = hold(6000, SHORT);
    h.responded(SHORT);
    await vi.advanceTimersByTimeAsync(500);
    h.connected();
    expect(audio.play).toHaveBeenCalledTimes(1);
  });

  it('a full introduction from the server keeps the fixed hold', async () => {
    vi.useFakeTimers();
    const { h, audio } = hold(6000, SHORT);
    h.responded(FULL);
    await vi.advanceTimersByTimeAsync(MIN_HOLD_MS);
    expect(audio.play).toHaveBeenCalledWith('/greetings/v/full.mp3', expect.any(Function));
  });

  it('with no estimate it is the fixed rule', async () => {
    vi.useFakeTimers();
    const { audio } = hold(null, SHORT);
    await vi.advanceTimersByTimeAsync(MIN_HOLD_MS);
    expect(audio.play).toHaveBeenCalledTimes(1);
  });
});
