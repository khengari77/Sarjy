import type { SessionConfig } from '../api';
import type { CancelContext } from './cancelConnection';
import { cancelConnection } from './cancelConnection';
import type { ConnectionDeps, VoiceState } from './connection';
import { resetCallState } from './connectionState';
import { applyFailedRelease } from './releaseOutcome';

export interface TeardownContext {
  state: VoiceState;
  deps: ConnectionDeps;
  endingSessions: Set<string>;
  nextEpoch(): number;
  takePending(): SessionConfig | null;
  setPending(session: SessionConfig | null): void;
  releaseHold(): void;
  clearReport(): void;
  stopGreeting(): void;
  releaseSession(session: SessionConfig | null): Promise<boolean>;
  clearOwnedLive(sessionId: string): void;
  isReplacing(epoch: number, sessionId: string): boolean;
}

export async function cancelAttempt(ctx: TeardownContext) {
  const epoch = ctx.nextEpoch();
  ctx.releaseHold();
  ctx.clearReport();
  ctx.stopGreeting();
  const cancel: CancelContext = {
    state: ctx.state,
    deps: ctx.deps,
    takeSession: ctx.takePending,
    releaseSession: ctx.releaseSession,
    clearOwnedLive: (sessionId) => ctx.clearOwnedLive(sessionId),
    isReplacing: (sessionId) => ctx.isReplacing(epoch, sessionId),
  };
  await cancelConnection(cancel);
}

export async function endCall(ctx: TeardownContext) {
  const { state, deps } = ctx;
  const session: SessionConfig | null = state.live ?? ctx.takePending();
  // Teardown ownership follows the session, not the module: ending call A
  // must never make End a no-op for a replacement call B.
  if (session && ctx.endingSessions.has(session.id)) return;
  if (session) ctx.endingSessions.add(session.id);
  const endEpoch = ctx.nextEpoch();
  ctx.setPending(null);
  ctx.releaseHold();
  ctx.clearReport();
  ctx.stopGreeting();
  deps.meters.teardownMeters();
  resetCallState(state);
  try {
    await deps
      .getRuntime()
      .disconnect()
      .catch(() => {});
    const releasedOk = await ctx.releaseSession(session);
    if (!releasedOk && session) applyFailedRelease(state, session, ctx.isReplacing(endEpoch, session.id));
    await deps.refresh().catch(() => {});
  } finally {
    if (session) ctx.endingSessions.delete(session.id);
  }
}
