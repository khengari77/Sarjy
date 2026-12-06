<script lang="ts">
  import { reviewLabel } from './learnedApi';
  import { LearnedPointsState } from './learnedPoints.svelte';
  import './lesson.css';

  interface Props {
    /** The Memory popup is open; opening it re-reads the list. */
    active?: boolean;
    /** Changes when a turn finalises, when the tracker may have kept a new point. */
    revision?: string;
    state?: LearnedPointsState;
  }

  let { active = false, revision = '', state = new LearnedPointsState() }: Props = $props();

  $effect(() => {
    void revision;
    if (active) void state.refresh();
  });
</script>

{#if !state.disabled && (state.points.length > 0 || state.error)}
  <section class="learned" aria-labelledby="learned-heading" data-testid="learned-points">
    <h3 id="learned-heading">Learned</h3>
    <p class="learned-hint">Sarjy may open a later call with a quick question on one of these.</p>
    {#if state.error}
      <p class="learned-error" role="alert">{state.error}</p>
    {/if}
    <ul>
      {#each state.points as item (item.id)}
        <li class="learned-row">
          <div class="learned-text">
            <span class="learned-topic">{item.topic}</span>
            <span class="learned-point">{item.point}</span>
            <span class="learned-due">{reviewLabel(item.dueAt)}</span>
          </div>
          <button
            type="button"
            class="ghost-button learned-delete"
            aria-label={`Delete "${item.point}"`}
            disabled={state.removing.includes(item.id)}
            onclick={() => void state.remove(item.id)}>Delete</button
          >
        </li>
      {/each}
    </ul>
  </section>
{/if}
