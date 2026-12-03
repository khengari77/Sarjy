import { expect, it } from 'vitest';
import { scopeBadge } from './scope';

it('labels a conversation fact as this chat only', () => {
  expect(scopeBadge('conversation')).toEqual({
    scope: 'conversation',
    label: 'This chat only',
    description: 'Temporary: this fact is deleted with this chat.',
  });
});

it('labels a global fact as kept across chats', () => {
  expect(scopeBadge('global')).toMatchObject({ scope: 'global', label: 'Kept across chats' });
});

it('never promises deletion for a missing or unknown scope', () => {
  expect(scopeBadge(undefined).scope).toBe('global');
  expect(scopeBadge(null).scope).toBe('global');
  expect(scopeBadge('other').label).toBe('Kept across chats');
});
