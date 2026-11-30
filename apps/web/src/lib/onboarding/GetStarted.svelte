<script lang="ts">
  import { setHelpOpen } from '../help/helpOpen.svelte';
  import { onMount } from 'svelte';
  import { STEPS, type OnboardingStep } from './onboarding';
  import { onboarding } from './onboarding.svelte';

  interface Props {
    arabic?: boolean;
  }

  let { arabic = false }: Props = $props();

  // "Later" is a per-page collapse only; the server keeps showing the card.
  let collapsed = $state(false);

  onMount(() => void onboarding.load());

  const copy = $derived({
    title: arabic ? 'ابدأ' : 'Get started',
    later: arabic ? 'لاحقاً' : 'Later',
    skip: arabic ? 'تخطَّ' : 'Skip',
    showMe: arabic ? 'أرني ما يمكنني قوله' : 'Show me what to say',
    done: arabic ? 'تم' : 'done',
    set: arabic ? 'أنت جاهز' : "You're set",
  });

  const steps = $derived<Record<OnboardingStep, { label: string; example: string }>>({
    weather: {
      label: arabic ? 'اسأل عن الطقس' : 'Ask about the weather',
      example: arabic ? '«كيف الطقس في طرابلس؟»' : '"What\'s the weather in Tripoli?"',
    },
    command: {
      label: arabic ? 'غيّر شيئاً بصوتك' : 'Change something by voice',
      example: arabic ? '«الوضع الداكن» أو «تكلم أبطأ»' : '"dark mode" or "speak slower"',
    },
    memory: {
      label: arabic ? 'أخبر سرجي شيئاً عنك' : 'Tell Sarjy something about you',
      example: arabic ? '«أحب الشاي الأخضر»' : '"I like green tea"',
    },
    inspector: {
      label: arabic ? 'اضغط «لماذا هذه الإجابة» على رد' : "Tap 'Why this answer' on a reply",
      example: '',
    },
  });

  const ticked = $derived(onboarding.state.view?.steps ?? []);
</script>

{#if onboarding.visible}
  {#if onboarding.state.celebrating}
    <section class="get-started" aria-label={copy.title} role="status">
      <p class="set">{copy.set}</p>
    </section>
  {:else if collapsed}
    <button type="button" class="get-started-chip" aria-expanded="false" onclick={() => (collapsed = false)}>
      {copy.title} · {ticked.length}/{STEPS.length}
    </button>
  {:else}
    <section class="get-started" aria-labelledby="get-started-title">
      <h2 id="get-started-title">{copy.title}</h2>
      <ul>
        {#each STEPS as step (step)}
          {@const isDone = ticked.includes(step)}
          <li class:done={isDone} data-step={step}>
            <span class="mark" aria-hidden="true">{isDone ? '✓' : '○'}</span>
            <span>
              {steps[step].label}{#if isDone}<span class="visually-hidden"> — {copy.done}</span>{/if}
              {#if steps[step].example}<small>{steps[step].example}</small>{/if}
            </span>
          </li>
        {/each}
      </ul>
      <div class="actions">
        <button type="button" class="ghost-button" aria-expanded="true" onclick={() => (collapsed = true)}
          >{copy.later}</button
        >
        <button type="button" class="ghost-button" onclick={() => setHelpOpen(true)}>{copy.showMe}</button>
        <button type="button" class="ghost-button" onclick={() => void onboarding.skip()}>{copy.skip}</button>
      </div>
    </section>
  {/if}
{/if}

<style>
  .get-started,
  .get-started-chip {
    position: absolute;
    inset-block-start: 1rem;
    inset-inline-end: 1rem;
    z-index: 5;
    color: var(--text-primary);
    background: var(--surface-elevated);
    border: 1px solid var(--border-subtle);
    border-radius: 12px;
  }
  .get-started {
    width: min(18rem, calc(100% - 2rem));
    padding: 0.75rem 1rem;
    animation: fade-in 200ms ease-out;
  }
  .get-started-chip {
    padding: 0.4rem 0.75rem;
    cursor: pointer;
    font: inherit;
  }
  h2 {
    margin: 0 0 0.5rem;
    font-size: 1rem;
  }
  ul {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: 0.5rem;
  }
  li {
    display: flex;
    gap: 0.5rem;
  }
  li.done {
    color: var(--text-muted);
  }
  .mark {
    color: var(--status-success-text);
  }
  small {
    display: block;
    color: var(--text-muted);
  }
  .actions {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
    margin-block-start: 0.75rem;
  }
  .set {
    margin: 0;
    font-weight: 600;
  }
  @keyframes fade-in {
    from {
      opacity: 0;
    }
  }
  @media (prefers-reduced-motion: reduce) {
    .get-started {
      animation: none;
    }
  }
</style>
