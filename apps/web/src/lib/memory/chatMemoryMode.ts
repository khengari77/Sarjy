import { request } from '../api';
import { errorCode } from '../voice/errors';

/** Same values as the server's `MemoryMode` contract. */
export type MemoryMode = 'off' | 'ask' | 'auto';
/** The segmented control adds one pseudo-mode: clear the per-chat override. */
export type ChatMemoryChoice = MemoryMode | 'default';

/** The parts of a conversation the per-chat mode control needs. */
export interface ChatMemoryState {
  /** `null` means "follow the account default". */
  memory_mode: MemoryMode | null;
  /** What actually happens in this chat right now. */
  effective_memory_mode: MemoryMode;
}

interface ConversationMemoryPayload {
  id?: string;
  memory_mode?: string | null;
  effective_memory_mode?: string | null;
}

interface Copy {
  title: string;
  follow: string;
  followName: string;
  followHint: string;
  loadFailed: string;
  saveFailed: string;
  sessionExpired: string;
  saving: string;
  current: string;
  modes: Record<MemoryMode, { label: string; description: string }>;
  thisChat: string;
  defaultScope: string;
}

const EN: Copy = {
  title: 'Memory in this chat',
  // Short on screen so the four choices fit one row on a phone; the full phrase stays the accessible name.
  follow: 'Default',
  followName: 'Follow my default',
  followHint: 'Use your default from Settings (all chats).',
  loadFailed: 'The memory mode for this chat could not be loaded. Pick a mode below to set it.',
  saveFailed: "Couldn't change the memory mode for this chat. Nothing changed; try again.",
  sessionExpired: 'Your session expired. Sign in again, then retry.',
  saving: 'Saving…',
  current: 'Right now: ',
  modes: {
    off: {
      label: 'Off',
      description: 'Nothing new is saved to your memory. Sarjy still keeps facts from this chat until you delete it.',
    },
    ask: { label: 'Ask first', description: 'Sarjy suggests a fact and saves it only after you approve it.' },
    auto: { label: 'Automatic', description: 'New facts are saved without asking.' },
  },
  thisChat: 'this chat only',
  defaultScope: 'account default (all chats)',
};

function copy(): Copy {
  return EN;
}

function asMode(value: unknown): MemoryMode | null {
  return value === 'off' || value === 'ask' || value === 'auto' ? value : null;
}

/** Normalises a conversation payload; an unknown stored mode fails closed to "off" like the server. */
export function normalizeChatMemory(payload: ConversationMemoryPayload | null | undefined): ChatMemoryState {
  const override = asMode(payload?.memory_mode);
  const effective = asMode(payload?.effective_memory_mode) ?? override ?? 'auto';
  return { memory_mode: override, effective_memory_mode: effective };
}

export function modeLabel(mode: MemoryMode): string {
  return copy().modes[mode].label;
}

export function modeDescription(mode: MemoryMode): string {
  return copy().modes[mode].description;
}

export function chatMemoryCopy() {
  return copy();
}

/** Which segmented option is selected. */
export function choiceFor(state: ChatMemoryState): ChatMemoryChoice {
  return state.memory_mode ?? 'default';
}

/** True while the chat follows the account default instead of an override. */
export function followsDefault(state: ChatMemoryState): boolean {
  return state.memory_mode === null;
}

/**
 * "Automatic — this chat only." or "Ask first — account default (all chats)."
 * The mode is shown even when the chat follows the default, because the default
 * can change in Settings without the chat being touched.
 */
export function effectiveModeText(state: ChatMemoryState): string {
  const words = copy();
  const scope = followsDefault(state) ? words.defaultScope : words.thisChat;
  return `${modeLabel(state.effective_memory_mode)} — ${scope}`;
}

/** Calm failure copy for loading or saving the per-chat mode. */
export function chatMemoryFailureText(error: unknown): string {
  const words = copy();
  const code = errorCode(error);
  if (code === 'WEB_AUTH_REQUIRED' || code === 'ACCOUNT_SESSION_REQUIRED' || code === 'HTTP_401') {
    return words.sessionExpired;
  }
  return words.saveFailed;
}

/** The conversation list carries the mode; find this chat's payload. */
export async function loadChatMemory(conversationId: string): Promise<ChatMemoryState | null> {
  const conversations = await request<ConversationMemoryPayload[]>('conversations');
  const found = conversations.find((conversation) => conversation.id === conversationId);
  return found ? normalizeChatMemory(found) : null;
}

/**
 * `default` clears the override (`mode: null`); a concrete mode sets it for
 * this chat only. The account default is changed only in Settings.
 */
export async function saveChatMemory(conversationId: string, choice: ChatMemoryChoice): Promise<ChatMemoryState> {
  const mode = choice === 'default' ? null : choice;
  const payload = await request<ConversationMemoryPayload>(
    `conversations/${encodeURIComponent(conversationId)}/memory-mode`,
    { mode },
    'PUT',
  );
  return normalizeChatMemory(payload);
}
