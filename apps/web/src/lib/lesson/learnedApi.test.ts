import { describe, expect, it, vi } from 'vitest';
import { createLearnedClient, normalizeLearnedPoints, reviewLabel } from './learnedApi';

const view = {
  id: 'p1',
  topic: 'how espresso works',
  point: 'Espresso uses finely ground coffee.',
  question: 'Why so fine?',
  box: 2,
  due_at: '2026-12-09T12:00:00+00:00',
  created_at: '2026-12-06T12:00:00+00:00',
};

describe('normalizeLearnedPoints', () => {
  it('reads the points', () => {
    expect(normalizeLearnedPoints({ points: [view] })).toEqual([
      {
        id: 'p1',
        topic: 'how espresso works',
        point: 'Espresso uses finely ground coffee.',
        question: 'Why so fine?',
        box: 2,
        dueAt: '2026-12-09T12:00:00+00:00',
      },
    ]);
    expect(normalizeLearnedPoints({ points: [] })).toEqual([]);
  });

  it.each([
    null,
    {},
    { points: 'x' },
    { points: [{ ...view, box: 0 }] },
    { points: [{ ...view, box: 5 }] },
    { points: [{ ...view, box: 1.5 }] },
    { points: [{ ...view, due_at: 'soon' }] },
    { points: [{ ...view, point: 3 }] },
    { points: [null] },
  ])('rejects malformed data %#', (data) => {
    expect(() => normalizeLearnedPoints(data)).toThrow('API_RESPONSE_INVALID');
  });
});

describe('reviewLabel', () => {
  const now = Date.parse('2026-12-06T12:00:00Z');
  it.each([
    ['2026-12-06T11:00:00Z', 'Review due'],
    ['2026-12-06T12:00:00Z', 'Review due'],
    ['2026-12-07T11:00:00Z', 'Review tomorrow'],
    ['2026-12-07T12:00:00Z', 'Review tomorrow'],
    ['2026-12-09T12:00:00Z', 'Review in 3 days'],
    ['2026-12-27T12:00:00Z', 'Review in 21 days'],
  ])('%s -> %s', (due, label) => {
    expect(reviewLabel(due, now)).toBe(label);
  });
});

describe('createLearnedClient', () => {
  it('lists and deletes through the API', async () => {
    const send = vi
      .fn()
      .mockResolvedValueOnce({ points: [view] })
      .mockResolvedValueOnce(null);
    const client = createLearnedClient(send);
    expect((await client.list()).map((item) => item.id)).toEqual(['p1']);
    await client.remove('p/1');
    expect(send.mock.calls).toEqual([['lesson-points'], ['lesson-points/p%2F1', undefined, 'DELETE']]);
  });
});
