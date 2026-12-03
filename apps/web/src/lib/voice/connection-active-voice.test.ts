import { describe, expect, it, vi } from 'vitest';
import type { ConnectionDeps } from './connection';
import { initialVoiceState } from './connection';
import { handleVoiceEvent } from './connectionEvents';
import { resetCallState } from './connectionState';

describe('live voice switch confirmation (#112)', () => {
  it("records the worker's active voice, reloads the saved choice, and forgets it when the call ends", () => {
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
    // A change made in another tab: this tab's picker must not keep saying it is switching to the old voice.
    expect(deps.resyncSettings).toHaveBeenCalledTimes(1);

    resetCallState(state);
    expect(state.activeVoiceId).toBe('');
  });
});
