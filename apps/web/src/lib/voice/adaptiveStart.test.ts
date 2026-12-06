import { afterEach, describe, expect, it, vi } from 'vitest';
import { createAdaptiveStart, SLOW_CONNECT_AFTER_MS } from './adaptiveStart';
import type { VoiceState } from './connection';

vi.mock('../chat/session', () => ({ sendStartTiming: vi.fn(async () => {}) }));
vi.mock('./connectHistory', () => ({ recordConnect: vi.fn() }));

afterEach(() => vi.useRealTimers());

const timing = { expectedMs: 7000, source: 'history' as const, probeRttMs: 150 };

function connectingState() {
  return { live: null, connecting: true, waitingAfterGreeting: false, slowConnect: false } as unknown as VoiceState;
}

describe('adaptive start label ownership', () => {
  it('a superseded attempt neither clears nor escalates the newer call’s label', () => {
    vi.useFakeTimers();
    const state = connectingState();
    let current = 'a';
    const a = createAdaptiveStart(state, {
      microphone: true,
      greetingTiming: timing,
      isCurrent: () => current === 'a',
    })!;
    a.greetingSettled('ended');
    expect(state.waitingAfterGreeting).toBe(true);

    // Cancel clears the shared flags itself; then a new attempt raises its own label.
    state.waitingAfterGreeting = false;
    current = 'b';
    const b = createAdaptiveStart(state, {
      microphone: true,
      greetingTiming: timing,
      isCurrent: () => current === 'b',
    })!;
    b.greetingSettled('ended');

    a.finish();
    expect(state.waitingAfterGreeting).toBe(true);
    vi.advanceTimersByTime(SLOW_CONNECT_AFTER_MS);
    expect(state.slowConnect).toBe(true);

    b.finish();
    expect(state.waitingAfterGreeting).toBe(false);
    expect(state.slowConnect).toBe(false);
  });

  it('is off without timing or a microphone', () => {
    const state = connectingState();
    expect(createAdaptiveStart(state, { microphone: true, greetingTiming: null, isCurrent: () => true })).toBeNull();
    expect(createAdaptiveStart(state, { microphone: false, greetingTiming: timing, isCurrent: () => true })).toBeNull();
  });
});
