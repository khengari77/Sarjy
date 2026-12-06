import { describe, expect, it, vi } from 'vitest';
import { LESSONS_DISABLED, type LearnedClient, type LearnedPoint } from './learnedApi';
import { LearnedPointsState } from './learnedPoints.svelte';

const point = (id: string): LearnedPoint => ({
  id,
  topic: 'espresso',
  point: `Point ${id}`,
  question: 'Why?',
  box: 1,
  dueAt: '2026-12-07T12:00:00Z',
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => (resolve = done));
  return { promise, resolve };
}

function fakeClient(overrides: Partial<LearnedClient> = {}): LearnedClient {
  return {
    list: vi.fn().mockResolvedValue([point('a'), point('b')]),
    remove: vi.fn().mockResolvedValue(undefined),
    ...overrides,
  };
}

describe('LearnedPointsState', () => {
  it('lists the points and deletes one', async () => {
    const client = fakeClient();
    const state = new LearnedPointsState(client);
    await state.refresh();
    expect(state.points.map((item) => item.id)).toEqual(['a', 'b']);
    await state.remove('a');
    expect(client.remove).toHaveBeenCalledWith('a');
    expect(state.points.map((item) => item.id)).toEqual(['b']);
    expect(state.removing).toEqual([]);
  });

  it('stays hidden and stops asking while lessons are switched off', async () => {
    const list = vi.fn().mockRejectedValue(new Error(LESSONS_DISABLED));
    const state = new LearnedPointsState(fakeClient({ list }));
    await state.refresh();
    await state.refresh();
    expect(state.disabled).toBe(true);
    expect(state.error).toBe('');
    expect(list).toHaveBeenCalledTimes(1);
  });

  it('keeps the list and shows a message when a delete fails', async () => {
    const remove = vi.fn().mockRejectedValue(new Error('HTTP_500'));
    const state = new LearnedPointsState(fakeClient({ remove }));
    await state.refresh();
    await state.remove('a');
    expect(state.points).toHaveLength(2);
    expect(state.error).toBe('Could not delete it. Try again.');
  });

  it('drops a point another tab already deleted', async () => {
    const remove = vi.fn().mockRejectedValue(new Error('LESSON_POINT_NOT_FOUND'));
    const state = new LearnedPointsState(fakeClient({ remove }));
    await state.refresh();
    await state.remove('a');
    expect(state.points.map((item) => item.id)).toEqual(['b']);
    expect(state.error).toBe('');
  });

  it('never lets an older read replace a newer one or bring back a deleted point', async () => {
    const slow = deferred<LearnedPoint[]>();
    const list = vi
      .fn()
      .mockReturnValueOnce(slow.promise)
      .mockResolvedValueOnce([point('a'), point('b')]);
    const state = new LearnedPointsState(fakeClient({ list }));
    const first = state.refresh();
    await state.refresh();
    await state.remove('a');
    slow.resolve([point('a'), point('b'), point('c')]);
    await first;
    expect(state.points.map((item) => item.id)).toEqual(['b']);
  });
});
