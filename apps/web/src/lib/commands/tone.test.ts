import { describe, expect, it } from 'vitest';
import { createCommandStore, initialCommandState, normalizeCommandResult } from './commandStore';
import { parseToneOffer, sectorLabel, toneLabel, toneRequestId, toneSpoken } from './tone';

const OFFER = {
  enabled: true,
  groups: [
    { sector: 'neutral', tones: ['serious'] },
    { sector: 'anger', tones: ['critical'] },
  ],
};

describe('the tone offer comes from the server and is validated', () => {
  it('accepts the server shape', () => {
    expect(parseToneOffer(OFFER)).toEqual(OFFER);
    expect(parseToneOffer({ enabled: false, groups: [] })).toEqual({ enabled: false, groups: [] });
  });

  it('rejects anything malformed, so the control stays hidden', () => {
    expect(parseToneOffer(null)).toBeNull();
    expect(parseToneOffer({ enabled: 'yes', groups: [] })).toBeNull();
    expect(parseToneOffer({ enabled: true, groups: [{ sector: 'happy', tones: [1] }] })).toBeNull();
  });
});

describe('tone copy matches the voice command', () => {
  it('speaks the same sentences as the server', () => {
    expect(toneSpoken('critical', true)).toBe('Okay, critical from my next reply.');
    expect(toneSpoken('critical', false)).toBe("I'm already critical.");
    expect(toneSpoken(null, true)).toBe('Back to my usual self from my next reply.');
    expect(toneSpoken(null, false)).toBe("I'm already my usual self.");
  });

  it('labels wheel words, explaining the less obvious ones', () => {
    expect(toneLabel('joyful')).toBe('Joyful');
    expect(toneLabel('intimate')).toBe('Intimate (warm)');
    expect(sectorLabel('anger')).toBe('Anger');
    expect(toneRequestId(null, 3)).toBe('tone:3:self');
    expect(toneRequestId('serious', 3)).toBe('tone:3:serious');
  });
});

describe('a settings refresh without a tone clears a tone shown from before', () => {
  it('treats a full snapshot without tone as no tone, and leaves the tone alone for a partial update', () => {
    const state = initialCommandState();
    const store = createCommandStore(state);
    store.hydrate({ ...state.settings, tone: 'critical', revision: 1 });
    expect(state.settings.tone).toBe('critical');
    store.hydrate({ captions_visible: false });
    expect(state.settings.tone).toBe('critical');
    const cleared: Partial<typeof state.settings> = { ...state.settings, revision: 2 };
    delete cleared.tone;
    store.hydrate(cleared);
    expect(state.settings.tone).toBeUndefined();
  });
});

describe('the command store applies a tone result', () => {
  it('accepts SetTone with its authoritative settings and keeps the tone', () => {
    const state = initialCommandState();
    const store = createCommandStore(state);
    const applied = store.apply({
      request_id: 'tone:0:critical',
      kind: 'executed',
      action: 'SetTone',
      settings: { ...state.settings, tone: 'critical', revision: 1 },
      navigation: null,
      theme: null,
      changed: true,
      spoken: 'Okay, critical from my next reply.',
      detail: null,
    });
    expect(applied).toBe(true);
    expect(state.settings.tone).toBe('critical');
  });

  it('rejects a worker SetTone result that has no settings snapshot', () => {
    const raw = {
      request_id: 'tone:0:critical',
      kind: 'executed',
      action: 'SetTone',
      settings: null,
      navigation: null,
      theme: null,
      changed: true,
      spoken: 'Okay, critical from my next reply.',
      detail: null,
    };
    expect(normalizeCommandResult(raw)).toBeNull();
    expect(
      normalizeCommandResult({ ...raw, settings: { ...initialCommandState().settings, tone: 'critical' } }),
    ).not.toBeNull();
    expect(normalizeCommandResult({ ...raw, settings: { ...initialCommandState().settings, tone: 7 } })).toBeNull();
  });
});
