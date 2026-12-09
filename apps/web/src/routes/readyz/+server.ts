import { API_INTERNAL_URL } from '$app/env/private';
import type { RequestHandler } from './$types';

const NO_STORE = { 'cache-control': 'no-store' };
// Longer than the API's own worst case (3 s check plus about 2 s to drop a hung connection).
const READY_TIMEOUT_MS = 7_000;
const DISK_FULL = 'database_disk_full';

/** Public readiness: the private API's database write check, or 503 when the API itself does not answer. */
export const GET: RequestHandler = async () => {
  try {
    const result = await fetch(new URL('/readyz', API_INTERNAL_URL), { signal: AbortSignal.timeout(READY_TIMEOUT_MS) });
    // A full disk keeps its own name so the alert says what to fix; anything else is "unavailable".
    const reported = result.ok ? null : await result.json().catch(() => null);
    const status = result.ok ? 'ok' : reported?.status === DISK_FULL ? DISK_FULL : 'database_unavailable';
    return Response.json({ status }, { status: result.ok ? 200 : 503, headers: NO_STORE });
  } catch {
    return Response.json({ status: 'api_unavailable' }, { status: 503, headers: NO_STORE });
  }
};
