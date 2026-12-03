import { describe, expect, it } from 'vitest';
import type { TurnContext } from './context';
import { barSegments, groupBlocks, isNew } from './inspector';

const data: TurnContext = {
  turn_id: 't',
  revision: 1,
  prompt_sha256: 'a'.repeat(64),
  history_count: 1,
  included: [
    { id: 'h1', kind: 'history', text: 'x'.repeat(400), trust: 'conversation', withheld: false },
    { id: 'm1', kind: 'memory', text: 'y'.repeat(800), trust: 'data', withheld: false },
    { id: 'm2', kind: 'memory', text: 'secret', trust: 'data', withheld: true },
    { id: 't1', kind: 'tool', text: 'z'.repeat(1600), trust: 'data', withheld: false },
  ],
  excluded: [],
  budget: { used_chars: 2800, limit_chars: 16000 },
  previous_turn_id: null,
  diff: { added: ['m1'], removed: [] },
};

describe('inspector helpers', () => {
  it('groups in prompt order', () => {
    const blocks = groupBlocks(data);
    expect(blocks.map((b) => b.block)).toEqual(['instructions', 'memories', 'history', 'tools']);
    expect(blocks[0].items).toEqual([]);
    expect(blocks[1].items.map((i) => i.id)).toEqual(['m1', 'm2']);
    expect(blocks[1].chars).toBe(800);
    expect(blocks[2].items.map((i) => i.id)).toEqual(['h1']);
    expect(blocks[3].chars).toBe(1600);
  });

  it('computes bar shares without an instructions segment', () => {
    const bars = barSegments(data);
    expect(bars.map((b) => b.block)).toEqual(['memories', 'history', 'tools']);
    expect(bars.map((b) => b.percent)).toEqual([5, 2.5, 10]);
  });

  it('flags ids added this turn', () => {
    expect(isNew('m1', data)).toBe(true);
    expect(isNew('h1', data)).toBe(false);
  });
});
