import type { SessionConfig } from '../api';
import type { VoiceRuntime } from '../audio/voice-runtime';
import type { CommandResult } from '../commands/commandStore';
import { errorCode } from './errors';
import { createConnectionActions } from './connectionActions';
import { startSessionAttempt } from './sessionAttempt';
import { createSessionReleaser } from './sessionRelease';
import { toggleVoiceMute } from './voiceControls';
import type { MeterController } from './meters';
import { createCallTimer, CALL_REPORT_MAX_MS, type CallTimer } from './callTiming';
import { clearOwnedLive } from './connectionState';
import { cancelAttempt, endCall, type TeardownContext } from './connectionTeardown';
import { prepareStartup } from './startupSetup';
import { clearGreeting, createBrowserGreetingPlayer, type ActiveGreeting, type GreetingPlayer } from './greeting';

export interface ProvisionalTranscript {
  id: string;
  text: string;
  speaker: 'user' | 'assistant';
}

export interface VoiceState {
  connecting: boolean;
  live: SessionConfig | null;
  muted: boolean;
  connectionLost: boolean;
  transportStatus: string;
  agentState: string | null;
  voiceErrorCode: string;
  activeVoiceName: string;
  /** Voice the worker confirmed it switched to during this call (#112); empty until it does. */
  activeVoiceId: string;
  provisional: ProvisionalTranscript | null;
  /** Browser-played greeting while it plays; also drives the stage caption. */
  greeting: ActiveGreeting | null;
  /** Admission held by a session whose startup cleanup failed; retryable. */
  pendingCleanup: SessionConfig | null;
  /** Adaptive greeting: the clip ended and Sarjy is still connecting ("Almost ready…"). */
  waitingAfterGreeting: boolean;
  /** Adaptive greeting: still connecting well after the clip ended ("Slow connection…"). */
  slowConnect: boolean;
  audioBlocked: boolean;
  micLevel: number;
  outputLevel: number;
}

export function initialVoiceState(): VoiceState {
  return {
    connecting: false,
    live: null,
    muted: true,
    connectionLost: false,
    transportStatus: 'idle',
    agentState: null,
    voiceErrorCode: '',
    activeVoiceName: '',
    activeVoiceId: '',
    provisional: null,
    greeting: null,
    pendingCleanup: null,
    waitingAfterGreeting: false,
    slowConnect: false,
    audioBlocked: false,
    micLevel: 0,
    outputLevel: 0,
  };
}

export interface ConnectionDeps {
  ensureConversation(): Promise<string>;
  getConversationId(): string | null;
  refresh(): Promise<void>;
  getRuntime(): VoiceRuntime;
  getLanguage(): 'ar' | 'en';
  getVoice(): { id: string; name: string };
  /** Apply one backend-authored result; false means it was already applied. */
  applyCommand(result: CommandResult): boolean | void;
  /** Create and select a new conversation; false means creation failed. */
  newConversation?(): Promise<boolean | void> | boolean | void;
  /** Refetch the committed server settings after a lost command publication. */
  resyncSettings(): void;
  /** Fired when the server fell back from the saved voice; refresh server settings. */
  onVoiceFallback?(reason: 'removed' | 'transient'): void;
  meters: MeterController;
  /** Injectable for tests; production uses the browser audio element. */
  greetingPlayer?: GreetingPlayer;
  /** Maximum wait for the clip once the room is live; injectable for tests. */
  greetingMaxWaitMs?: number;
}

/** Read through a call so a session set while a release was awaited is visible. */
function liveSessionId(state: VoiceState): string | null {
  return state.live?.id ?? null;
}

/** A teardown that began at `epoch` is replaced by a newer attempt or a different session. */
function replacingSession(
  generation: number,
  pendingSession: SessionConfig | null,
  state: VoiceState,
  epoch: number,
  sessionId: string,
) {
  if (generation !== epoch) return true;
  const liveId = liveSessionId(state);
  return (liveId !== null && liveId !== sessionId) || (pendingSession !== null && pendingSession.id !== sessionId);
}

function startCallTimer() {
  const timer = createCallTimer();
  timer.mark('press');
  // The report must wait for the first agent audio: reporting at connect would
  // lose that mark and everything after it. Cap the wait from the press.
  timer.reportOn('first_agent_audio', CALL_REPORT_MAX_MS);
  return timer;
}

