<script lang="ts" module>
  export interface SegmentedOption {
    value: string;
    /** Visible text; also the accessible name unless `ariaLabel` is set. */
    label: string;
    ariaLabel?: string;
    title?: string;
    /** Tabs only: the tab's id and the panel it controls. */
    id?: string;
    controls?: string;
  }
</script>

<script lang="ts">
  import type { Snippet } from 'svelte';

  /**
   * The one segmented control: the theme picker, both memory-mode pickers and the drawer tabs.
   *
   * `pressed` mode is a group of toggle buttons (`aria-pressed`); `tabs` mode is a WAI-ARIA tablist with roving
   * tabindex and arrow/Home/End keys that select as they move. `selected` drives the ARIA state (null leaves
   * `aria-pressed` unset, for a value that has not loaded yet); `highlighted` drives the look and defaults to
   * `selected` (the theme highlights the resolved mode while `selected` is the stored preference).
   */
  let {
    options,
    selected,
    highlighted = undefined,
    mode = 'pressed',
    label = undefined,
    labelledby = undefined,
    disabled = false,
    fill = false,
    onselect,
    item = undefined,
  }: {
    options: readonly SegmentedOption[];
    selected: string | null;
    highlighted?: string | null;
    mode?: 'pressed' | 'tabs';
    label?: string;
    labelledby?: string;
    disabled?: boolean;
    /** Stretch to the container's width with equal segments. */
    fill?: boolean;
    onselect: (value: string) => void;
    /** Custom segment content (an icon); the label stays the accessible name. */
    item?: Snippet<[SegmentedOption]>;
  } = $props();

  let root = $state<HTMLDivElement | null>(null);
  const shown = $derived(highlighted === undefined ? selected : highlighted);

  function move(event: KeyboardEvent, index: number) {
    if (mode !== 'tabs') return;
    const last = options.length - 1;
    const next =
      event.key === 'ArrowRight' || event.key === 'ArrowDown'
        ? index + 1
        : event.key === 'ArrowLeft' || event.key === 'ArrowUp'
          ? index - 1
          : event.key === 'Home'
            ? 0
            : event.key === 'End'
              ? last
              : null;
    if (next === null) return;
    event.preventDefault();
    const target = (next + options.length) % options.length;
    root?.querySelectorAll<HTMLButtonElement>('[role="tab"]')[target]?.focus();
    onselect(options[target].value);
  }
</script>

<div
  bind:this={root}
  class="segmented"
  class:fill
  role={mode === 'tabs' ? 'tablist' : 'group'}
  aria-label={label}
  aria-labelledby={labelledby}
>
  {#each options as option, index (option.value)}
    <button
      type="button"
      class="segment"
      id={option.id}
      role={mode === 'tabs' ? 'tab' : undefined}
      aria-selected={mode === 'tabs' ? selected === option.value : undefined}
      aria-controls={option.controls}
      tabindex={mode === 'tabs' ? (selected === option.value ? 0 : -1) : undefined}
      aria-pressed={mode === 'pressed' && selected !== null ? selected === option.value : undefined}
      aria-label={option.ariaLabel}
      title={option.title}
      data-choice={option.value}
      data-active={shown === option.value}
      {disabled}
      onclick={() => onselect(option.value)}
      onkeydown={(event) => move(event, index)}
    >
      {#if item}{@render item(option)}{:else}{option.label}{/if}
    </button>
  {/each}
</div>

<style>
  .segmented {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 2px;
    padding: var(--space-xs);
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    background: transparent;
  }

  .segmented.fill {
    display: flex;
    width: 100%;
  }

  .segment {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 36px;
    min-height: 32px;
    padding: 0 var(--space-md);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    font: inherit;
    font-size: var(--text-sm);
    white-space: nowrap;
    cursor: pointer;
    transition:
      background var(--transition-quick),
      color var(--transition-quick);
  }

  /* Icon-only segments (the theme picker) stay compact. */
  .segment:has(> :global(svg)) {
    padding: 0;
  }

  .fill .segment {
    flex: 1 1 auto;
  }

  .segment:hover:enabled {
    background: var(--surface-hover);
    color: var(--text-primary);
  }

  .segment[data-active='true'] {
    background: var(--surface-raised);
    color: var(--accent-text);
    box-shadow: var(--shadow-sm);
  }

  .segment:disabled {
    opacity: var(--disabled-opacity);
    cursor: progress;
  }

  @media (pointer: coarse) {
    .segment {
      min-width: var(--min-tap-target);
      min-height: var(--min-tap-target);
    }
  }
</style>
