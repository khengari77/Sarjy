import type { VoiceOption } from '../api';

/**
 * UI status for voice selection. "Active" means the worker confirmed it switched to that voice during this call
 * (#112); a voice chosen mid-call is "switching" until then, and never claimed as active before the confirmation.
 */
export type VoiceStatus = 'default' | 'selected' | 'selected-for-call' | 'switching' | 'confirmed-active';

export interface VoiceStatusInput {
  /** The saved choice: the voice Sarjy speaks in from its next reply, in a call or the next one. */
  selected: VoiceOption | null;
  /** Voice sent to the worker for the running call, not yet acknowledged. */
  session: VoiceOption | null;
  /** Voice the worker confirmed it switched to during this call; null until it does. */
  confirmed: VoiceOption | null;
  live: boolean;
}

export function selectedVoiceOption(voices: VoiceOption[], voiceId: string): VoiceOption | null {
  return (
    voices.find((entry) => entry.id === voiceId) ?? (voiceId ? { id: voiceId, name: voiceId, languages: [] } : null)
  );
}

export function voiceStatus({ selected, session, confirmed, live }: VoiceStatusInput): VoiceStatus {
  if (live) {
    const speaking = confirmed ?? session;
    // A different voice was chosen during the call: it takes over at Sarjy's next reply.
    if (selected && speaking && selected.id !== speaking.id) return 'switching';
    if (confirmed) return 'confirmed-active';
    if (session) return 'selected-for-call';
  }
  return selected ? 'selected' : 'default';
}

export function voiceStatusText(input: VoiceStatusInput): string {
  const status = voiceStatus(input);
  const voice =
    status === 'selected-for-call' ? input.session : status === 'confirmed-active' ? input.confirmed : input.selected;
  const name = voice?.name || voice?.id || '';
  switch (status) {
    case 'confirmed-active':
      return `Active voice: ${name}`;
    case 'selected-for-call':
      return `Voice for this call: ${name}`;
    case 'switching':
      return `Switching to ${name} at Sarjy's next reply.`;
    case 'selected':
      return `Selected voice: ${name}`;
    case 'default':
      return 'The server-approved default voice is used.';
  }
}
