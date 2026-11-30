import { beforeEach, describe, expect, it, vi } from 'vitest';

const request = vi.hoisted(() => vi.fn());
vi.mock('../api', () => ({ request }));

import { OnboardingStore } from './onboarding.svelte';

const view = (steps: string[] = [], show = true) => ({ steps, done: false, skipped: false, show });

describe('onboarding store', () => {
  beforeEach(() => request.mockReset());

  it('loads once', async () => {
    request.mockResolvedValue(view());
    const store = new OnboardingStore();
    await store.load();
    await store.load();
    expect(request).toHaveBeenCalledTimes(1);
    expect(store.visible).toBe(true);
  });

  it('ticks optimistically and PUTs the step', async () => {
    request.mockResolvedValueOnce(view());
    const store = new OnboardingStore();
    await store.load();
    let resolve!: (value: unknown) => void;
    request.mockReturnValueOnce(new Promise((r) => (resolve = r)));
    const pending = store.tick('command');
    expect(store.state.view?.steps).toEqual(['command']);
    expect(request).toHaveBeenLastCalledWith('onboarding/steps/command', {}, 'PUT');
    resolve(view(['command']));
    await pending;
    expect(store.state.view?.steps).toEqual(['command']);
  });

  it('rolls back a failed tick', async () => {
    request.mockResolvedValueOnce(view());
    const store = new OnboardingStore();
    await store.load();
    request.mockRejectedValueOnce(new Error('HTTP_500'));
    await store.tick('memory');
    expect(store.state.view?.steps).toEqual([]);
  });

  it('does not call the server when hidden', async () => {
    request.mockResolvedValueOnce(view([], false));
    const store = new OnboardingStore();
    await store.load();
    await store.tick('weather');
    expect(request).toHaveBeenCalledTimes(1);
  });

  it('skips immediately and POSTs', async () => {
    request.mockResolvedValueOnce(view());
    const store = new OnboardingStore();
    await store.load();
    request.mockResolvedValueOnce({ ...view(), skipped: true, show: false });
    await store.skip();
    expect(store.visible).toBe(false);
    expect(request).toHaveBeenLastCalledWith('onboarding/skip', {});
  });
});
