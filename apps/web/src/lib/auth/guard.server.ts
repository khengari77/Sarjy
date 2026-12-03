import {
  ACCOUNT_ACCESS_ENABLED,
  DEVELOPMENT_PROTECTED,
  OAUTH_PROVIDERS,
  SUPABASE_URL,
  WEB_SERVICE_SECRET,
} from '$app/env/private';
import { isLocalOrigin, parseAccountMode, parseProtectedMode } from './config';
import { parseOAuthProviders } from './oauth';

/**
 * Server-only wiring between the environment and the access policy. Two modes
 * exist: unprotected local development (the demo cookie) and accounts. Nothing
 * here is importable from the client bundle (`$app/env/private` is a
 * server-only module and this file is named `.server.ts`).
 */
const protectedSetting = DEVELOPMENT_PROTECTED;
export const protectedMode = parseProtectedMode(protectedSetting);
// A deploy that forgets the flag but configures a real ORIGIN must not serve
// the app unprotected. Local development (no ORIGIN, or localhost) is exempt.
if (protectedSetting === undefined && !isLocalOrigin(process.env.ORIGIN)) {
  throw new Error('DEVELOPMENT_PROTECTED must be set explicitly when ORIGIN is not localhost');
}
export const accountMode = parseAccountMode(ACCOUNT_ACCESS_ENABLED);

function isSafeSupabaseUrl(value: string): boolean {
  try {
    const url = new URL(value);
    const local = url.protocol === 'http:' && (url.hostname === 'localhost' || url.hostname === '127.0.0.1');
    return url.protocol === 'https:' || local;
  } catch {
    return false;
  }
}

export function assertAccessConfigured(): void {
  if (!protectedMode && !accountMode) return;
  // A protected deployment has exactly one door: accounts. Without them it must
  // not boot rather than serve the app open.
  if (!protectedMode || !accountMode || !WEB_SERVICE_SECRET) throw new Error('ACCOUNT_ACCESS_CONFIGURATION_INVALID');
  // Without it every visitor is the proxy, and anyone could use up the attempts of all.
  if (!process.env.ADDRESS_HEADER) throw new Error('ACCOUNT_ACCESS_REQUIRES_ADDRESS_HEADER');
  const providers = parseOAuthProviders(OAUTH_PROVIDERS);
  if (providers.length > 0 && !isSafeSupabaseUrl(SUPABASE_URL)) {
    throw new Error('ACCOUNT_OAUTH_REQUIRES_HTTPS');
  }
}
