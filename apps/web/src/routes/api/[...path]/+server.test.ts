import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('$app/env/private', () => ({ API_INTERNAL_URL: 'http://api.test', WEB_SERVICE_SECRET: 'web-secret' }));

/** Minimal request event for the route under test. */
function event(path = 'v1/memories', init: RequestInit = {}) {
  return {
    request: new Request('http://web.test/api/' + path, { method: 'GET', ...init }),
    params: { path },
    url: new URL('http://web.test/api/' + path),
    getClientAddress: () => '203.0.113.7',
  } as unknown as Parameters<typeof import('./+server').GET>[0];
}

let GET: (typeof import('./+server'))['GET'];
let PUT: (typeof import('./+server'))['PUT'];

beforeEach(async () => {
  vi.resetModules();
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  ({ GET, PUT } = await import('./+server'));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('api proxy route', () => {
  it('returns the 503 unavailable body when the GET times out (no retry)', async () => {
    const fetch = vi.fn(() => Promise.reject(new DOMException('timed out', 'TimeoutError')));
    vi.stubGlobal('fetch', fetch);
    const response = await GET(event());
    expect(response.status).toBe(503);
    await expect(response.json()).resolves.toEqual({ detail: { code: 'API_UNAVAILABLE' } });
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it('passes a successful response through with no-store', async () => {
    const fetch = vi.fn(() => Promise.resolve(Response.json({ ok: true })));
    vi.stubGlobal('fetch', fetch);
    const response = await GET(event());
    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    await expect(response.json()).resolves.toEqual({ ok: true });
  });

  it('passes a retried response through with its status, content-type, set-cookie and no-store', async () => {
    const fetch = vi
      .fn()
      .mockResolvedValueOnce(new Response('unavailable', { status: 503 }))
      .mockResolvedValueOnce(
        new Response('{"ok":true}', {
          status: 201,
          headers: { 'content-type': 'application/problem+json', 'set-cookie': 's=1; Path=/; HttpOnly' },
        }),
      );
    vi.stubGlobal('fetch', fetch);
    const response = await GET(event());
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(response.status).toBe(201);
    expect(response.headers.get('content-type')).toBe('application/problem+json');
    expect(response.headers.getSetCookie()).toEqual(['s=1; Path=/; HttpOnly']);
    expect(response.headers.get('cache-control')).toBe('no-store');
  });
});

describe('PUT proxy route', () => {
  const putEvent = (init: RequestInit = {}) =>
    event('v1/conversations/c1/memory-mode', {
      method: 'PUT',
      headers: { origin: 'http://web.test', 'content-type': 'application/json' },
      body: JSON.stringify({ mode: 'off' }),
      ...init,
    });

  it('forwards the body, secret and same-origin request', async () => {
    const fetch = vi.fn(() => Promise.resolve(Response.json({ memory_mode: 'off' })));
    vi.stubGlobal('fetch', fetch);
    const response = await PUT(putEvent());
    const [url, init] = fetch.mock.calls[0] as unknown as [URL, RequestInit];
    expect(url.toString()).toBe('http://api.test/v1/conversations/c1/memory-mode');
    expect(init.method).toBe('PUT');
    const headers = init.headers as Headers;
    expect(headers.get('x-web-service-secret')).toBe('web-secret');
    expect(headers.get('content-type')).toBe('application/json');
    expect(new TextDecoder().decode(init.body as ArrayBuffer)).toBe('{"mode":"off"}');
    await expect(response.json()).resolves.toEqual({ memory_mode: 'off' });
  });

  it('refuses a cross-origin PUT without calling the API', async () => {
    const fetch = vi.fn(() => Promise.resolve(Response.json({ ok: true })));
    vi.stubGlobal('fetch', fetch);
    const response = await PUT(putEvent({ headers: { origin: 'http://evil.test' } }));
    expect(response.status).toBe(403);
    await expect(response.json()).resolves.toEqual({ detail: { code: 'INVALID_ORIGIN' } });
    expect(fetch).not.toHaveBeenCalled();
  });

  it('never retries a 503 from the API for a PUT', async () => {
    const fetch = vi.fn(() => Promise.resolve(new Response('unavailable', { status: 503 })));
    vi.stubGlobal('fetch', fetch);
    const response = await PUT(putEvent());
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(response.status).toBe(503);
  });
});
