import type { ContextBlock, ContextBudget, ContextKind } from './context';
import { RETRACTION_CHIP_LABEL, RETRACTION_CHIP_TOOLTIP } from './copy';

export type ChipState = 'included' | 'hidden' | 'forgotten' | 'deleted' | 'replaced' | 'over_budget' | 'not_included';

export interface ContextChip {
  id: string;
  state: ChipState;
  label: string;
  reason: string;
  text: string;
  accessible: string;
  /** Short hover text; the accessible label is the fallback. */
  tooltip?: string;
  /** Server-side retraction reminder, rendered without its block text. */
  retraction: boolean;
}

const CHIP_LABELS: Record<ChipState, string> = {
  included: 'Used',
  hidden: 'Hidden by you',
  forgotten: 'Forgotten in this chat',
  deleted: 'Deleted',
  replaced: 'Replaced by a newer version',
  over_budget: "Didn't fit",
  not_included: 'Not used',
};

const REASONS: Record<string, string> = {
  budget: 'Too long to fit this reply',
  budget_or_tool_policy: "Too long to fit, or a lookup that isn't allowed",
  conversation_exclusion: 'Forgotten in this chat',
  hidden: 'Hidden by you',
  deleted: 'Deleted',
  lineage: 'Replaced by a newer version',
  older_than_history_limit: 'Too far back in the chat',
  source_of_blocked_memory: 'Source of a hidden memory',
  derived_from_blocked_record: 'Based on a hidden fact',
};

export function humanReason(reason: string): string {
  return REASONS[reason] ?? reason.replaceAll('_', ' ');
}

/** A blocked row means different things by reason; only "hidden" is a user hide. */
function chipState(block: ContextBlock): ChipState {
  if (block.state === 'included') return 'included';
  if (block.state === 'not_sent') {
    return block.reason === 'budget' || block.reason === 'budget_or_tool_policy' ? 'over_budget' : 'not_included';
  }
  if (block.state === 'excluded' || block.reason === 'conversation_exclusion') return 'forgotten';
  if (block.state === 'blocked') {
    if (block.reason === 'hidden') return 'hidden';
    if (block.reason === 'deleted') return 'deleted';
    if (block.reason === 'lineage') return 'replaced';
    return 'not_included';
  }
  return 'not_included';
}

function excerpt(value: string, limit = 64): string {
  const clean = value.replace(/\s+/g, ' ').trim();
  return clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean;
}

function retractionChip(block: ContextBlock): ContextChip {
  return {
    id: block.id,
    state: block.state === 'included' ? 'included' : 'not_included',
    label: RETRACTION_CHIP_LABEL,
    reason: '',
    text: '',
    accessible: `${RETRACTION_CHIP_LABEL}. ${RETRACTION_CHIP_TOOLTIP}`,
    tooltip: RETRACTION_CHIP_TOOLTIP,
    retraction: true,
  };
}

export function chipFor(block: ContextBlock): ContextChip {
  if (block.kind === 'retraction') return retractionChip(block);
  const state = chipState(block);
  const label = CHIP_LABELS[state];
  const reason = block.reason ? humanReason(block.reason) : '';
  const text = excerpt(block.text);
  const suffix = reason && reason !== label ? `. ${reason}` : '';
  return {
    id: block.id,
    state,
    label,
    reason,
    text,
    accessible: `${text} — ${label}${suffix}`,
    retraction: false,
  };
}

/**
 * Memory and retraction rows: turns and tool results belong to the transcript receipt. A deleted fact is gone for
 * good, so it is never shown, not even as a "Deleted" chip.
 */
export function memoryChips(blocks: readonly ContextBlock[]): ContextChip[] {
  return blocks
    .filter((block) => block.kind === 'memory' || block.kind === 'retraction')
    .map(chipFor)
    .filter((chip) => chip.state !== 'deleted');
}

export interface MeterValues {
  used: number;
  limit: number;
  now: number;
  min: number;
  max: number;
  percent: number;
  over: boolean;
}

export function meterValues(budget: ContextBudget): MeterValues {
  const used = Math.max(0, Math.round(budget.used_chars));
  const limit = Math.max(0, Math.round(budget.limit_chars));
  const now = Math.min(used, limit);
  return {
    used,
    limit,
    now,
    min: 0,
    max: Math.max(limit, 1),
    percent: limit > 0 ? (now / limit) * 100 : 0,
    over: used > limit,
  };
}

export function contextKindLabel(kind: ContextKind): string {
  if (kind === 'memory') return 'Memory';
  if (kind === 'tool') return 'Lookup';
  return 'Message';
}
