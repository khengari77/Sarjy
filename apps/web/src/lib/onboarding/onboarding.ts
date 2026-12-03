import type { components } from '../../../../../packages/contracts/api';

export type OnboardingView = components['schemas']['OnboardingView'];
export type OnboardingStep = 'weather' | 'command' | 'memory' | 'inspector';
export const STEPS: readonly OnboardingStep[] = ['weather', 'command', 'memory', 'inspector'];

export interface OnboardingState {
  view: OnboardingView | null;
  /** The one-shot "You're set" moment after the last step ticks. */
  celebrating: boolean;
}

export function initialOnboarding(): OnboardingState {
  return { view: null, celebrating: false };
}

export const isDone = (view: OnboardingView) => STEPS.every((step) => view.steps.includes(step));

/** The card shows while the server says so, plus the brief "You're set" moment. */
export const isVisible = (state: OnboardingState) => state.celebrating || state.view?.show === true;

export function loaded(state: OnboardingState, view: OnboardingView): OnboardingState {
  return { ...state, view };
}

/** Optimistic tick. A no-op when the card is not shown or the step is already done. */
export function ticked(state: OnboardingState, step: OnboardingStep): OnboardingState {
  const view = state.view;
  if (!view?.show || view.steps.includes(step)) return state;
  const next = { ...view, steps: [...view.steps, step] };
  if (!isDone(next)) return { ...state, view: next };
  return { view: { ...next, done: true, show: false }, celebrating: true };
}

export function skipped(state: OnboardingState): OnboardingState {
  if (!state.view) return state;
  return { view: { ...state.view, skipped: true, show: false }, celebrating: false };
}

export function celebrationOver(state: OnboardingState): OnboardingState {
  return { ...state, celebrating: false };
}
