/** Context strip retraction chip: its block text may quote a forgotten fact. */
export const RETRACTION_CHIP_LABEL = 'Forget reminder in context';
export const RETRACTION_CHIP_TOOLTIP = 'Sarjy was told to forget something you removed';

export interface ContextWords {
  why: string;
  loading: string;
  missing: string;
  characters: string;
  retry: string;
  withheld: string;
  inspectorTitle: string;
  close: string;
  instructions: string;
  memories: string;
  historyBlock: string;
  tools: string;
  currentMessage: string;
  currentMessageNote: string;
  newBadge: string;
  forgotten: string;
  showAll: string;
  showFewer: string;
  leftOut: string;
  fingerprint: string;
  copy: string;
  copied: string;
  barLabel: string;
  noItems: string;
}

const EN: ContextWords = {
  why: 'Why this answer',
  loading: 'Loading the context for this reply…',
  missing: 'No context was recorded for this reply.',
  characters: 'characters',
  retry: 'Retry',
  withheld: 'Hidden since this reply, so its text is not shown.',
  inspectorTitle: 'What Sarjy saw',
  close: 'Close',
  instructions: 'Instructions (fixed; not shown)',
  memories: 'Memories',
  historyBlock: 'Conversation history',
  tools: 'Tool results',
  currentMessage: 'Current message',
  currentMessageNote: 'Your message for this turn comes last.',
  newBadge: 'New this turn',
  forgotten: 'Since forgotten',
  showAll: 'Show all',
  showFewer: 'Show fewer',
  leftOut: 'Left out',
  fingerprint: 'Receipt fingerprint',
  copy: 'Copy',
  copied: 'Copied',
  barLabel: 'Share of the context budget by block',
  noItems: 'Nothing in this block.',
};

export function contextWords(): ContextWords {
  return EN;
}
