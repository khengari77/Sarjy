import { createLearnedClient, LESSONS_DISABLED, type LearnedClient, type LearnedPoint } from './learnedApi';

/**
 * The memory panel's "Learned" list: the points kept from lessons for a later review. `refresh` runs when the panel
 * opens or a turn finalises; an older answer never replaces a newer one. With the switch off the list stays hidden.
 */
export class LearnedPointsState {
  points = $state<LearnedPoint[]>([]);
  loaded = $state(false);
  /** The API reported the switch off: nothing more is fetched and nothing is shown. */
  disabled = $state(false);
  error = $state('');
  /** Ids being deleted, so their buttons are disabled. */
  removing = $state<string[]>([]);
  #client: LearnedClient;
  #sequence = 0;

  constructor(client: LearnedClient = createLearnedClient()) {
    this.#client = client;
  }

  async refresh(): Promise<void> {
    if (this.disabled) return;
    const sequence = ++this.#sequence;
    try {
      const points = await this.#client.list();
      if (sequence !== this.#sequence) return;
      this.points = points;
      this.loaded = true;
      this.error = '';
    } catch (error) {
      if (sequence !== this.#sequence) return;
      if (error instanceof Error && error.message === LESSONS_DISABLED) this.disabled = true;
      else if (!this.loaded) this.error = 'Could not load what you learned.';
    }
  }

  async remove(id: string): Promise<void> {
    if (this.removing.includes(id)) return;
    this.removing = [...this.removing, id];
    this.error = '';
    try {
      await this.#client.remove(id);
      // A list read still in flight may predate the delete.
      this.#sequence++;
      this.points = this.points.filter((item) => item.id !== id);
    } catch (error) {
      // Already gone (another tab): drop it from the list too.
      if (error instanceof Error && error.message === 'LESSON_POINT_NOT_FOUND') {
        this.points = this.points.filter((item) => item.id !== id);
      } else {
        this.error = 'Could not delete it. Try again.';
      }
    } finally {
      this.removing = this.removing.filter((item) => item !== id);
    }
  }
}
