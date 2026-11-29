import { afterEach, describe, expect, it, vi } from 'vitest';
import type { SessionConfig } from '../api';
import type { VoiceRuntime } from '../audio/voice-runtime';
import { createVoiceConnection, initialVoiceState } from './connection';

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

const config: SessionConfig = {
  id: 'sess-1',
  url: 'ws://fake.invalid',
  token: 'token',
  expires_at: new Date(Date.now() + 60000).toISOString(),
  voice: { id: 'voice-1', name: 'Voice', languages: [] },
  voice_language: 'en',
  voice_source: 'default',
};

function runtime() {
  return {
    connect: async () => {},
    startMicrophone: async () => {},
    disconnect: async () => {},
    cancelConnect: async () => {},
    subscribe: () => () => {},
  } as unknown as VoiceRuntime;
}

function meters() {
  return {
    startMicMeter: vi.fn(),
    stopMicMeter: vi.fn(),
    startOutputMeter: vi.fn(),
    stopOutputMeter: vi.fn(),
    setupMeters: vi.fn(),
    teardownMeters: vi.fn(),
  };
}

function deferredValue<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function setup(ensureConversation: () => Promise<string>, getUserMedia: () => Promise<unknown>) {
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } });
  const state = initialVoiceState();
  const connection = createVoiceConnection(state, {
    ensureConversation,
    getConversationId: () => null,
    refresh: async () => {},
    getRuntime: runtime,
    getLanguage: () => 'en',
    getVoice: () => ({ id: 'v1', name: 'Voice' }),
    applyCommand: () => {},
    resyncSettings: () => {},
    meters: meters(),
  });
  return { state, connection };
}

afterEach(() => {
  vi.useRealTimers();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe('parallel startup', () => {
  it('requests the microphone without waiting for the conversation, then starts one session', async () => {
    vi.useFakeTimers();
    mocks.start.mockResolvedValue(config);
    const conversation = deferredValue<string>();
    const mic = deferredValue<unknown>();
    const micCall = vi.fn(() => mic.promise);
    const { connection } = setup(() => conversation.promise, micCall);

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(1);
    expect(micCall).toHaveBeenCalledOnce();
    expect(mocks.start).not.toHaveBeenCalled();

    conversation.resolve('c1');
    await vi.advanceTimersByTimeAsync(1);
    expect(mocks.start).not.toHaveBeenCalled();

    mic.resolve({ getTracks: () => [] });
    await vi.advanceTimersByTimeAsync(1);
    expect(mocks.start).toHaveBeenCalledOnce();
    expect(mocks.start).toHaveBeenCalledWith('c1', 'en', true);

    await connection.cancelConnect();
    await connecting;
  });

  it('a microphone denial consumes no session even when the conversation succeeds', async () => {
    vi.useFakeTimers();
    mocks.start.mockResolvedValue(config);
    const conversation = deferredValue<string>();
    const { state, connection } = setup(
      () => conversation.promise,
      async () => {
        throw Object.assign(new Error('denied'), { name: 'NotAllowedError' });
      },
    );

    const connecting = connection.connect(true);
    await vi.advanceTimersByTimeAsync(1);
    conversation.resolve('c1');
    await connecting;

    expect(mocks.start).not.toHaveBeenCalled();
    expect(state.voiceErrorCode).toBe('MICROPHONE_PERMISSION_DENIED');
  });
});
