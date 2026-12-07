import { describe, expect, it } from 'vitest';
import { voiceStatus, voiceStatusText } from './voice-state';

const voice = (id: string, name: string) => ({ id, name, languages: [] });

describe('voice status labels', () => {
  it('describes the server default when nothing is selected', () => {
    const state = { selected: null, session: null, confirmed: null, live: false };
    expect(voiceStatus(state)).toBe('default');
    expect(voiceStatusText(state)).toContain('default voice');
  });

  it('names the saved voice outside a call', () => {
    const state = { selected: voice('a', 'Alpha'), session: null, confirmed: null, live: false };
    expect(voiceStatusText(state)).toBe('Selected voice: Alpha');
  });

  it('states which voice a live call is using without claiming a confirmation', () => {
    const state = { selected: voice('b', 'Beta'), session: voice('b', 'Beta'), confirmed: null, live: true };
    expect(voiceStatus(state)).toBe('selected-for-call');
    expect(voiceStatusText(state)).toBe('Voice for this call: Beta');
  });

  it('a voice chosen during a call is switching, not active, until the worker confirms it (#112)', () => {
    const state = { selected: voice('a', 'Alpha'), session: voice('b', 'Beta'), confirmed: null, live: true };
    expect(voiceStatus(state)).toBe('switching');
    expect(voiceStatusText(state)).toBe("Switching to Alpha at Sarjy's next reply.");
    expect(voiceStatusText(state)).not.toContain('Active voice');
  });

  it('only says Active for a worker-confirmed voice', () => {
    const state = {
      selected: voice('a', 'Alpha'),
      session: voice('b', 'Beta'),
      confirmed: voice('a', 'Alpha'),
      live: true,
    };
    expect(voiceStatus(state)).toBe('confirmed-active');
    expect(voiceStatusText(state)).toBe('Active voice: Alpha');
  });

  it('a newer choice after a confirmed switch is switching again', () => {
    const state = {
      selected: voice('c', 'Gamma'),
      session: voice('b', 'Beta'),
      confirmed: voice('a', 'Alpha'),
      live: true,
    };
    expect(voiceStatusText(state)).toBe("Switching to Gamma at Sarjy's next reply.");
  });
});
