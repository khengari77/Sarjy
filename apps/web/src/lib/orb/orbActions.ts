import type { OrbPresentation } from './orbState';

/**
 * The connection operations the orb button can invoke. The page adapts the
 * real VoiceConnection to this surface; tests substitute spies.
 */
export interface OrbActionSurface {
  start(): void;
  cancel(): void;
  /** Toggle the microphone: used for both `mute` and `unmute`. */
  mute(): void;
  interrupt(): void;
  retry(): void;
  reconnect(): void;
  end(): void;
}

/**
 * Activate the orb. The single button performs exactly the action its
 * accessible name advertises, so the name and the behaviour cannot disagree:
 * the name and this dispatch both read `presentation.primaryAction`.
 */
export function activateOrb(presentation: OrbPresentation, surface: OrbActionSurface): void {
  switch (presentation.primaryAction) {
    case 'start':
      surface.start();
      return;
    case 'cancel':
      surface.cancel();
      return;
    case 'mute':
    case 'unmute':
      surface.mute();
      return;
    case 'interrupt':
      surface.interrupt();
      return;
    case 'retry':
      surface.retry();
      return;
    case 'reconnect':
      surface.reconnect();
      return;
    case 'end':
      surface.end();
      return;
    default:
      return;
  }
}

/** A cancel this soon after a start is the second click of a double-click, not a request to cancel. */
export const DOUBLE_PRESS_MS = 500;

/**
 * The orb reads "connecting" from the press (Start, Retry or Reconnect), so its next activation is Cancel. Wrap the surface so the second click
 * of a double-click cannot cancel the call the first one started.
 */
export function guardDoublePress(surface: OrbActionSurface, now = () => performance.now()): OrbActionSurface {
  let startedAt = Number.NEGATIVE_INFINITY;
  return {
    ...surface,
    start() {
      startedAt = now();
      surface.start();
    },
    // Retry and reconnect start a connection too, so their second click is guarded the same way.
    retry() {
      startedAt = now();
      surface.retry();
    },
    reconnect() {
      startedAt = now();
      surface.reconnect();
    },
    cancel() {
      if (now() - startedAt < DOUBLE_PRESS_MS) return;
      surface.cancel();
    },
  };
}
