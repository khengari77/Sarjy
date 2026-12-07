/** Context strip retraction chip: its block text may quote a forgotten fact. */
export const RETRACTION_CHIP_LABEL = 'Reminder to forget';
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
  technical: string;
  failedReply: string;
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
  instructions: "Sarjy's instructions (always the same; not shown)",
  memories: 'Saved facts',
  historyBlock: 'Recent messages',
  tools: 'Lookups',
  currentMessage: 'Current message',
  currentMessageNote: 'Your message comes last.',
  newBadge: 'New in this reply',
  forgotten: 'Since forgotten',
  showAll: 'Show all',
  showFewer: 'Show fewer',
  leftOut: 'Left out',
  fingerprint: 'Receipt fingerprint',
  technical: 'Technical details',
  failedReply: "Sarjy couldn't answer this one.",
  copy: 'Copy',
  copied: 'Copied',
  barLabel: 'How much of the room each part used',
  noItems: 'Nothing here.',
};

export function contextWords(): ContextWords {
  return EN;
}
