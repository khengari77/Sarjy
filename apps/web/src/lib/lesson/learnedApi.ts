import { request } from '../api';
import type { components } from '../../../../../packages/contracts/api';
import { LESSONS_DISABLED } from './lessonApi';

/** One point kept from a lesson for a later review (`GET /v1/lesson-points`). */
export type LessonPointView = components['schemas']['LessonPointView'];

export interface LearnedPoint {
  id: string;
  topic: string;
  point: string;
  question: string;
  /** Leitner box 1 to 4: how well it is known. */
  box: number;
  /** When a call may next open with its question (ISO instant). */
  dueAt: string;
}

export { LESSONS_DISABLED };

export type LearnedRequest = (path: string, body?: unknown, method?: 'DELETE') => Promise<unknown>;

function invalid(): Error {
  return new Error('API_RESPONSE_INVALID');
}

function point(value: unknown): LearnedPoint {
  const item = value as Partial<LessonPointView> | null;
  if (
    !item ||
    typeof item.id !== 'string' ||
    typeof item.topic !== 'string' ||
    typeof item.point !== 'string' ||
    typeof item.question !== 'string' ||
    typeof item.due_at !== 'string' ||
    typeof item.box !== 'number' ||
    !Number.isInteger(item.box) ||
    item.box < 1 ||
    item.box > 4 ||
    Number.isNaN(Date.parse(item.due_at))
  ) {
    throw invalid();
  }
  return {
    id: item.id,
    topic: item.topic,
    point: item.point,
    question: item.question,
    box: item.box,
    dueAt: item.due_at,
  };
}

/** `{points: […]}` from `GET /v1/lesson-points`, strictly read; anything malformed throws. */
export function normalizeLearnedPoints(data: unknown): LearnedPoint[] {
  const points = (data as { points?: unknown } | null)?.points;
  if (!Array.isArray(points)) throw invalid();
  return points.map(point);
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** "Review due", "Review tomorrow" or "Review in 6 days", counted in whole days from `now`. */
export function reviewLabel(dueAt: string, now: number = Date.now()): string {
  const days = Math.ceil((Date.parse(dueAt) - now) / DAY_MS);
  if (days <= 0) return 'Review due';
  if (days === 1) return 'Review tomorrow';
  return `Review in ${days} days`;
}

export function createLearnedClient(
  send: LearnedRequest = (path, body, method) => request(path, body, method, { emptyBody: null }),
) {
  return {
    async list(): Promise<LearnedPoint[]> {
      return normalizeLearnedPoints(await send('lesson-points'));
    },
    async remove(id: string): Promise<void> {
      await send(`lesson-points/${encodeURIComponent(id)}`, undefined, 'DELETE');
    },
  };
}

export type LearnedClient = ReturnType<typeof createLearnedClient>;
