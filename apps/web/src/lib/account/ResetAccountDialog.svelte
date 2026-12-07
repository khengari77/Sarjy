<script lang="ts">
  import { tick } from 'svelte';
  import { wrapTab } from '../ui/drawerFocus';

  interface Props {
    busy: boolean;
    error: string;
    /** Element that opened the dialog; focus returns here. */
    trigger: HTMLElement | null;
    onreset: () => void;
    oncancel: () => void;
  }

  let { busy, error, trigger, onreset, oncancel }: Props = $props();

  let dialog = $state<HTMLElement | null>(null);
  let cancelButton = $state<HTMLButtonElement | null>(null);

  // Lives on <body>: the drawer is transformed off-canvas, which would break `position: fixed`.
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }

  $effect(() => {
    void tick().then(() => cancelButton?.focus());
    return () => void tick().then(() => trigger?.focus({ preventScroll: true }));
  });

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      if (!busy) oncancel();
    } else if (event.key === 'Tab' && dialog) {
      event.stopPropagation();
      wrapTab(event, [dialog]);
    }
  }
</script>

<div class="memory-scrim" role="presentation" use:portal>
  <div
    class="memory-dialog"
    role="dialog"
    aria-modal="true"
    aria-labelledby="account-reset-title"
    aria-describedby="account-reset-body"
    tabindex="-1"
    bind:this={dialog}
    {onkeydown}
  >
    <h2 id="account-reset-title">Reset your account?</h2>
    <p id="account-reset-body">
      This permanently deletes all your conversations, memories, settings and games, and cannot be undone. You stay
      signed in and start again as a new account.
    </p>
    {#if error}<p class="error-text" role="alert">{error}</p>{/if}
    <div class="memory-dialog-actions">
      <button
        type="button"
        class="ghost-button"
        bind:this={cancelButton}
        aria-disabled={busy ? 'true' : undefined}
        onclick={() => {
          if (!busy) oncancel();
        }}
      >
        Cancel
      </button>
      <button type="button" class="danger-button" disabled={busy} onclick={onreset}>
        {busy ? 'Resetting…' : 'Reset account'}
      </button>
    </div>
  </div>
</div>
