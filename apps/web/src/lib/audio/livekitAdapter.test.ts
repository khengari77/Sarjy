import { describe, expect, it } from 'vitest';
import { friendlyVoiceError, phaseFromAgentState, phaseFromTransportStatus } from './livekitAdapter';

describe('transport status mapping', () => {
  it('maps connection lifecycle to stable phases', () => {
    expect(phaseFromTransportStatus('connecting')).toBe('connecting');
    expect(phaseFromTransportStatus('reconnecting')).toBe('connecting');
    expect(phaseFromTransportStatus('starting')).toBe('connecting');
    expect(phaseFromTransportStatus('connected')).toBe('listening');
    expect(phaseFromTransportStatus('disconnected')).toBe('disconnected');
    expect(phaseFromTransportStatus('idle')).toBe('idle');
  });

  it('ignores unknown SDK strings instead of painting the orb', () => {
    expect(phaseFromTransportStatus('some-future-event')).toBeNull();
  });
});

describe('agent state mapping', () => {
  it('maps agent phases', () => {
    expect(phaseFromAgentState('listening')).toBe('listening');
    expect(phaseFromAgentState('thinking')).toBe('thinking');
    expect(phaseFromAgentState('speaking')).toBe('speaking');
    expect(phaseFromAgentState('initializing')).toBe('connecting');
  });

  it('treats agent idle as ready for the next user turn', () => {
    expect(phaseFromAgentState('idle')).toBe('listening');
    expect(phaseFromAgentState(undefined)).toBeNull();
  });
});

describe('error handling', () => {
  it('gives plain-language messages without provider details', () => {
    expect(friendlyVoiceError('MICROPHONE_UNAVAILABLE')).toMatch(/microphone/i);
    expect(friendlyVoiceError('UNKNOWN_CODE')).toMatch(/Something went wrong/);
    expect(friendlyVoiceError('UNKNOWN_CODE')).not.toMatch(/UNKNOWN_CODE/);
    expect(friendlyVoiceError('toString')).toMatch(/Something went wrong/);
  });
});

describe('microphone permission copy', () => {
  it('gives retry instructions', () => {
    for (const code of ['MICROPHONE_PERMISSION_DENIED', 'MICROPHONE_NOT_FOUND']) {
      const en = friendlyVoiceError(code);
      expect(en).toMatch(/retry|Retry/);
    }
  });
});
