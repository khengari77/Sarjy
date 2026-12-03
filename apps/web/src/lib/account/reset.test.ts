import { afterEach, expect, it, vi } from 'vitest';
import { RESET_CONFIRMATION, resetAccount } from './reset';

afterEach(() => vi.unstubAllGlobals());

it('posts the typed confirmation once and reports success as an empty message', async () => {
  const fetch = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
  vi.stubGlobal('fetch', fetch);

  await expect(resetAccount()).resolves.toBe('');

  expect(fetch).toHaveBeenCalledTimes(1);
  const [url, init] = fetch.mock.calls[0];
  expect(url).toBe('/api/v1/account/reset');
  expect(init.method).toBe('POST');
  expect(JSON.parse(init.body)).toEqual({ confirm: RESET_CONFIRMATION });
});

it('explains a live call and any other failure without throwing', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn().mockResolvedValue(Response.json({ detail: { code: 'CALL_ACTIVE' } }, { status: 409 })),
  );
  await expect(resetAccount()).resolves.toBe('End the call first, then reset.');

  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')));
  await expect(resetAccount()).resolves.toMatch(/Nothing was deleted/);
});
