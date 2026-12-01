import { describe, expect, it } from 'vitest';
import type { MemoryChange } from '../commands/commandStore';
import { learnedPulseKey } from './learnedPulse';

const change = (id: string, kind: MemoryChange['kind']): MemoryChange => ({
  id,
  kind,
  label: 'Remembered: I like green tea',
  undoable: true,
  memory_id: 'memory-1',
});

describe('the orb plays its learned ring only for a new memory save', () => {
  it('keys the ring by the saved change id', () => {
    expect(learnedPulseKey(change('chg-1', 'memory_saved'))).toBe('chg-1');
  });

  it('gives each new save its own key, so the ring replays', () => {
    expect(learnedPulseKey(change('chg-2', 'memory_saved'))).not.toBe(learnedPulseKey(change('chg-1', 'memory_saved')));
  });

  it('stays still for an update to an existing memory or when there is no change', () => {
    expect(learnedPulseKey(change('chg-3', 'memory_updated'))).toBeNull();
    expect(learnedPulseKey(null)).toBeNull();
  });
});
