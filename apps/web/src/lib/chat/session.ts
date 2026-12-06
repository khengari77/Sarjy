import {
  request,
  type Conversation,
  type SessionConfig,
  type SettingsActionResult,
  type StartVoice,
  type Turn,
  type UserSettings,
  type VoiceOption,
} from '../api';
import type { MemoryChangeKind, MemoryMode } from '../commands/commandStore';
import { errorCode } from '../voice/errors';

export type ToolCall = { id: string; name: string; result: unknown };

export function mergeVoices(current: VoiceOption[], incoming: VoiceOption[]): VoiceOption[] {
  return [...new Map([...current, ...incoming].map((voice) => [voice.id, voice])).values()];
}

export async function createConversation(): Promise<Conversation> {
  return request<Conversation>('conversations', {});
}

/**
 * Delete one chat. A missing conversation is already deleted, and a live call
 * is a distinct, retryable refusal; everything else is a generic failure.
 */
export async function deleteConversation(id: string): Promise<void> {
  try {
    await request<null>(`conversations/${encodeURIComponent(id)}`, undefined, 'DELETE', { emptyBody: null });
  } catch (error) {
    const code = errorCode(error);
    if (code === 'HTTP_404' || code === 'CONVERSATION_NOT_FOUND') return;
    if (code === 'HTTP_409' || code === 'CONVERSATION_ACTIVE') throw new Error('CONVERSATION_ACTIVE');
    throw new Error('CONVERSATION_DELETE_FAILED');
  }
}

/** Rename one chat (#42). The server trims the title and answers with the stored chat. */
export async function renameConversation(id: string, title: string): Promise<Conversation> {
  return request<Conversation>(`conversations/${encodeURIComponent(id)}/title`, { title }, 'PUT');
}

export async function fetchConversation(id: string): Promise<{ turns: Turn[]; toolCalls: ToolCall[] }> {
  const [turns, toolCalls] = await Promise.all([
    request<Turn[]>('conversations/' + id + '/turns'),
    request<ToolCall[]>('conversations/' + id + '/tool-calls'),
  ]);
  return { turns, toolCalls };
}

export async function fetchSettings(): Promise<UserSettings> {
  return request<UserSettings>('settings');
}

export async function startVoiceSession(
  conversationId: string,
  language: 'ar' | 'en',
  browserGreeting = false,
): Promise<SessionConfig> {
  // Never send a voice id here: the server owns resolution (saved -> default) and
  // the saved voice's language. An explicit per-call override needs a distinct
  // user intent and must not be inferred from whatever the picker happens to show.
  const body = {
    conversation_id: conversationId,
    language,
    response_preference: 'automatic',
    // The browser plays the clip when it has a player; otherwise the worker speaks.
    intro_delivery: browserGreeting ? 'browser' : 'worker',
  } satisfies StartVoice;
  return request<SessionConfig>('voice/sessions', body);
}

/** Mark the full introduction seen. Idempotent; a failure only means it replays. */
export async function markIntroComplete(sessionId: string): Promise<void> {
  await request<null>(`voice/sessions/${encodeURIComponent(sessionId)}/intro-complete`, {}, undefined, {
    emptyBody: null,
  });
}

/** Adaptive greeting: one call's browser start timings, for tuning (the API logs them; nothing is stored). */
export interface StartTimingReport {
  timings: Record<string, number>;
  greeting_kind: 'full' | 'short' | 'none';
  source: 'history' | 'probe' | 'fixed';
}

export async function sendStartTiming(sessionId: string, report: StartTimingReport): Promise<void> {
  await request<null>(`voice/sessions/${encodeURIComponent(sessionId)}/start-timing`, report, undefined, {
    emptyBody: null,
  });
}

/**
 * Persist the voice preference owner-side. No conversation is created: a fresh
 * browser must be able to save a preference before its first call.
 */
export async function saveVoiceSelection(voiceId: string, expectedRevision: number): Promise<UserSettings> {
  // Stable id for this exact intent: if the response is lost, retrying the same
  // selection at the same revision replays the committed outcome instead of 409.
  // An empty id is the explicit clear that restores the server default.
  const requestId = `voice:${expectedRevision}:${voiceId || 'default'}`;
  const result = await request<SettingsActionResult>('settings/actions', {
    request_id: requestId,
    expected_revision: expectedRevision,
    action: { kind: 'SelectApprovedVoice', voice_id: voiceId || null },
  });
  return result.settings;
}

/** Persist the captions preference owner-side; the server snapshot is authoritative. */
export async function saveCaptionSelection(visible: boolean, expectedRevision: number): Promise<SettingsActionResult> {
  const requestId = `captions:${expectedRevision}:${visible ? 'on' : 'off'}`;
  return request<SettingsActionResult>('settings/actions', {
    request_id: requestId,
    expected_revision: expectedRevision,
    action: { kind: 'SetCaptionsVisible', visible },
  });
}

/** Persist the memory capture mode owner-side; the server snapshot is authoritative. */
export async function saveMemoryMode(mode: MemoryMode, expectedRevision: number): Promise<SettingsActionResult> {
  const requestId = `memory:${expectedRevision}:${mode}`;
  return request<SettingsActionResult>('settings/actions', {
    request_id: requestId,
    expected_revision: expectedRevision,
    action: { kind: 'SetMemoryMode', mode },
  });
}

/**
 * Persist the speaking-speed preference owner-side. The worker reads it from
 * the frozen turn snapshot, so a change applies to the next turn (#136).
 */
export async function saveSpeakingSpeed(speed: number, expectedRevision: number): Promise<SettingsActionResult> {
  const requestId = `speed:${expectedRevision}:${speed.toFixed(1)}`;
  return request<SettingsActionResult>('settings/actions', {
    request_id: requestId,
    expected_revision: expectedRevision,
    action: { kind: 'SetSpeakingSpeed', speed },
  });
}

export interface ChangeUndoResult {
  id: string;
  kind: MemoryChangeKind;
  label: string;
  undoable: boolean;
  memory_id: string | null;
  changed: boolean;
}

/** Undo one auto-saved memory change; the server owns whether it still applies. A 204 is success. */
export async function undoChange(id: string): Promise<ChangeUndoResult> {
  return request<ChangeUndoResult>(`changes/${encodeURIComponent(id)}/undo`, {}, undefined, {
    emptyBody: { changed: true },
  });
}

export async function endVoiceSession(session: SessionConfig | null): Promise<void> {
  if (session) await request('voice/sessions/' + session.id + '/end', {});
}
