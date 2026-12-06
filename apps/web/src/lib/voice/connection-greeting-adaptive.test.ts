import { afterEach, describe, expect, it, vi } from 'vitest';
import { deferred, harness, short } from './greetingHarness';
import { SLOW_CONNECT_AFTER_MS } from './sessionAttempt';
import { holdDelayMs } from './greetingSchedule';

const mocks = vi.hoisted(() => ({
  start: vi.fn(),
  mark: vi.fn(async () => {}),
  end: vi.fn(async () => {}),
  timing: vi.fn(async () => {}),
  greetingTiming: vi.fn(),
  record: vi.fn(),
}));

vi.mock('../chat/session', () => ({
  startVoiceSession: mocks.start,
  markIntroComplete: mocks.mark,
  endVoiceSession: mocks.end,
  sendStartTiming: mocks.timing,
}));
vi.mock('./connectProbe', () => ({ greetingTiming: mocks.greetingTiming }));
vi.mock('./connectHistory', () => ({ recordConnect: mocks.record }));

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe('adaptive greeting during a call start', () => {
  it('off: the fixed rule, no history, no report, no waiting label', async () => {
    vi.useFakeTimers();
    mocks.greetingTiming.mockReturnValue(null);
    mocks.start.mockResolvedValueOnce(short);
    const { state, runtime, player, connection } = harness();
    const gate = deferred();
    runtime.connectGate = gate.promise;
    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(1500);
    expect(player.play).toHaveBeenCalledTimes(1);
    player.finish('ended');
    await vi.advanceTimersByTimeAsync(SLOW_CONNECT_AFTER_MS + 100);
    expect(state.waitingAfterGreeting).toBe(false);
    expect(state.slowConnect).toBe(false);
    gate.resolve();
    await connecting;
    expect(mocks.record).not.toHaveBeenCalled();
    expect(mocks.timing).not.toHaveBeenCalled();
  });

  it('on: waits longer, labels the wait after the clip, then records and reports the start', async () => {
    vi.useFakeTimers();
    mocks.greetingTiming.mockReturnValue({ expectedMs: 7000, source: 'history', probeRttMs: 180 });
    mocks.start.mockResolvedValueOnce(short);
    const { state, runtime, player, connection } = harness();
    const gate = deferred();
    runtime.connectGate = gate.promise;
    const connecting = connection.connect(true);

    await vi.advanceTimersByTimeAsync(1500);
    expect(player.play).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(holdDelayMs(7000, 'short') - 1500);
    expect(player.play).toHaveBeenCalledTimes(1);

    // The network is slower still: the clip ends before Sarjy is ready.
    player.finish('ended');
    await vi.advanceTimersByTimeAsync(0);
    expect(state.waitingAfterGreeting).toBe(true);
    await vi.advanceTimersByTimeAsync(SLOW_CONNECT_AFTER_MS);
    expect(state.slowConnect).toBe(true);

    gate.resolve();
    await connecting;
    expect(state.waitingAfterGreeting).toBe(false);
    expect(state.slowConnect).toBe(false);
    expect(mocks.record).toHaveBeenCalledTimes(1);
    expect(mocks.record.mock.calls[0][0]).toBeGreaterThanOrEqual(holdDelayMs(7000, 'short') + SLOW_CONNECT_AFTER_MS);
    expect(mocks.timing).toHaveBeenCalledWith(
      short.id,
      expect.objectContaining({
        greeting_kind: 'short',
        source: 'history',
        timings: expect.objectContaining({
          estimate_ms: 7000,
          probe_rtt_ms: 180,
          greeting_started_ms: expect.any(Number),
        }),
      }),
    );
  });

  it('on: cancelling after the clip ended leaves no label behind, now or later', async () => {
    vi.useFakeTimers();
    mocks.greetingTiming.mockReturnValue({ expectedMs: 7000, source: 'history', probeRttMs: 180 });
    mocks.start.mockResolvedValueOnce(short);
    const { state, runtime, player, connection } = harness();
    const gate = deferred();
    runtime.connectGate = gate.promise;
    const connecting = connection.connect(true).catch(() => undefined);
    await vi.advanceTimersByTimeAsync(holdDelayMs(7000, 'short'));
    player.finish('ended');
    await vi.advanceTimersByTimeAsync(0);
    expect(state.waitingAfterGreeting).toBe(true);

    await connection.cancelConnect();
    expect(state.waitingAfterGreeting).toBe(false);
    gate.resolve();
    await connecting;
    await vi.advanceTimersByTimeAsync(SLOW_CONNECT_AFTER_MS + 100);
    expect(state.waitingAfterGreeting).toBe(false);
    expect(state.slowConnect).toBe(false);
    expect(mocks.record).not.toHaveBeenCalled();
  });
});
