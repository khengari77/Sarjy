import { createLessonClient, LESSONS_DISABLED, type Lesson, type LessonClient } from './lessonApi';

/** The tracker moves progress a moment after a reply is stored, so a refresh looks once more after this delay. */
export const FOLLOW_UP_MS = 4000;

/**
 * The lesson card's state for the open chat. `refresh` is called whenever the chat or its turns change; answers that
 * arrive for an earlier chat or an earlier refresh are dropped, so the card never shows another chat's lesson.
 */
export class LessonCardState {
  lesson = $state<Lesson | null>(null);
  /** The API reported the switch off: nothing more is fetched. */
  disabled = $state(false);
  ending = $state(false);
  error = $state('');
  #client: LessonClient;
  #conversation: string | null = null;
  #sequence = 0;
  #followUp: ReturnType<typeof setTimeout> | undefined;
  #schedule: (run: () => void, ms: number) => ReturnType<typeof setTimeout>;

  constructor(
    client: LessonClient = createLessonClient(),
    // Wrapped: a bare `setTimeout` called as this object's method throws "Illegal invocation" in browsers.
    schedule: (run: () => void, ms: number) => ReturnType<typeof setTimeout> = (run, ms) => setTimeout(run, ms),
  ) {
    this.#client = client;
    this.#schedule = schedule;
  }

  async refresh(conversationId: string | null, followUp = true): Promise<void> {
    clearTimeout(this.#followUp);
    if (conversationId !== this.#conversation) {
      this.#conversation = conversationId;
      this.lesson = null;
      this.error = '';
    }
    if (this.disabled || conversationId === null) return;
    const sequence = ++this.#sequence;
    let lesson: Lesson | null;
    try {
      lesson = await this.#client.active(conversationId);
    } catch (error) {
      if (sequence !== this.#sequence) return;
      if (error instanceof Error && error.message === LESSONS_DISABLED) this.disabled = true;
      // A failed read keeps what the card showed; the next turn tries again.
      return;
    }
    if (sequence !== this.#sequence || conversationId !== this.#conversation) return;
    this.lesson = lesson;
    if (lesson && followUp)
      this.#followUp = this.#schedule(() => void this.refresh(conversationId, false), FOLLOW_UP_MS);
  }

  async end(): Promise<void> {
    const conversationId = this.#conversation;
    if (!conversationId || !this.lesson || this.ending) return;
    this.ending = true;
    this.error = '';
    try {
      await this.#client.end(conversationId);
      if (conversationId === this.#conversation) {
        // Any read still in flight predates the end.
        this.#sequence++;
        this.lesson = null;
      }
    } catch {
      this.error = 'Could not end the lesson. Try again, or say "stop the lesson".';
    } finally {
      this.ending = false;
    }
  }

  dispose(): void {
    clearTimeout(this.#followUp);
    this.#sequence++;
  }
}
