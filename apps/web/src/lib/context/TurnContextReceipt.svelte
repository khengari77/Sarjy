<script lang="ts">
  import '../memory/memory.css';
  import InspectorDialog from './InspectorDialog.svelte';
  import { contextWords } from './copy';
  import type { TurnContextReceipts } from './receipt.svelte';

  interface Props {
    turnId: string;
    receipts: TurnContextReceipts;
  }

  let { turnId, receipts }: Props = $props();

  const words = $derived(contextWords());
  const entry = $derived(receipts.entry(turnId));
  const panelId = $derived(`context-receipt-${turnId}`);

  let open = $state(false);
  let button = $state<HTMLButtonElement | null>(null);

  // The inspector is a full-screen sheet on a phone. It renders on <body>, like the help dialog: inside the phone chat
  // screen its stage ancestors (size containment) would otherwise confine it to the message list, with its close
  // button out of view.
  function portal(node: HTMLElement) {
    document.body.appendChild(node);
    return { destroy: () => node.remove() };
  }

  function toggle() {
    open = !open;
    if (open) void receipts.open(turnId);
  }
</script>

<div class="why-answer">
  <button type="button" class="pill-sm why-button" aria-haspopup="dialog" bind:this={button} onclick={toggle}>
    {words.why}
  </button>
  {#if open && entry.data}
    <div use:portal><InspectorDialog data={entry.data} returnFocus={button} onclose={() => (open = false)} /></div>
  {:else if open}
    <div id={panelId} class="why-panel" role="region" aria-label={words.why}>
      {#if entry.status === 'loading'}
        <p class="memory-muted" role="status">{words.loading}</p>
      {:else if entry.status === 'missing'}
        <p class="memory-muted" role="status">{words.missing}</p>
      {:else if entry.status === 'error'}
        <div class="memory-error-block" role="alert">
          <p>{entry.message}</p>
          <button class="ghost-button" onclick={() => void receipts.open(turnId)}>{words.retry}</button>
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  .why-answer {
    margin-top: 8px;
  }

  .why-panel :global(.ghost-button) {
    align-self: flex-start;
  }
</style>
