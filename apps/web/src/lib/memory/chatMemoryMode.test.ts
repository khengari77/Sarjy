import { afterEach, expect, it, vi } from 'vitest';
import {
  chatMemoryFailureText,
  choiceFor,
  effectiveModeText,
  followsDefault,
  loadChatMemory,
  modeDescription,
  modeLabel,
  normalizeChatMemory,
  saveChatMemory,
} from './chatMemoryMode';

afterEach(() => vi.unstubAllGlobals());

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

it('treats a null memory_mode as following the account default', () => {
  const state = normalizeChatMemory({ memory_mode: null, effective_memory_mode: 'ask' });
  expect(state).toEqual({ memory_mode: null, effective_memory_mode: 'ask' });
  expect(followsDefault(state)).toBe(true);
  expect(choiceFor(state)).toBe('default');
  expect(effectiveModeText(state)).toBe('Ask first — account default (all chats)');
});

it('reports a per-chat override and its effective mode', () => {
  const state = normalizeChatMemory({ memory_mode: 'off', effective_memory_mode: 'off' });
  expect(followsDefault(state)).toBe(false);
  expect(choiceFor(state)).toBe('off');
  expect(effectiveModeText(state)).toBe('Off — this chat only');
  expect(modeLabel(state.effective_memory_mode)).toBe('Off');
  expect(modeDescription('off')).toBe(
    'Nothing new is saved to your memory. Sarjy still keeps facts from this chat until you delete it.',
  );
  expect(modeDescription('off', true)).toBe(
    'لا تُحفظ معلومات جديدة في ذاكرتك. يحتفظ سَرْجي بمعلومات هذه المحادثة حتى تحذفها.',
  );
});

it('falls back to the override when the effective mode is missing and fails closed on unknown modes', () => {
  expect(normalizeChatMemory({ memory_mode: 'auto' }).effective_memory_mode).toBe('auto');
  expect(normalizeChatMemory({ memory_mode: 'sometimes' })).toEqual({
    memory_mode: null,
    effective_memory_mode: 'auto',
  });
  expect(normalizeChatMemory(undefined).effective_memory_mode).toBe('auto');
});

it('keeps Arabic copy for the effective mode and the two scopes', () => {
  expect(effectiveModeText({ memory_mode: 'ask', effective_memory_mode: 'ask' }, true)).toBe(
    'اسأل أولًا — هذه المحادثة فقط',
  );
  expect(effectiveModeText({ memory_mode: null, effective_memory_mode: 'auto' }, true)).toBe(
    'تلقائي — افتراضي الحساب (كل المحادثات)',
  );
  expect(modeLabel('off', true)).toBe('إيقاف');
});

it('clears the override with a null mode and sets a per-chat mode with PUT', async () => {
  const fetch = vi.fn().mockResolvedValue(jsonResponse({ memory_mode: 'off', effective_memory_mode: 'off' }));
  vi.stubGlobal('fetch', fetch);

  const state = await saveChatMemory('c 1', 'off');
  const [url, init] = fetch.mock.calls[0] as [string, RequestInit];
  expect(url).toBe('/api/v1/conversations/c%201/memory-mode');
  expect(init.method).toBe('PUT');
  expect(init.headers).toEqual({ 'content-type': 'application/json' });
  expect(JSON.parse(String(init.body))).toEqual({ mode: 'off' });
  expect(state).toEqual({ memory_mode: 'off', effective_memory_mode: 'off' });

  fetch.mockResolvedValueOnce(jsonResponse({ memory_mode: null, effective_memory_mode: 'auto' }));
  const cleared = await saveChatMemory('c1', 'default');
  expect(JSON.parse(String((fetch.mock.calls[1][1] as RequestInit).body))).toEqual({ mode: null });
  expect(followsDefault(cleared)).toBe(true);
});

it('surfaces a calm save failure and a session-expiry line', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(new Response('{"detail":{"code":"WEB_AUTH_REQUIRED"}}', { status: 401 })),
  );
  let failure: unknown;
  try {
    await saveChatMemory('c1', 'auto');
  } catch (error) {
    failure = error;
  }
  expect(chatMemoryFailureText(failure)).toBe('Your session expired. Sign in again, then retry.');

  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 503 })));
  try {
    await saveChatMemory('c1', 'auto');
  } catch (error) {
    failure = error;
  }
  expect(chatMemoryFailureText(failure)).toBe(
    "Couldn't change the memory mode for this chat. Nothing changed; try again.",
  );
});

it('reads the mode from the conversation list and returns null when the chat is unknown', async () => {
  const fetch = vi.fn(() => jsonResponse([{ id: 'c1', memory_mode: 'ask', effective_memory_mode: 'ask' }]));
  vi.stubGlobal('fetch', fetch);
  await expect(loadChatMemory('c1')).resolves.toEqual({ memory_mode: 'ask', effective_memory_mode: 'ask' });
  await expect(loadChatMemory('missing')).resolves.toBeNull();
  expect(fetch).toHaveBeenCalledWith('/api/v1/conversations', expect.objectContaining({ method: 'GET' }));
});
