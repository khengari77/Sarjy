<script lang="ts">
  import Check from '../ui/icons/Check.svelte';
  import { onDestroy } from 'svelte';
  import { besideOrb, progressLabel } from './lessonApi';
  import { LessonCardState } from './lessonCard.svelte';
  import './lesson.css';

  let {
    conversationId,
    turnsKey,
    card = new LessonCardState(),
  }: {
    conversationId: string | null;
    /** `turnsKey(turns)`: each change re-reads the lesson. */
    turnsKey: string;
    card?: LessonCardState;
  } = $props();

  let element = $state<HTMLElement | undefined>();
  let beside = $state(false);

  $effect(() => {
    void turnsKey;
    void card.refresh(conversationId);
  });

  // The layout follows the stage's width, not the viewport's: docked side panels narrow the stage. The stage's width
  // never depends on the card, so switching layouts cannot feed back into this measurement.
  $effect(() => {
    const stage = element?.closest('.stage');
    if (!stage) return;
    const observer = new ResizeObserver(() => (beside = besideOrb(stage.getBoundingClientRect().width)));
    observer.observe(stage);
    return () => observer.disconnect();
  });

  onDestroy(() => card.dispose());
</script>

{#if card.lesson}
  {@const lesson = card.lesson}
  <aside
    class="lesson-card"
    class:beside
    aria-labelledby="lesson-card-title"
    data-testid="lesson-card"
    data-layout={beside ? 'beside' : 'strip'}
    bind:this={element}
  >
    <div class="lesson-head">
      <p class="lesson-kicker section-label" id="lesson-card-title">Lesson</p>
      <h2 class="lesson-topic">{lesson.topic}</h2>
      <p class="lesson-progress" aria-live="polite">{progressLabel(lesson)}</p>
    </div>
    {#if lesson.steps.length}
      <ol class="lesson-steps">
        {#each lesson.steps as step, index (index)}
          <li class:done={step.done} class:current={index === lesson.stepsDone}>
            <span class="lesson-mark" aria-hidden="true"
              >{#if step.done}<Check />{:else}{index + 1}{/if}</span
            >
            <span class="lesson-step-title">{step.title}</span>
            {#if step.done}<span class="sr-only">(done)</span>{/if}
          </li>
        {/each}
      </ol>
    {/if}
    {#if card.error}
      <p class="lesson-error" role="alert">{card.error}</p>
    {/if}
    <button class="ghost-button lesson-end" disabled={card.ending} onclick={() => void card.end()}>End lesson</button>
  </aside>
{/if}
