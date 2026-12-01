import type { LayoutServerLoad } from './$types';
import { protectedMode } from '../lib/auth/guard.server';

/** Pages are gated in `hooks.server.ts`; the shell only needs to know whether to offer sign-out. */
export const load: LayoutServerLoad = async () => ({ protectedMode });
