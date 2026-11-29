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

const AR = {
  conversation: {
    label: 'هذه المحادثة فقط',
    description: 'مؤقتة: تُحذف هذه المعلومة مع هذه المحادثة.',
  },
  global: {
    label: 'محفوظة في كل المحادثات',
    description: 'دائمة: هذه المعلومة متاحة في كل المحادثات.',
  },
};

/**
 * Map the server's `scope` field to badge copy. Anything other than the exact
 * `conversation` value is treated as permanent so a missing field never
 * promises a fact will be deleted with the chat.
 */
export function scopeBadge(scope: string | null | undefined, arabic = false): ScopeBadgeCopy {
  const kind: MemoryScope = scope === 'conversation' ? 'conversation' : 'global';
  const words = arabic ? AR : EN;
  return { scope: kind, ...words[kind] };
}
