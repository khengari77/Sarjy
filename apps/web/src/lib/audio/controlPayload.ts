/** Room data-channel payloads are untrusted: parse them into typed events or drop them. */

import { normalizeCommandResult } from '../commands/commandStore';
import type { VoiceEventBody } from './voice-runtime';

const BUDGET_ERRORS = new Set(['DAILY_BUDGET_EXHAUSTED', 'BUDGET_SERVICE_UNAVAILABLE', 'USAGE_LIMIT_REACHED']);

type ControlEvent = VoiceEventBody;

function decode(text: Uint8Array): Record<string, unknown> | null {
  try {
    const value = JSON.parse(new TextDecoder().decode(text)) as unknown;
    return typeof value === 'object' && value !== null && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

export function controlEvent(topic: string | undefined, payload: Uint8Array): ControlEvent | null {
  if (topic === 'sarjy.command') {
    const data = decode(payload);
    if (data?.resync === true) return { type: 'resync' };
    // The worker switched the live voice (#112): a catalogue-shaped id only, never shown before it arrives.
    const active = data?.active_voice_id;
    if (typeof active === 'string')
      return /^[A-Za-z0-9_-]{1,100}$/.test(active) ? { type: 'active-voice', voiceId: active } : null;
    const command = normalizeCommandResult(data);
    return command ? { type: 'command', command } : null;
  }
  if (topic === 'sarjy.wordle') {
    // A signal only: the client refetches the authoritative board, so this
    // message can never carry (or leak) game state. confirm_guess carries only
    // the user's own spoken guess, which the client reads back for a yes.
    const data = decode(payload);
    const action = data?.action;
    if (action === 'confirm_guess') {
      const word = data?.word;
      return typeof word === 'string' && /^[A-Z]{5}$/.test(word) ? { type: 'wordle', action, word } : null;
    }
    return action === 'open' || action === 'refresh' || action === 'close' || action === 'confirm_reset'
      ? { type: 'wordle', action }
      : null;
  }
  if (topic !== 'sarjy.error') return null;
  const code = decode(payload)?.code;
  return typeof code === 'string' && BUDGET_ERRORS.has(code) ? { type: 'error', code } : null;
}
