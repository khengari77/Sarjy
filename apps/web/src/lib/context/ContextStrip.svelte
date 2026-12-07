<script lang="ts">
  import '../memory/memory.css';
  import BudgetMeter from './BudgetMeter.svelte';
  import MindChips from './MindChips.svelte';
  import { createContextStrip } from './strip.svelte';

  interface Props {
    conversationId: string | null;
    /** Same finalised-turn signal the memory explorer refreshes on. */
    revision?: string;
  }

  let { conversationId, revision = '' }: Props = $props();

  const strip = createContextStrip({
    conversationId: () => conversationId,
    revision: () => revision,
  });
</script>

<section class="mind-strip" aria-labelledby="mind-strip-title" data-testid="mind-strip">
  <header class="mind-strip-head">
    <h3 id="mind-strip-title">Used in this chat</h3>
    {#if strip.budget}
      <BudgetMeter budget={strip.budget} label="Room used in this chat" compact />
    {/if}
  </header>

  {#if strip.loading && !strip.data}
    <p class="memory-muted" role="status">Loading…</p>
  {:else if strip.error}
    <div class="memory-error-block" role="alert">
      <p>{strip.error}</p>
      <button class="ghost-button" onclick={() => void strip.retry()}>Retry</button>
    </div>
  {:else if !conversationId}
    <p class="memory-muted">Open a chat to see which saved facts it uses.</p>
  {:else if strip.chips.length === 0}
    <p class="memory-muted">No saved facts are used in this chat yet.</p>
  {:else}
    <MindChips chips={strip.chips} />
  {/if}
</section>

<style>
  .mind-strip {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px 12px;
    border-radius: var(--radius-control);
    background: color-mix(in srgb, var(--text-muted) 7%, transparent);
  }

  .mind-strip-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 10px;
    flex-wrap: wrap;
  }

  .mind-strip-head h3 {
    margin: 0;
    font-size: var(--text-sm);
    letter-spacing: 0.02em;
  }

  .mind-strip-head :global(.budget-meter) {
    flex: 1 1 150px;
    max-width: 220px;
  }

  .mind-strip .ghost-button {
    align-self: flex-start;
  }
</style>
