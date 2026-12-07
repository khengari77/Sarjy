import { request } from '../api';
import type { components } from '../../../../../packages/contracts/api';

/** The server's card view: titles and done marks only, never a step's point or check question. */
export type LessonView = components['schemas']['LessonView'];

export interface LessonStep {
  title: string;
  done: boolean;
}

export interface Lesson {
  id: string;
  topic: string;
  goal: string | null;
  /** Empty while the lesson map is still being written. */
  steps: LessonStep[];
  stepsDone: number;
  total: number;
}

/** The API's answer while `LESSONS_ENABLED` is off: the card stays hidden for the rest of the page's life. */
export const LESSONS_DISABLED = 'LESSONS_DISABLED';

export type RequestFn = (path: string, body?: unknown) => Promise<unknown>;

function invalid(): Error {
  return new Error('API_RESPONSE_INVALID');
}

function count(value: unknown): number {
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 0) throw invalid();
  return value;
}

function step(value: unknown): LessonStep {
  const item = value as { title?: unknown; done?: unknown } | null;
  if (!item || typeof item.title !== 'string' || !item.title.trim() || typeof item.done !== 'boolean') throw invalid();
  return { title: item.title, done: item.done };
}

/** `{lesson: …}` from `GET /v1/conversations/{id}/lesson`, strictly read; anything malformed throws. */
export function normalizeActiveLesson(data: unknown): Lesson | null {
  if (!data || typeof data !== 'object' || !('lesson' in data)) throw invalid();
  const lesson = (data as { lesson: unknown }).lesson;
  if (lesson === null) return null;
  const view = lesson as Partial<LessonView> | undefined;
  if (!view || typeof view.id !== 'string' || typeof view.topic !== 'string' || !Array.isArray(view.steps)) {
    throw invalid();
  }
  if (view.goal !== null && typeof view.goal !== 'string') throw invalid();
  const steps = view.steps.map(step);
  const total = count(view.total);
  const stepsDone = count(view.steps_done);
  if (total !== steps.length || stepsDone > total) throw invalid();
  return { id: view.id, topic: view.topic, goal: view.goal ?? null, steps, stepsDone, total };
}

/** "Step 2 of 5", "Planning the steps…" while the map is written, or "All steps done". */
export function progressLabel(lesson: Lesson): string {
  if (lesson.total === 0) return 'Planning the steps…';
  if (lesson.stepsDone >= lesson.total) return 'All steps done';
  return `Step ${lesson.stepsDone + 1} of ${lesson.total}`;
}

/** Changes when a turn is added or the last one changes status (a reply completing): the card re-reads then. */
export function turnsKey(turns: readonly { id: string; status: string }[]): string {
  const last = turns.at(-1);
  return last ? `${turns.length}:${last.id}:${last.status}` : '0';
}

/**
 * The narrowest stage that fits the card beside the orb: the centred caption column (556 px, wider than the orb) plus
 * a card gutter (24 + 280 + 16 px) on each side, so the card sits clear of the orb and captions on the left while the
 * onboarding checklist (18rem) keeps the top-right corner.
 */
export const BESIDE_ORB_MIN_STAGE_PX = 1200;

/** Whether a stage this wide shows the full card beside the orb; narrower stages get the compact strip below it. */
export function besideOrb(stageWidth: number): boolean {
  return stageWidth >= BESIDE_ORB_MIN_STAGE_PX;
}

export function createLessonClient(send: RequestFn = (path, body) => request(path, body)) {
  const base = (conversationId: string) => `conversations/${encodeURIComponent(conversationId)}/lesson`;
  return {
    async active(conversationId: string): Promise<Lesson | null> {
      return normalizeActiveLesson(await send(base(conversationId)));
    },
    async end(conversationId: string): Promise<boolean> {
      const data = (await send(`${base(conversationId)}/end`, {})) as { ended?: unknown } | null;
      if (!data || typeof data.ended !== 'boolean') throw invalid();
      return data.ended;
    },
  };
}

export type LessonClient = ReturnType<typeof createLessonClient>;
