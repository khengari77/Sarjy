import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/env/private', () => ({ API_INTERNAL_URL: 'http://api.test' }));

let GET: (typeof import('./+server'))['GET'];
const event = {} as Parameters<typeof GET>[0];

beforeEach(async () => {
  vi.resetModules();
  ({ GET } = await import('./+server'));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('readyz route', () => {
  it('answers 200 when the API reaches its database', async () => {
    const fetch = vi.fn(() => Promise.resolve(Response.json({ status: 'ok' })));
    vi.stubGlobal('fetch', fetch);
    const response = await GET(event);
    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    await expect(response.json()).resolves.toEqual({ status: 'ok' });
    expect(String((fetch.mock.calls[0] as unknown[])[0])).toBe('http://api.test/readyz');
  });

  it('answers 503 when the API reports the database unavailable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(Response.json({ status: 'database_unavailable' }, { status: 503 }))),
    );
    const response = await GET(event);
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ status: 'database_unavailable' });
  });

  it('passes a full disk through by name', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(Response.json({ status: 'database_disk_full' }, { status: 503 }))),
    );
    const response = await GET(event);
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ status: 'database_disk_full' });
  });

  it('calls a 503 without a readable body database_unavailable', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.resolve(new Response('Bad Gateway', { status: 502 }))),
    );
    const response = await GET(event);
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ status: 'database_unavailable' });
  });

  it('answers 503 when the API does not answer', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(() => Promise.reject(new DOMException('timed out', 'TimeoutError'))),
    );
    const response = await GET(event);
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ status: 'api_unavailable' });
  });
});
