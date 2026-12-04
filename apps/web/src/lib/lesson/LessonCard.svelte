<script lang="ts">
  import { onDestroy } from 'svelte';
  import { progressLabel } from './lessonApi';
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

  $effect(() => {
    void turnsKey;
    void card.refresh(conversationId);
  });

  onDestroy(() => card.dispose());
</script>

{#if card.lesson}
  {@const lesson = card.lesson}
  <aside class="lesson-card" aria-labelledby="lesson-card-title" data-testid="lesson-card">
    <p class="lesson-kicker" id="lesson-card-title">Lesson</p>
    <h2 class="lesson-topic">{lesson.topic}</h2>
    <p class="lesson-progress" aria-live="polite">{progressLabel(lesson)}</p>
    {#if lesson.steps.length}
      <ol class="lesson-steps">
        {#each lesson.steps as step, index (index)}
          <li class:done={step.done} class:current={index === lesson.stepsDone}>
            <span class="lesson-mark" aria-hidden="true">{step.done ? '✓' : index + 1}</span>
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
