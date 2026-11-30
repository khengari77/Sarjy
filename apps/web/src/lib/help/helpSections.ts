import spec from '../../../../../packages/contracts/command-phrases.json';

export interface HelpSection {
  id: string;
  label: string;
  phrases: string[];
}

/** The help pop-up's sections, in contract order. Only the spoken text is shown. */
export function helpSections(arabic: boolean): HelpSection[] {
  return spec.sections.map((section) => ({
    id: section.id,
    label: arabic ? section.label.ar : section.label.en,
    phrases: section.phrases.map((phrase) => phrase.text),
  }));
}
