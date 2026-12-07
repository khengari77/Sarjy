<script lang="ts">
  import { themeName } from './theme';
  import type { createThemeSession } from './themeSession.svelte';
  import Segmented, { type SegmentedOption } from './Segmented.svelte';

  let { theme }: { theme: ReturnType<typeof createThemeSession> } = $props();

  /**
   * The header shows light/dark as a segmented control. Selecting the mode
   * that is already the explicit preference returns to `system`, which keeps
   * the OS-following option reachable without a third pill.
   */
  function choose(mode: string) {
    if (mode !== 'light' && mode !== 'dark') return;
    theme.set(theme.preference === mode ? 'system' : mode);
  }

  const options = $derived<SegmentedOption[]>(
    (['light', 'dark'] as const).map((mode) => ({
      value: mode,
      label: themeName(mode),
      ariaLabel: `Theme: ${themeName(mode)}`,
      title: `${themeName(mode)} theme${theme.preference === mode ? ' — activate to follow your system' : ''}`,
    })),
  );
</script>

<div class="theme-control">
  <Segmented {options} selected={theme.preference} highlighted={theme.resolved} label="Theme" onselect={choose}>
    {#snippet item(option)}
      {#if option.value === 'light'}
        <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none">
          <circle cx="12" cy="12" r="4.1" stroke="currentColor" stroke-width="1.6" />
          <path
            d="M12 2.6v2.1M12 19.3v2.1M2.6 12h2.1M19.3 12h2.1M5.3 5.3l1.5 1.5M17.2 17.2l1.5 1.5M18.7 5.3l-1.5 1.5M6.8 17.2l-1.5 1.5"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linecap="round"
          />
        </svg>
      {:else}
        <svg aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none">
          <path
            d="M20.1 14.4A8.3 8.3 0 0 1 9.6 3.9a8.3 8.3 0 1 0 10.5 10.5Z"
            stroke="currentColor"
            stroke-width="1.6"
            stroke-linejoin="round"
          />
        </svg>
      {/if}
    {/snippet}
  </Segmented>
</div>
