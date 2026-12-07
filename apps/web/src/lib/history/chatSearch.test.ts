import { describe, expect, it } from 'vitest';
import { headerTitle } from './chatSearch';

describe('headerTitle', () => {
  const chats = [
    { id: 'a', title: '  Trip to Paris ', revision: 1 },
    { id: 'b', title: 'New conversation', revision: 1 },
    { id: 'c', title: '', revision: 1 },
  ];

  it('names the open chat by its trimmed title', () => {
    expect(headerTitle(chats, 'a')).toBe('Trip to Paris');
  });

  it('reads "New chat" for the placeholder, an empty title, an unknown id and no chat', () => {
    expect(headerTitle(chats, 'b')).toBe('New chat');
    expect(headerTitle(chats, 'c')).toBe('New chat');
    expect(headerTitle(chats, 'zz')).toBe('New chat');
    expect(headerTitle(chats, null)).toBe('New chat');
  });
});
