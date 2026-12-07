import { describe, expect, it } from 'vitest';
import { friendlyVoiceError } from '../audio/livekitAdapter';
import { wordsFor } from './words';

describe('audio playback copy has one source of truth', () => {
  it('uses the friendly error copy', () => {
    expect(wordsFor().audioBlocked).toBe(friendlyVoiceError('AUDIO_PLAYBACK_BLOCKED'));
  });
});
