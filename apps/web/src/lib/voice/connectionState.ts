import type { ConnectionDeps, VoiceState } from './connection';

export function clearOwnedLive(state: VoiceState, deps: ConnectionDeps, sessionId: string) {
  if (state.live?.id !== sessionId) return;
  deps.meters.teardownMeters();
  state.live = null;
  state.muted = true;
  state.activeVoiceName = '';
  state.activeVoiceId = '';
  state.connectionLost = false;
  state.provisional = null;
  state.greeting = null;
}

export function resetCallState(state: VoiceState) {
  state.connecting = false;
  state.live = null;
  state.muted = true;
  state.connectionLost = false;
  state.provisional = null;
  state.greeting = null;
  state.transportStatus = 'idle';
  state.agentState = null;
  state.activeVoiceName = '';
  state.activeVoiceId = '';
  state.voiceErrorCode = '';
  state.waitingAfterGreeting = false;
  state.slowConnect = false;
}
