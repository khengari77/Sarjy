import type { VoicePhase } from '../orb/orbState';

/**
 * Maps unstable LiveKit/agent strings onto the app's stable voice phases.
 * Keep this module pure so mapping rules can be unit-tested without a room.
 */

export function phaseFromTransportStatus(status: string): VoicePhase | null {
  switch (status) {
    case 'idle':
      // Initial/terminated application state; not an agent event.
      return 'idle';
    case 'connecting':
    case 'reconnecting':
    case 'starting':
      return 'connecting';
    case 'connected':
      return 'listening';
    case 'disconnected':
      return 'disconnected';
    default:
      return null;
  }
}

export function phaseFromAgentState(state: string | undefined | null): VoicePhase | null {
  switch (state) {
    case 'initializing':
    case 'connecting':
      return 'connecting';
    case 'listening':
      return 'listening';
    case 'thinking':
      return 'thinking';
    case 'speaking':
      return 'speaking';
    case 'idle':
      // Agent finished its turn and is ready for the user again.
      return 'listening';
    default:
      return null;
  }
}

const FRIENDLY: Record<string, string> = {
  MICROPHONE_UNAVAILABLE:
    'Microphone unavailable. Allow microphone access in your browser settings, then try again. You can keep typing meanwhile.',
  MICROPHONE_PERMISSION_DENIED:
    'Microphone access is blocked. Allow it in your browser’s site settings, then retry. You can keep typing meanwhile.',
  MICROPHONE_NOT_FOUND:
    'No microphone was found. Connect one or choose another input, then retry. You can keep typing meanwhile.',
  AUDIO_PLAYBACK_BLOCKED: 'The browser blocked audio playback. Select “Enable audio” to continue.',
  TRANSCRIPT_UNAVAILABLE: 'The transcript could not be read. The voice session is still active.',
  CONVERSATION_REQUIRED: 'Choose or create a conversation before starting voice.',
  PIPELINE_NOT_CONFIGURED: 'Voice is not configured on this deployment.',
  AGENT_START_TIMEOUT: 'The voice agent did not start in time. Try connecting again.',
  GREETING_UNCONNECTED: 'You heard the introduction, but the call did not connect. Try again.',
  API_UNAVAILABLE: 'The service is temporarily unreachable. Try again shortly.',
  CALL_LIMIT_REACHED: 'You have reached the voice-chat limit for now. End or try later.',
  DAILY_BUDGET_EXHAUSTED: 'The daily voice budget is exhausted. Voice will be available again later.',
  USAGE_LIMIT_REACHED: "You've reached your limit for now.",
  BUDGET_SERVICE_UNAVAILABLE: 'The usage guard is unavailable, so voice is paused to protect the budget.',
  VOICE_DEFAULT_UNCONFIGURED: 'No default voice is configured. Choose a voice and try again.',
  VOICE_DEFAULT_UNAVAILABLE: 'The configured default voice is unavailable. Choose another voice.',
  VOICE_NOT_APPROVED: 'That voice is not approved. Choose a voice from the list.',
  VOICE_UNAVAILABLE: 'That voice is no longer available. Choose another voice.',
  VOICE_CATALOG_UNAVAILABLE: 'The voice catalog is unavailable. Try again later.',
  VOICE_CATALOG_ACCESS_DENIED: 'The voice catalog cannot be accessed. Try again later.',
  VOICE_PROVIDER_NOT_CONFIGURED: 'Voice service is not configured. Try again later.',
  VOICE_SETTING_REJECTED: 'The voice change could not be saved. Try again.',
  SESSION_RELEASE_FAILED: 'The call ended, but the server could not confirm cleanup. Press End call again to retry.',
};

/** Plain-language copy; never leaks keys, provider names or billing details. */
export function friendlyVoiceError(code: string): string {
  return Object.hasOwn(FRIENDLY, code) ? FRIENDLY[code] : 'Something went wrong. Try again or end the session.';
}
