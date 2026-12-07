import { describe, expect, it } from 'vitest';
import { celebrationOver, initialOnboarding, isVisible, loaded, skipped, stageInFlow, ticked } from './onboarding';

const view = (steps: string[] = [], show = true) => ({ steps, done: false, skipped: false, show });

describe('onboarding reducer', () => {
  it('ticks a step once while shown', () => {
    const state = ticked(loaded(initialOnboarding(), view()), 'weather');
    expect(state.view?.steps).toEqual(['weather']);
    expect(ticked(state, 'weather')).toBe(state);
  });

  it('ignores ticks when hidden or not loaded', () => {
    const hidden = loaded(initialOnboarding(), view([], false));
    expect(ticked(hidden, 'command')).toBe(hidden);
    const empty = initialOnboarding();
    expect(ticked(empty, 'command')).toBe(empty);
  });

  it('celebrates once when the last step ticks, then hides', () => {
    const state = ticked(loaded(initialOnboarding(), view(['weather', 'command', 'memory'])), 'inspector');
    expect(state.celebrating).toBe(true);
    expect(state.view).toMatchObject({ done: true, show: false });
    expect(isVisible(state)).toBe(true);
    expect(isVisible(celebrationOver(state))).toBe(false);
  });

  it('skip hides for good', () => {
    const state = skipped(loaded(initialOnboarding(), view()));
    expect(state.view).toMatchObject({ skipped: true, show: false });
    expect(isVisible(state)).toBe(false);
  });
});

describe('stageInFlow', () => {
  const stage = (width: number) => ({ getBoundingClientRect: () => ({ width }) }) as unknown as Element;

  it('reads the stage width, so docked drawers count', () => {
    expect(stageInFlow(stage(897))).toBe(true);
    expect(stageInFlow(stage(688))).toBe(true);
    expect(stageInFlow(stage(898))).toBe(false);
  });

  it('keeps the corner when there is no stage', () => {
    expect(stageInFlow(null)).toBe(false);
  });
});
