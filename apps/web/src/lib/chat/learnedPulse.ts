import type { MemoryChange } from '../commands/commandStore';

/**
 * The key that replays the orb's "learned" ring: the id of a memory Sarjy has just saved, else `null`.
 *
 * Only a new save counts. An update to an existing memory, a dismissed toast or an undo returns `null`, so the ring
 * never plays for them. The stage remounts the ring under `{#key}`, so each new id plays it exactly once.
 */
export function learnedPulseKey(change: MemoryChange | null): string | null {
  return change?.kind === 'memory_saved' ? change.id : null;
}
