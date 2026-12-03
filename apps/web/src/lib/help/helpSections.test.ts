import { describe, expect, it } from 'vitest';
import spec from '../../../../../packages/contracts/command-phrases.json';
import { helpSections } from './helpSections';

describe('helpSections', () => {
  it('keeps contract order and phrase text', () => {
    const sections = helpSections();
    expect(sections.map((s) => s.id)).toEqual(spec.sections.map((s) => s.id));
    expect(sections[0].phrases).toEqual(spec.sections[0].phrases.map((p) => p.text));
    expect(sections.every((s) => s.phrases.length > 0)).toBe(true);
  });

  it('uses the English section labels', () => {
    expect(helpSections()[0].label).toBe(spec.sections[0].label.en);
  });
});
