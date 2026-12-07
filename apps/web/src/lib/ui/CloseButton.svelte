<script lang="ts">
  import Close from './icons/Close.svelte';

  /**
   * The one close control: the drawers, Memory, Help, the inspector, Wordle and the change toast. A plain
   * `.icon-button` (44px hit area, 40px circle, no border) with the Close icon; callers pass their own accessible
   * name and, through `class`, only placement.
   */
  let {
    label = 'Close',
    onclick,
    class: className = '',
    element = $bindable<HTMLButtonElement | null>(null),
  }: {
    label?: string;
    onclick: () => void;
    class?: string;
    element?: HTMLButtonElement | null;
  } = $props();
</script>

<button bind:this={element} type="button" class="icon-button close-button {className}" aria-label={label} {onclick}>
  <Close />
</button>

<style>
  .close-button {
    color: var(--text-muted);
  }

  .close-button:hover,
  .close-button:focus-visible {
    color: var(--text-primary);
  }
</style>
