import { describe, expect, it, vi } from 'vitest';
import { LESSONS_DISABLED, type Lesson, type LessonClient } from './lessonApi';
import { FOLLOW_UP_MS, LessonCardState } from './lessonCard.svelte';

const lesson = (id = 'l1'): Lesson => ({ id, topic: 'espresso', goal: null, steps: [], stepsDone: 0, total: 0 });

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => (resolve = done));
  return { promise, resolve };
}

function fakeClient(overrides: Partial<LessonClient> = {}): LessonClient {
  return { active: vi.fn().mockResolvedValue(lesson()), end: vi.fn().mockResolvedValue(true), ...overrides };
}

const noSchedule = () => 0 as unknown as ReturnType<typeof setTimeout>;

describe('LessonCardState', () => {
  it('shows the chat lesson and looks once more after the tracker had time to move it', async () => {
    const scheduled: [() => void, number][] = [];
    const client = fakeClient();
    const card = new LessonCardState(client, (run, ms) => {
      scheduled.push([run, ms]);
      return 0 as unknown as ReturnType<typeof setTimeout>;
    });
    await card.refresh('c1');
    expect(card.lesson?.id).toBe('l1');
    expect(scheduled.map(([, ms]) => ms)).toEqual([FOLLOW_UP_MS]);
    scheduled[0][0]();
    await Promise.resolve();
    expect(client.active).toHaveBeenCalledTimes(2);
    // The follow-up does not schedule another one.
    expect(scheduled).toHaveLength(1);
  });

  it('never shows an earlier chat lesson that answers late', async () => {
    const slow = deferred<Lesson | null>();
    const active = vi.fn().mockReturnValueOnce(slow.promise).mockResolvedValueOnce(null);
    const card = new LessonCardState(fakeClient({ active }), noSchedule);
    const first = card.refresh('c1');
    await card.refresh('c2');
    slow.resolve(lesson('old'));
    await first;
    expect(card.lesson).toBeNull();
  });

  it('stops asking once the switch is reported off', async () => {
    const active = vi.fn().mockRejectedValue(new Error(LESSONS_DISABLED));
    const card = new LessonCardState(fakeClient({ active }), noSchedule);
    await card.refresh('c1');
    await card.refresh('c1');
    expect(card.disabled).toBe(true);
    expect(active).toHaveBeenCalledTimes(1);
  });

  it('keeps the card on a failed read', async () => {
    const active = vi.fn().mockResolvedValueOnce(lesson()).mockRejectedValueOnce(new Error('HTTP_502'));
    const card = new LessonCardState(fakeClient({ active }), noSchedule);
    await card.refresh('c1');
    await card.refresh('c1');
    expect(card.lesson?.id).toBe('l1');
  });

  it('ends the lesson and hides the card; a read in flight cannot bring it back', async () => {
    const slow = deferred<Lesson | null>();
    const active = vi.fn().mockResolvedValueOnce(lesson()).mockReturnValueOnce(slow.promise);
    const client = fakeClient({ active });
    const card = new LessonCardState(client, noSchedule);
    await card.refresh('c1');
    const late = card.refresh('c1');
    await card.end();
    slow.resolve(lesson());
    await late;
    expect(client.end).toHaveBeenCalledWith('c1');
    expect(card.lesson).toBeNull();
  });

  it('says how to end it another way when the end fails', async () => {
    const card = new LessonCardState(fakeClient({ end: vi.fn().mockRejectedValue(new Error('HTTP_502')) }), noSchedule);
    await card.refresh('c1');
    await card.end();
    expect(card.lesson?.id).toBe('l1');
    expect(card.error).toContain('stop the lesson');
    expect(card.ending).toBe(false);
  });
});
