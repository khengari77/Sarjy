<script lang="ts">
  import Check from '../ui/icons/Check.svelte';
  import Circle from '../ui/icons/Circle.svelte';
  import { setHelpOpen } from '../help/helpOpen.svelte';
  import { onMount } from 'svelte';
  import { STEPS, stageInFlow, type OnboardingStep } from './onboarding';
  import { onboarding } from './onboarding.svelte';

  // "Later" is a per-page collapse only; the server keeps showing the card.
  let collapsed = $state(false);

  onMount(() => {
    // On a stage ≤897px wide the card sits in the stage's flow under the orb (CSS below) and starts folded to its chip.
    if (stageInFlow(document.querySelector('.stage-content'))) collapsed = true;
    void onboarding.load();
  });

  const copy = $derived({
    title: 'Get started',
    later: 'Later',
    skip: 'Skip',
    showMe: 'Show me what to say',
    done: 'done',
    set: "You're set",
  });

  const steps = $derived<Record<OnboardingStep, { label: string; example: string }>>({
    weather: {
      label: 'Ask about the weather',
      example: '"What\'s the weather in Tripoli?"',
    },
    command: {
      label: 'Change something by voice',
      example: '"dark mode" or "speak slower"',
    },
    memory: {
      label: 'Tell Sarjy something about you',
      example: '"I like green tea"',
    },
    inspector: {
      label: "Tap 'Why this answer' on a reply",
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
            <span class="mark" aria-hidden="true"
              >{#if isDone}<Check />{:else}<Circle />{/if}</span
            >
            <span>
              {steps[step].label}{#if isDone}<span class="visually-hidden"> — {copy.done}</span>{/if}
              {#if steps[step].example}<small>{steps[step].example}</small>{/if}
            </span>
          </li>
        {/each}
      </ul>
      <div class="actions">
        <button type="button" class="ghost-button later" aria-expanded="true" onclick={() => (collapsed = true)}
          >{copy.later}</button
        >
        <button type="button" class="ghost-button show-me" onclick={() => setHelpOpen(true)}>{copy.showMe}</button>
        <button type="button" class="ghost-button skip" onclick={() => void onboarding.skip()}>{copy.skip}</button>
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
    border: 0;
    border-radius: var(--radius-control);
    box-shadow: var(--shadow-md);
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
    font-size: var(--text-md);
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
    display: inline-flex;
    padding-top: 2px;
    color: var(--status-success-text);
  }
  .mark :global(svg) {
    width: 16px;
    height: 16px;
  }
  small {
    display: block;
    color: var(--text-muted);
  }
  /* Both placements: the main action takes the full width and Later and Skip are plain text under it, so the narrow
     floating card never squeezes three outlined buttons into tall boxes. */
  .actions {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0.5rem;
    margin-block-start: 0.75rem;
  }
  .actions .show-me {
    order: -1;
    flex: 1 1 100%;
    border-color: var(--accent);
    color: var(--accent-text);
    font-weight: 600;
  }
  .actions .later,
  .actions .skip {
    border-color: transparent;
    color: var(--text-muted);
  }
  .set {
    margin: 0;
    font-weight: 600;
  }
  /* A stage ≤897px wide (GET_STARTED_IN_FLOW_MAX_PX; the shell's `stage` container, so docked drawers count): in the
     stage's flow under the orb, like the lesson strip, so the orb shrinks to make room instead of being covered. */
  @container stage (max-width: 897px) {
    .get-started,
    .get-started-chip {
      position: static;
      order: 1;
      flex: 0 0 auto;
      align-self: center;
      margin: var(--space-sm) auto;
    }
    .get-started {
      width: min(28rem, calc(100% - 2 * var(--space-lg)));
    }
    .get-started-chip {
      min-height: var(--min-tap-target);
      padding-inline: var(--space-lg);
      border-radius: var(--radius-pill);
    }
    ul {
      gap: 0.35rem;
    }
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
