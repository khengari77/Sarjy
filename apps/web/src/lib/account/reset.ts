import { request } from '../api';

/** The typed confirmation the API requires; a bare POST never wipes an account. */
export const RESET_CONFIRMATION = 'RESET';

/** Plain-language reason for a failed reset, or '' when it worked. */
export function resetErrorText(code: string): string {
  if (code === 'CALL_ACTIVE') return 'End the call first, then reset.';
  return 'The reset did not go through. Nothing was deleted; try again.';
}

/**
 * Wipe the signed-in account back to a new one (owner, 2 Dec): conversations, memories, settings and games go,
 * the login stays. Resolves to '' on success or to the error text to show; never throws.
 */
export async function resetAccount(): Promise<string> {
  try {
    await request<null>('account/reset', { confirm: RESET_CONFIRMATION }, undefined, { emptyBody: null });
    return '';
  } catch (error) {
    return resetErrorText(error instanceof Error ? error.message : '');
  }
}
