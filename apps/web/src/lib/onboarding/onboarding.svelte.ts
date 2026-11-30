import { request } from '../api';
import {
  celebrationOver,
  initialOnboarding,
  isVisible,
  loaded,
  skipped,
  ticked,
  type OnboardingState,
  type OnboardingStep,
  type OnboardingView,
} from './onboarding';

export const CELEBRATION_MS = 3_000;

/** First-run checklist: server-backed, ticked optimistically from client events. */
export class OnboardingStore {
  state = $state<OnboardingState>(initialOnboarding());
  #loading: Promise<void> | null = null;

  get visible(): boolean {
    return isVisible(this.state);
  }

  /** Load once; later calls reuse the first read. */
  load(): Promise<void> {
    this.#loading ??= this.refresh();
    return this.#loading;
  }

  /** Re-read the server, e.g. right after the spoken intro was recorded. */
  async refresh(): Promise<void> {
    try {
      const view = await request<OnboardingView>('onboarding');
      if (!this.state.celebrating) this.state = loaded(this.state, view);
    } catch {
      // The checklist is optional: a failed read leaves it hidden.
    }
  }

  async tick(step: OnboardingStep): Promise<void> {
    const before = this.state;
    const next = ticked(before, step);
    if (next === before) return;
    this.state = next;
    if (next.celebrating) setTimeout(() => (this.state = celebrationOver(this.state)), CELEBRATION_MS);
    try {
      const view = await request<OnboardingView>(`onboarding/steps/${step}`, {}, 'PUT');
      if (!this.state.celebrating) this.state = loaded(this.state, view);
    } catch {
      // Roll back only this step; ticks that landed meanwhile stay.
      const view = this.state.view;
      if (view && !this.state.celebrating) {
        this.state = loaded(this.state, { ...view, steps: view.steps.filter((s) => s !== step) });
      }
    }
  }

  async skip(): Promise<void> {
    this.state = skipped(this.state);
    try {
      await request<OnboardingView>('onboarding/skip', {});
    } catch {
      // Hidden for this page; the server shows it again next load.
    }
  }
}

export const onboarding = new OnboardingStore();

/** One-line hooks for client events; each is a no-op when the card is hidden. */
export const tickOnboarding = (step: OnboardingStep) => void onboarding.tick(step);
