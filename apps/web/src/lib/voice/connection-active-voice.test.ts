import { describe, expect, it, vi } from 'vitest';
import type { ConnectionDeps } from './connection';
import { initialVoiceState } from './connection';
import { handleVoiceEvent } from './connectionEvents';
import { resetCallState } from './connectionState';

describe('live voice switch confirmation (#112)', () => {
  it("records the worker's active voice and forgets it when the call ends", () => {
    const state = initialVoiceState();
    const deps = { resyncSettings: vi.fn() } as unknown as ConnectionDeps;

    handleVoiceEvent(
      state,
      deps,
      { type: 'active-voice', voiceId: 'aura-2-zeus-en', epoch: 1 },
      () => false,
      () => {},
    );
    expect(state.activeVoiceId).toBe('aura-2-zeus-en');
    expect(deps.resyncSettings).not.toHaveBeenCalled();

    resetCallState(state);
    expect(state.activeVoiceId).toBe('');
  });
});
