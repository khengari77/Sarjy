/** Context strip retraction chip: its block text may quote a forgotten fact. */
export const RETRACTION_CHIP_LABEL = 'Forget reminder in context';
export const RETRACTION_CHIP_TOOLTIP = 'Sarjy was told to forget something you removed';

export interface ContextWords {
  why: string;
  loading: string;
  missing: string;
  budget: string;
  characters: string;
  history: (count: number) => string;
  included: string;
  excluded: string;
  dataBadge: string;
  promptHash: string;
  sameHash: string;
  diff: string;
  added: string;
  removed: string;
  noDiff: string;
  firstTurn: string;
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
  budget: 'Retrieved context',
  characters: 'characters',
  history: (count) => `${count} earlier ${count === 1 ? 'turn' : 'turns'} included as history.`,
  included: 'Included context',
  excluded: 'Left out',
  dataBadge: 'data, not instructions',
  promptHash: 'Receipt hash',
  sameHash: 'Same inputs, same hash.',
  diff: 'Change from the previous turn',
  added: 'Added',
  removed: 'Removed',
  noDiff: 'No context ids changed from the previous turn.',
  firstTurn: 'This is the first recorded turn; there is nothing to compare.',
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

const AR: ContextWords = {
  why: 'لماذا هذه الإجابة',
  loading: 'جارٍ تحميل سياق هذه الإجابة…',
  missing: 'لم يُسجَّل سياق لهذه الإجابة.',
  budget: 'السياق المسترجع',
  characters: 'حرفًا',
  history: (count) => `${count} ${count === 1 ? 'دور سابق' : 'أدوار سابقة'} مشمولة في السجل.`,
  included: 'السياق المشمول',
  excluded: 'ما استُبعد',
  dataBadge: 'بيانات، لا تعليمات',
  promptHash: 'بصمة السجل',
  sameHash: 'المدخلات نفسها تعطي البصمة نفسها.',
  diff: 'التغيّر عن الدور السابق',
  added: 'أُضيف',
  removed: 'أُزيل',
  noDiff: 'لم تتغيّر معرّفات السياق عن الدور السابق.',
  firstTurn: 'هذا أول دور مسجَّل، فلا شيء للمقارنة.',
  retry: 'إعادة المحاولة',
  withheld: 'أُخفي منذ هذه الإجابة، فلا يُعرض نصه.',
  inspectorTitle: 'ما رآه سارجي',
  close: 'إغلاق',
  instructions: 'التعليمات (ثابتة؛ لا تُعرض)',
  memories: 'الذكريات',
  historyBlock: 'سجل المحادثة',
  tools: 'نتائج الأدوات',
  currentMessage: 'الرسالة الحالية',
  currentMessageNote: 'رسالتك لهذا الدور تأتي في النهاية.',
  newBadge: 'جديد في هذا الدور',
  forgotten: 'نُسيت منذ ذلك',
  showAll: 'عرض الكل',
  showFewer: 'عرض أقل',
  leftOut: 'ما استُبعد',
  fingerprint: 'بصمة السجل',
  copy: 'نسخ',
  copied: 'تم النسخ',
  barLabel: 'حصة كل كتلة من ميزانية السياق',
  noItems: 'لا شيء في هذه الكتلة.',
};

export function contextWords(arabic: boolean): ContextWords {
  return arabic ? AR : EN;
}
