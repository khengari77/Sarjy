/** A memory list item's lifetime: `conversation` dies with its chat, `global` follows the person. */
export type MemoryScope = 'conversation' | 'global';

export interface ScopeBadgeCopy {
  scope: MemoryScope;
  label: string;
  description: string;
}

const EN = {
  conversation: {
    label: 'This chat only',
    description: 'Temporary: this fact is deleted with this chat.',
  },
  global: {
    label: 'Kept across chats',
    description: 'Permanent: this fact is available in every chat.',
  },
};

/**
 * Map the server's `scope` field to badge copy. Anything other than the exact
 * `conversation` value is treated as permanent so a missing field never
 * promises a fact will be deleted with the chat.
 */
export function scopeBadge(scope: string | null | undefined): ScopeBadgeCopy {
  const kind: MemoryScope = scope === 'conversation' ? 'conversation' : 'global';
  return { scope: kind, ...EN[kind] };
}
