import type { ContextIncluded, TurnContext } from './context';

export type BlockName = 'instructions' | 'memories' | 'history' | 'tools';

export interface InspectorBlock {
  block: BlockName;
  items: ContextIncluded[];
  chars: number;
}

export interface BarSegment {
  block: Exclude<BlockName, 'instructions'>;
  chars: number;
  percent: number;
}

export function blockFor(kind: ContextIncluded['kind']): Exclude<BlockName, 'instructions'> {
  if (kind === 'memory') return 'memories';
  if (kind === 'tool') return 'tools';
  return 'history';
}

/** Blocks in prompt order. Instructions are fixed and never carry items or a size. */
export function groupBlocks(data: Pick<TurnContext, 'included'>): InspectorBlock[] {
  const order: BlockName[] = ['instructions', 'memories', 'history', 'tools'];
  return order.map((block) => {
    const items = block === 'instructions' ? [] : data.included.filter((item) => blockFor(item.kind) === block);
    const chars = items.reduce((sum, item) => sum + (item.withheld ? 0 : item.text.length), 0);
    return { block, items, chars };
  });
}

/** Each sized block's share of the character budget, capped to 100 in total by the caller's width. */
export function barSegments(data: Pick<TurnContext, 'included' | 'budget'>): BarSegment[] {
  const limit = Math.max(data.budget.limit_chars, 1);
  return groupBlocks(data)
    .filter((entry) => entry.block !== 'instructions')
    .map((entry) => ({
      block: entry.block as BarSegment['block'],
      chars: entry.chars,
      percent: Math.min(100, (entry.chars / limit) * 100),
    }));
}

export function isNew(id: string, data: Pick<TurnContext, 'diff'>): boolean {
  return data.diff.added.includes(id);
}
