import type { SessionConfig } from '../api';
import { markIntroComplete, startVoiceSession } from '../chat/session';
import { onboarding } from '../onboarding/onboarding.svelte';
import type { ConnectionDeps, VoiceState } from './connection';
import type { CallTimer } from './callTiming';
import { errorCode } from './errors';
import { readLastIntro, rememberLastIntro, type ActiveGreeting, type GreetingPlayer } from './greeting';
import { createGreetingHold } from './greetingStart';
import type { GreetingTiming } from './connectProbe';
import { createAdaptiveStart, type AdaptiveStart } from './adaptiveStart';

export { SLOW_CONNECT_AFTER_MS } from './adaptiveStart';

/** Measured from the room becoming live, not from when the clip started. */
export const GREETING_MAX_WAIT_MS = 25_000;

async function waitForGreeting(
  promise: Promise<'ended' | 'failed'>,
  maxWaitMs: number,
): Promise<'ended' | 'failed' | 'timeout'> {
  if (!(maxWaitMs > 0)) return promise;
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      promise,
      new Promise<'timeout'>((resolve) => {
        timer = setTimeout(() => resolve('timeout'), maxWaitMs);
      }),
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

function greetingWarner() {
  let warned = false;
  return () => {
    if (warned) return;
    warned = true;
    console.warn('[Sarjy] Browser greeting did not finish; starting the microphone.');
  };
}

const greetingEnded = (outcome: 'ended' | 'failed' | null) => outcome === 'ended';

function stopOwnedGreeting(state: VoiceState, greeting: ActiveGreeting | null, player: GreetingPlayer) {
  if (greeting === null || state.greeting?.attempt !== greeting.attempt) return;
  player.stop();
  state.greeting = null;
}

/** Wait for play(), but stop a stalled clip and treat it as failed. */
async function waitForGreetingOutcome(
  state: VoiceState,
  greeting: ActiveGreeting,
  promise: Promise<'ended' | 'failed'>,
  player: GreetingPlayer,
  timer: CallTimer | undefined,
  maxWaitMs: number,
  warn: () => void,
): Promise<'ended' | 'failed'> {
  const outcome = await waitForGreeting(promise, maxWaitMs);
  if (outcome !== 'timeout') return outcome;
  // A superseded attempt must not stop the newer attempt's shared player.
  if (state.greeting?.attempt !== greeting.attempt) return 'failed';
  player.stop();
  state.greeting = null;
  timer?.mark('greeting_ended');
  timer?.mark('greeting_failed');
  warn();
  return 'failed';
}

/**
 * One startup attempt. Once the room is live the microphone waits for the
 * browser greeting; while it plays, Cancel ends the call and the orb action
 * skips the greeting.
 */
export interface SessionAttemptContext {
  microphone: boolean;
  conversationId: string;
  attempt: number;
  timer?: CallTimer;
  isCurrent(): boolean;
  releaseSession(session: SessionConfig | null): Promise<boolean>;
  clearOwnedLive(sessionId: string): void;
  onSessionCreated?(session: SessionConfig, attempt: number): void;
  greetingPlayer: GreetingPlayer;
  greetingMaxWaitMs?: number;
  /** `Date.now()` at the press; the greeting hold deadline is measured from it. */
  pressedAt?: number;
  /** Register the hold timer so cancel/end can clear it on every exit path. */
  registerHold?(clear: () => void): void;
  /**
   * Adaptive greeting timing (ADAPTIVE_GREETING_ENABLED), or null/absent for the fixed rule. With it, the hold's clock
   * starts when the hold does (after any microphone prompt) and the clip is scheduled to end near Sarjy being ready.
   */
  greetingTiming?: GreetingTiming | null;
}

function startHold(
  state: VoiceState,
  context: SessionAttemptContext,
  adaptive: AdaptiveStart | null,
  warn: () => void,
  onOutcome: (outcome: 'ended' | 'failed') => void,
) {
  if (!context.microphone) return null;
  // Only a microphone call has the browser player standing by to mask the cold
  // start; text-only keeps the worker greeting. The hold starts at the press,
  // before the session request, so a slow response still replays the
  // remembered clip at the deadline.
  const hold = createGreetingHold({
    state,
    player: context.greetingPlayer,
    timer: context.timer,
    attempt: context.attempt,
    pressedAt: adaptive ? adaptive.holdStartedAt : (context.pressedAt ?? Date.now()),
    warn,
    onOutcome: (outcome) => {
      onOutcome(outcome);
      adaptive?.greetingSettled(outcome);
    },
    remembered: readLastIntro,
    ...(adaptive ? { delayFor: adaptive.delayFor } : {}),
  });
  context.registerHold?.(() => hold.cancel());
  return hold;
}

export async function startSessionAttempt(state: VoiceState, deps: ConnectionDeps, context: SessionAttemptContext) {
  const adaptive = createAdaptiveStart(state, context);
  try {
    return await runSessionAttempt(state, deps, context, adaptive);
  } finally {
    // Ready, failed, cancelled or superseded: this attempt's waiting label never outlives it.
    adaptive?.finish();
  }
}

async function runSessionAttempt(
  state: VoiceState,
  deps: ConnectionDeps,
  context: SessionAttemptContext,
  adaptive: AdaptiveStart | null,
) {
  const voice = deps.getVoice();
  let greetingOutcome: 'ended' | 'failed' | null = null;
  const warnGreetingFailure = greetingWarner();
  const hold = startHold(state, context, adaptive, warnGreetingFailure, (outcome) => (greetingOutcome = outcome));
  const stopMine = () => stopOwnedGreeting(state, hold?.greeting ?? null, context.greetingPlayer);
  context.timer?.mark('session_request_start');
  // The text-only path keeps the worker greeting; only a microphone call has
  // the browser player standing by to mask the cold start.
  let config: SessionConfig;
  try {
    config = await startVoiceSession(context.conversationId, deps.getLanguage(), context.microphone);
  } catch (error) {
    hold?.cancel();
    throw error;
  }
  context.timer?.mark('session_response');
  adaptive?.responded();
  rememberLastIntro(config.intro);
  if (config.saved_voice_unavailable) deps.onVoiceFallback?.(config.saved_voice_unavailable);
  // Register the server session before awaiting the transport so cancel/end
  // can release it even while runtime.connect() is still pending.
  context.onSessionCreated?.(config, context.attempt);
  // Every startup exit collects the release result; a failed release is logged
  // with the session and the path that abandoned it instead of vanishing.
  const release = async (path: string) => {
    if (await context.releaseSession(config)) return true;
    console.warn('[Sarjy] Voice session release failed', { sessionId: config.id, path });
    // The server may still hold admission; keep it retryable from the UI
    // instead of dropping it when state.live is empty.
    state.pendingCleanup ??= config;
    return false;
  };

  hold?.responded(config.intro ?? null);

  if (!context.isCurrent()) {
    hold?.cancel();
    await release('superseded-before-connect');
    return;
  }

  try {
    state.transportStatus = 'connecting';
    state.agentState = null;
    const runtime = deps.getRuntime();
    await runtime.connect(config, context.timer);
    context.timer?.mark('room_connected');
    if (!context.isCurrent()) {
      hold?.cancel();
      stopMine();
      await release('superseded-during-connect');
      return;
    }
    hold?.connected();
    if (adaptive) adaptive.ready(config, hold?.startedAt ?? null, hold?.greeting?.kind ?? null);
    state.live = config;
    state.activeVoiceName = voice.name;
    state.activeVoiceId = '';
    // Keep the microphone marked muted while the greeting plays, even live.
    state.muted = !context.microphone || hold?.greeting != null;
    // A live room does not open the microphone while the greeting still plays.
    // A stalled clip must not stall the call: cap the wait from this moment.
    const greeting = hold?.greeting ?? null;
    const greetingPromise = hold?.promise ?? null;
    if (greetingPromise && greeting) {
      greetingOutcome = await waitForGreetingOutcome(
        state,
        greeting,
        greetingPromise,
        context.greetingPlayer,
        context.timer,
        context.greetingMaxWaitMs ?? GREETING_MAX_WAIT_MS,
        warnGreetingFailure,
      );
    }
    if (!context.isCurrent()) {
      hold?.cancel();
      stopMine();
      context.clearOwnedLive(config.id);
      await release('superseded-after-greeting');
      return;
    }
    // A drop during the clip leaves state.live set but the room gone: never
    // open the microphone or mark the intro against a dead call.
    const callLive = context.isCurrent() && !state.connectionLost && state.live?.id === config.id;
    if (context.microphone && callLive) await runtime.startMicrophone();
    if (!context.isCurrent()) {
      hold?.cancel();
      stopMine();
      context.clearOwnedLive(config.id);
      await release('superseded-during-microphone');
      return;
    }
    // Re-read liveness: a transport drop may have landed during the mic await.
    const stillLive = context.isCurrent() && !state.connectionLost && state.live?.id === config.id;
    if (context.microphone && stillLive) {
      state.muted = false;
      context.timer?.mark('mic_started');
    }
    // The intro is seen only once it ended and the call is live. If the clip
    // ended before the room did, this waits for the room above first.
    if (stillLive && hold?.greeting?.kind === 'full' && greetingEnded(greetingOutcome)) {
      void markIntroComplete(config.id)
        .then(() => onboarding.refresh())
        .catch(() => {
          console.warn('[Sarjy] Intro completion could not be recorded; it will replay next call.');
        });
    }
    deps.meters.setupMeters();
  } catch (error) {
    // Only a startup-boundary failure after the whole clip ended can be
    // "did not connect"; a live-call failure (such as the microphone) keeps
    // its own code, and a clip cut off mid-way is an ordinary startup error.
    const greetingPlayed = state.live?.id !== config.id && greetingOutcome === 'ended';
    hold?.cancel();
    stopMine();
    if (context.isCurrent()) {
      context.clearOwnedLive(config.id);
      state.muted = true;
      state.activeVoiceName = '';
      state.activeVoiceId = '';
      state.connectionLost = false;
      state.provisional = null;
      state.transportStatus = 'disconnected';
      state.agentState = null;
      // A greeting the caller actually heard deserves the distinct copy: the
      // intro is not marked, so a retry replays it.
      state.voiceErrorCode = greetingPlayed ? 'GREETING_UNCONNECTED' : errorCode(error);
      await deps
        .getRuntime()
        .disconnect()
        .catch(() => {});
    }
    await release('startup-failed');
  }
}