export function createVoiceConnection(state: VoiceState, deps: ConnectionDeps) {
  // Ownership epoch: bumped before admission so an attempt owns the connection state.
  let generation = 0;
  const endingSessions = new Set<string>();
  let pendingSession: SessionConfig | null = null;
  const releaseSession = createSessionReleaser();
  const greetingPlayer = deps.greetingPlayer ?? createBrowserGreetingPlayer();
  /** Skip (or tear down) the greeting: stop the clip and drop its caption. */
  const stopGreeting = () => clearGreeting(state, greetingPlayer);
  // A stale admission must not claim pending ownership.
  const ownPendingSession = (session: SessionConfig, attempt: number) => {
    if (attempt === generation) pendingSession = session;
  };
  // The greeting hold timer is attempt-scoped; cancel/end must clear it.
  let holdAttempt = -1;
  let clearHold: (() => void) | null = null;
  let pendingReport: CallTimer | null = null;
  const releaseHold = (attempt?: number) => {
    if (attempt !== undefined && attempt !== holdAttempt) return;
    clearHold?.();
    clearHold = null;
  };
  const clearReport = () => {
    pendingReport?.cancel();
    pendingReport = null;
  };
  async function connect(microphone: boolean) {
    if (state.live) {
      if (state.greeting) stopGreeting();
      if (microphone && state.muted) await toggleVoiceMute(state, deps);
      return;
    }
    if (state.connecting) return;
    // Called synchronously inside the click so iOS/Safari allow later playback.
    if (microphone) greetingPlayer.prepare();
    const attempt = ++generation;
    const pressedAt = Date.now();
    const timer = startCallTimer();
    clearReport();
    pendingReport = timer;
    pendingSession = null;
    state.connecting = true;
    state.voiceErrorCode = '';
    state.connectionLost = false;
    try {
      const setup = await prepareStartup(deps, microphone, timer);
      if (attempt !== generation) return;
      if (!setup) throw new Error('CONVERSATION_UNAVAILABLE');
      if (setup.micError !== null) {
        // A denied microphone consumes no session: surface the same code first.
        state.voiceErrorCode = errorCode(setup.micError);
        return;
      }
      await startSessionAttempt(state, deps, {
        microphone,
        conversationId: setup.conversationId,
        attempt,
        timer,
        pressedAt,
        isCurrent: () => attempt === generation && deps.getConversationId() === setup.conversationId,
        releaseSession,
        clearOwnedLive: (sessionId) => clearOwnedLive(state, deps, sessionId),
        onSessionCreated: ownPendingSession,
        greetingPlayer,
        greetingMaxWaitMs: deps.greetingMaxWaitMs,
        registerHold: (clear) => {
          holdAttempt = attempt;
          clearHold = clear;
        },
      });
      if (state.live) pendingSession = null;
    } catch (error) {
      if (attempt === generation) {
        state.voiceErrorCode = errorCode(error);
        state.transportStatus = 'disconnected';
      }
    } finally {
      if (attempt === generation) {
        state.connecting = false;
        // A failed startup never reaches first agent audio: report its marks now.
        if (!state.live) {
          timer.report();
          if (pendingReport === timer) pendingReport = null;
        }
      } else {
        timer.cancel();
      }
      releaseHold(attempt);
    }
  }

  async function cancelConnect() {
    await cancelAttempt(teardown());
  }

  async function end() {
    await endCall(teardown());
  }

  // Built per call so the closures read the live epoch and pending session.
  const teardown = (): TeardownContext => ({
    state,
    deps,
    endingSessions,
    nextEpoch: () => ++generation,
    takePending: () => {
      const session = state.live ?? pendingSession;
      pendingSession = null;
      return session;
    },
    setPending: (session) => {
      pendingSession = session;
    },
    releaseHold,
    clearReport,
    stopGreeting,
    releaseSession,
    clearOwnedLive: (sessionId) => clearOwnedLive(state, deps, sessionId),
    isReplacing: (epoch, sessionId) => replacingSession(generation, pendingSession, state, epoch, sessionId),
  });

  return createConnectionActions({
    state,
    deps,
    connect,
    cancelConnect,
    end,
    releaseSession,
    stopGreeting,
    isEnding: (sessionId) => endingSessions.has(sessionId),
  });
}

export type VoiceConnection = ReturnType<typeof createVoiceConnection>;
