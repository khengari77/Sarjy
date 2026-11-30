import { API_INTERNAL_URL, WEB_SERVICE_SECRET } from '$app/env/private';
import type { RequestHandler } from '@sveltejs/kit';
import { proxyTimeoutMs } from '../../../lib/proxy-deadline';
import { proxyFetch } from '../../../lib/proxyFetch';
import { resolveProxyTarget } from '../../../lib/proxy-path';

const BODY_METHODS = new Set(['POST', 'PUT']);

const proxy: RequestHandler = async ({ request, params, url, getClientAddress }) => {
  if (!['GET', 'POST', 'PUT', 'DELETE'].includes(request.method)) return new Response(null, { status: 405 });
  // Every method that changes state must come from this origin; DELETE carries no body.
  if (request.method !== 'GET' && request.headers.get('origin') !== url.origin) {
    return Response.json({ detail: { code: 'INVALID_ORIGIN' } }, { status: 403 });
  }
  const target = resolveProxyTarget(params.path ?? '', API_INTERNAL_URL);
  if (target === null) return new Response(null, { status: 404 });
  target.search = url.search;
  const headers = new Headers();
  if (WEB_SERVICE_SECRET) headers.set('x-web-service-secret', WEB_SERVICE_SECRET);
  if (target.pathname === '/v1/reviewer/session' || target.pathname.startsWith('/v1/auth/')) {
    // Overwrite (never append to) the client header. The API trusts this only
    // because it arrives with the web-service secret. Behind another proxy,
    // configure adapter-node's ADDRESS_HEADER for the real client address.
    headers.set('x-reviewer-source', getClientAddress());
  }
  for (const name of ['content-type', 'cookie', 'idempotency-key']) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  try {
    const result = await proxyFetch({
      url: target,
      method: request.method,
      headers,
      body: BODY_METHODS.has(request.method) ? await request.arrayBuffer() : undefined,
      timeoutMs: proxyTimeoutMs(target.pathname.slice(1), request.method),
    });
    const outgoing = new Headers({ 'cache-control': 'no-store' });
    outgoing.set('content-type', result.headers.get('content-type') || 'application/json');
    for (const cookie of result.headers.getSetCookie()) outgoing.append('set-cookie', cookie);
    return new Response(result.body, { status: result.status, headers: outgoing });
  } catch {
    return Response.json({ detail: { code: 'API_UNAVAILABLE' } }, { status: 503 });
  }
};
export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const DELETE = proxy;
