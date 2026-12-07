<script lang="ts">
  import CloseButton from '../ui/CloseButton.svelte';

  let {
    dateLabel,
    puzzleDate,
    countdown,
    timezone,
    onclose,
    onreset,
    round = false,
  }: {
    dateLabel: string;
    puzzleDate: string;
    countdown: string;
    timezone: string;
    onclose: () => void;
    onreset: () => void;
    /** A random round is on screen (WORDLE_RANDOM_ENABLED). */
    round?: boolean;
  } = $props();
</script>

<header class="wordle-head">
  <div>
    <h2 id="wordle-title">{round ? 'Random Wordle' : 'Daily Wordle'}</h2>
    {#if dateLabel}
      <p class="wordle-date"><time datetime={puzzleDate}>{dateLabel}</time></p>
    {/if}
  </div>
  <div class="wordle-head-actions">
    <button
      class="icon-button wordle-reset"
      type="button"
      onclick={onreset}
      aria-label={round ? 'Start this round over' : "Reset today's game"}
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" focusable="false">
        <path
          d="M4 12a8 8 0 1 0 2.5-5.8M4 4v4.5h4.5"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          stroke-linecap="round"
          stroke-linejoin="round"
        />
      </svg>
    </button>
    <CloseButton label="Close Wordle" onclick={onclose} />
  </div>
</header>

{#if puzzleDate}
  <p class="wordle-countdown">
    Next puzzle in <time>{countdown}</time>
    <span class="wordle-tz">({timezone.replace('_', ' ')})</span>
  </p>
{/if}
