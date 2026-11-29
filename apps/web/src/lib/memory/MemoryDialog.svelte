<script lang="ts">
  import { tick, type Snippet } from 'svelte';
  import { wrapTab } from '../ui/drawerFocus';
  import './memory.css';

  interface Props {
    open: boolean;
    dir?: 'ltr' | 'rtl';
    /** The Memory manager content (the panel is mounted only while open). */
    children?: Snippet;
    /** Launcher whose focus returns on close, or a connected fallback. */
    returnFocus?: HTMLElement | null;
    onclose: () => void;
  }

  let { open, dir = 'ltr', children, returnFocus = null, onclose }: Props = $props();

  let dialog = $state<HTMLElement | null>(null);
  let closeButton = $state<HTMLButtonElement | null>(null);

  // The close control is the first focusable in the DOM; moving focus there on
  // open keeps the launcher/background out of the tab order while inert.
  $effect(() => {
    if (!open) return;
    void tick().then(() => closeButton?.focus({ preventScroll: true }));
  });

  // The launcher can unmount while the popup is up; never strand focus on body.
  $effect(() => {
    if (!open) return;
    const target = returnFocus;
    return () => {
      void tick().then(() => {
        if (target?.isConnected) target.focus({ preventScroll: true });
      });
    };
  });

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      // The delete confirmation is portalled outside this dialog and handles
      // its own Escape first; an in-flight delete swallows the key entirely.
      event.preventDefault();
      event.stopPropagation();
      onclose();
    } else if (event.key === 'Tab') {
      event.stopPropagation();
      if (dialog) wrapTab(event, [dialog]);
    }
  }
</script>

{#if open}
  <div
    class="memory-popup-scrim"
    role="presentation"
    onclick={(event) => {
      if (event.target === event.currentTarget) onclose();
    }}
  >
    <div
      class="memory-popup"
      role="dialog"
      aria-modal="true"
      aria-labelledby="memory-popup-title"
      id="memory-popup"
      {dir}
      tabindex="-1"
      bind:this={dialog}
      {onkeydown}
    >
      <div class="memory-popup-head">
        <h2 id="memory-popup-title">Memory</h2>
        <button
          type="button"
          class="memory-popup-close"
          aria-label="Close memory"
          bind:this={closeButton}
          onclick={onclose}
        >
          <span aria-hidden="true">×</span>
        </button>
      </div>
      <div class="memory-popup-body">
        {@render children?.()}
      </div>
    </div>
  </div>
{/if}
