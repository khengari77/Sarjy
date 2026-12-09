import { API_INTERNAL_URL } from '$app/env/private';
import type { RequestHandler } from './$types';

const NO_STORE = { 'cache-control': 'no-store' };
const READY_TIMEOUT_MS = 5_000;

/** Public readiness: the private API's database check, or 503 when the API itself does not answer. */
export const GET: RequestHandler = async () => {
  try {
    const result = await fetch(new URL('/readyz', API_INTERNAL_URL), { signal: AbortSignal.timeout(READY_TIMEOUT_MS) });
    const status = result.ok ? 'ok' : 'database_unavailable';
    return Response.json({ status }, { status: result.ok ? 200 : 503, headers: NO_STORE });
  } catch {
    return Response.json({ status: 'api_unavailable' }, { status: 503, headers: NO_STORE });
  }
};
