import { ensureMicrophoneAccess } from '../audio/microphone';
import type { CallTimer } from './callTiming';
import type { ConnectionDeps } from './connection';

export interface StartupSetup {
  conversationId: string;
  micError: unknown | null;
}

/**
 * Conversation creation and microphone permission are independent, so run
 * them together: the session POST only waits for the slower one. A denied
 * microphone still consumes no session; the caller surfaces its code.
 */
export async function prepareStartup(
  deps: ConnectionDeps,
  microphone: boolean,
  timer: CallTimer,
): Promise<StartupSetup | null> {
  const existing = deps.getConversationId();
  const conversation = existing ? null : deps.ensureConversation();
  let micError: unknown = null;
  const microphoneAccess = microphone
    ? ensureMicrophoneAccess().catch((error: unknown) => {
        micError = error;
      })
    : Promise.resolve();
  if (existing) timer.mark('conversation_ready');
  const [created] = await Promise.all([conversation, microphoneAccess]);
  if (created) timer.mark('conversation_ready');
  if (microphone && micError === null) timer.mark('mic_ready');
  const conversationId = existing ?? created;
  return conversationId ? { conversationId, micError } : null;
}
