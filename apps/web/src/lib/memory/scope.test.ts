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

it('provides Arabic labels for both scopes', () => {
  expect(scopeBadge('conversation', true)).toMatchObject({
    label: 'هذه المحادثة فقط',
    scope: 'conversation',
  });
  expect(scopeBadge('global', true)).toMatchObject({ label: 'محفوظة في كل المحادثات' });
});

it('never promises deletion for a missing or unknown scope', () => {
  expect(scopeBadge(undefined).scope).toBe('global');
  expect(scopeBadge(null, true).scope).toBe('global');
  expect(scopeBadge('other').label).toBe('Kept across chats');
});
