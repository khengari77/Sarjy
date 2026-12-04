import { describe, expect, it, vi } from 'vitest';
import {
  besideOrb,
  createLessonClient,
  normalizeActiveLesson,
  progressLabel,
  turnsKey,
  type Lesson,
} from './lessonApi';

const view = {
  id: 'l1',
  topic: 'how espresso works',
  goal: 'Understand espresso',
  steps: [
    { title: 'Fine grounds', done: true },
    { title: 'Pressure', done: false },
  ],
  steps_done: 1,
  total: 2,
};

describe('normalizeActiveLesson', () => {
  it('reads the card view', () => {
    expect(normalizeActiveLesson({ lesson: view })).toEqual({
      id: 'l1',
      topic: 'how espresso works',
      goal: 'Understand espresso',
      steps: view.steps,
      stepsDone: 1,
      total: 2,
    });
  });

  it('reads no lesson as null', () => {
    expect(normalizeActiveLesson({ lesson: null })).toBeNull();
  });

  it.each([
    null,
    {},
    { lesson: { ...view, steps: 'x' } },
    { lesson: { ...view, total: 3 } },
    { lesson: { ...view, steps_done: 3 } },
    { lesson: { ...view, steps_done: -1 } },
    { lesson: { ...view, goal: 5 } },
    {
      lesson: {
        ...view,
        steps: [
          { title: '', done: false },
          { title: 'x', done: true },
        ],
      },
    },
  ])('rejects a malformed answer %#', (data) => {
    expect(() => normalizeActiveLesson(data)).toThrow('API_RESPONSE_INVALID');
  });
});

describe('progressLabel', () => {
  const lesson = (stepsDone: number, total: number): Lesson => ({
    id: 'l',
    topic: 't',
    goal: null,
    steps: Array.from({ length: total }, (_, index) => ({ title: `s${index}`, done: index < stepsDone })),
    stepsDone,
    total,
  });
  it('names the current step, the planning wait and the end', () => {
    expect(progressLabel(lesson(1, 4))).toBe('Step 2 of 4');
    expect(progressLabel(lesson(0, 0))).toBe('Planning the steps…');
    expect(progressLabel(lesson(4, 4))).toBe('All steps done');
  });
});

describe('turnsKey', () => {
  it('changes when a reply completes, not on an unchanged list', () => {
    const pending = [{ id: 'a', status: 'pending' }];
    expect(turnsKey(pending)).toBe(turnsKey([{ id: 'a', status: 'pending' }]));
    expect(turnsKey(pending)).not.toBe(turnsKey([{ id: 'a', status: 'completed' }]));
    expect(turnsKey([])).toBe('0');
  });
});

describe('createLessonClient', () => {
  it('reads and ends the chat lesson through its conversation path', async () => {
    const send = vi.fn().mockResolvedValueOnce({ lesson: view }).mockResolvedValueOnce({ ended: true });
    const client = createLessonClient(send);
    expect((await client.active('c/1'))?.topic).toBe('how espresso works');
    expect(await client.end('c/1')).toBe(true);
    expect(send.mock.calls).toEqual([['conversations/c%2F1/lesson'], ['conversations/c%2F1/lesson/end', {}]]);
  });
});

describe('besideOrb', () => {
  it('puts the full card beside the orb only when the stage has room on both sides of the caption column', () => {
    expect(besideOrb(1199)).toBe(false);
    expect(besideOrb(1200)).toBe(true);
  });
});
