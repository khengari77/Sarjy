/**
 * Voice/orb vocabulary and copy: phases, overlays, actions, their labels and
 * accessible text. Kept apart from the derivation so the state machine and the
 * strings stay inside the file-length budget.
 */

export type VoicePhase = 'idle' | 'connecting' | 'listening' | 'thinking' | 'speaking' | 'disconnected';

export type OrbOverlay = 'none' | 'memory_work' | 'confirming' | 'muted' | 'error';

export type OrbAction = 'start' | 'cancel' | 'mute' | 'unmute' | 'interrupt' | 'end' | 'retry' | 'reconnect';

export interface LocalizedText {
  en: string;
}

export const PHASE_LABELS: Record<VoicePhase, LocalizedText> = {
  idle: { en: 'Ready' },
  connecting: { en: 'Connecting…' },
  listening: { en: 'Listening…' },
  thinking: { en: 'Thinking…' },
  speaking: { en: 'Speaking…' },
  disconnected: { en: 'Offline' },
};

/** Spoken/announced while the transport is reconnecting during a live call. */
export const RECONNECTING_LABEL: LocalizedText = { en: 'Reconnecting…' };

export const OVERLAY_LABELS: Partial<Record<OrbOverlay, LocalizedText>> = {
  memory_work: { en: 'Checking memory…' },
  confirming: { en: 'Confirmation needed' },
  muted: { en: 'Microphone muted' },
  error: { en: 'Something went wrong' },
};

export const OVERLAY_ARIA: Partial<Record<OrbOverlay, LocalizedText>> = {
  memory_work: { en: 'Checking memory.' },
  confirming: { en: 'Confirmation needed before continuing.' },
  muted: { en: 'Microphone muted.' },
};

/** Phase description only; the offered action is appended from the resolved set. */
export const PHASE_ARIA: Record<VoicePhase | 'error', LocalizedText> = {
  idle: { en: '' },
  connecting: { en: 'Connecting.' },
  listening: { en: 'Listening.' },
  thinking: { en: 'Thinking.' },
  speaking: { en: 'Speaking.' },
  disconnected: { en: 'Offline.' },
  error: { en: 'Something went wrong.' },
};

export const ACTION_ARIA: Record<OrbAction, LocalizedText> = {
  start: { en: 'Start voice conversation' },
  cancel: { en: 'Cancel connection' },
  mute: { en: 'Mute microphone' },
  unmute: { en: 'Unmute microphone' },
  interrupt: { en: 'Interrupt Sarjy' },
  end: { en: 'End conversation' },
  retry: { en: 'Retry connection' },
  reconnect: { en: 'Reconnect' },
};

export const ACTIONS_BY_PHASE: Record<VoicePhase | 'error', OrbAction[]> = {
  idle: ['start'],
  connecting: ['cancel'],
  listening: ['mute', 'end'],
  thinking: ['interrupt', 'end'],
  speaking: ['interrupt', 'end'],
  disconnected: ['reconnect'],
  error: ['retry'],
};

/**
 * The single action the accessible name advertises. It is always drawn from
 * `enabledActions`, so the name cannot offer something the state disallows
 * (the muted regression: "… Mute microphone" while `mute` was removed).
 */
export function advertisedAction(actions: readonly OrbAction[]): OrbAction | null {
  const priority: readonly OrbAction[] = ['unmute', 'mute', 'interrupt', 'cancel', 'retry', 'reconnect', 'start'];
  return priority.find((action) => actions.includes(action)) ?? null;
}

export function joinAria(parts: LocalizedText[]): LocalizedText {
  return {
    en: parts.map((part) => part.en).join(' '),
  };
}
