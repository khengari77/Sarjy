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
  let body = $state<HTMLElement | null>(null);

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

  // Focus starts on the close control, which sits outside the scrolling list, so the browser would
  // ignore the scroll keys until the user clicks into the list. Forward them to it.
  function scrollList(event: KeyboardEvent) {
    if (event.target !== closeButton || !body) return;
    const page = body.clientHeight * 0.9;
    const step: Record<string, number> = { ArrowDown: 48, ArrowUp: -48, PageDown: page, PageUp: -page };
    if (event.key in step) body.scrollBy({ top: step[event.key] });
    else if (event.key === 'Home') body.scrollTo({ top: 0 });
    else if (event.key === 'End') body.scrollTo({ top: body.scrollHeight });
    else return;
    event.preventDefault();
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      // The delete confirmation is portalled outside this dialog and handles
      // its own Escape first; an in-flight delete swallows the key entirely.
      event.preventDefault();
      event.stopPropagation();
      onclose();
    } else if (event.key !== 'Tab') {
      scrollList(event);
    } else {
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
      <!-- A scrolling region must be keyboard-focusable (WCAG 2.1.1), so the list can be scrolled with keys. -->
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="memory-popup-body" role="region" aria-label="Memory list" tabindex="0" bind:this={body}>
        {@render children?.()}
      </div>
    </div>
  </div>
{/if}
