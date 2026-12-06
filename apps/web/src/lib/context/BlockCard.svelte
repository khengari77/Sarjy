<script lang="ts">
  import { contextKindLabel } from './context';
  import { contextWords } from './copy';
  import { isNew, type InspectorBlock } from './inspector';
  import type { TurnContext } from './context';

  interface Props {
    entry: InspectorBlock;
    data: TurnContext;
  }

  let { entry, data }: Props = $props();
  const words = $derived(contextWords());
  const title = $derived(
    entry.block === 'memories'
      ? words.memories
      : entry.block === 'history'
        ? words.historyBlock
        : entry.block === 'tools'
          ? words.tools
          : words.instructions,
  );
  let expanded = $state(false);
  const limit = 5;
  const shown = $derived(
    entry.block === 'history' && !expanded && entry.items.length > limit ? entry.items.slice(0, limit) : entry.items,
  );
</script>

<section class="card" class:locked={entry.block === 'instructions'}>
  <h3>
    {#if entry.block === 'instructions'}<span aria-hidden="true">🔒 </span>{/if}{title}
  </h3>
  {#if entry.block !== 'instructions'}
    {#if entry.items.length === 0}
      <p class="muted">{words.noItems}</p>
    {:else}
      <ul>
        {#each shown as item (item.id)}
          <li>
            {#if entry.block === 'tools'}<span class="chip">{contextKindLabel(item.kind)}</span>{/if}
            {#if entry.block === 'memories' && isNew(item.id, data)}<span class="chip new">{words.newBadge}</span>{/if}
            {#if item.withheld}
              <span class="chip">{words.forgotten}</span>
              <p class="muted">{words.withheld}</p>
            {:else}
              <p class="text">{item.text}</p>
            {/if}
          </li>
        {/each}
      </ul>
      {#if entry.block === 'history' && entry.items.length > limit}
        <button type="button" class="link" aria-expanded={expanded} onclick={() => (expanded = !expanded)}>
          {expanded ? words.showFewer : `${words.showAll} (${entry.items.length})`}
        </button>
      {/if}
    {/if}
  {/if}
</section>

<style>
  .card {
    padding: 12px 14px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-control);
    background: var(--surface-elevated);
  }
  .locked {
    border-style: dashed;
  }
  h3 {
    margin: 0 0 8px;
    font-size: var(--text-md);
  }
  ul {
    display: grid;
    gap: 8px;
    margin: 0;
    padding: 0;
    list-style: none;
  }
  .text {
    margin: 4px 0 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }
  .muted {
    margin: 4px 0 0;
    font-size: var(--text-xs);
    color: var(--text-muted);
  }
  .chip {
    display: inline-block;
    padding: 1px 8px;
    margin-inline-end: 6px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    color: var(--text-muted);
  }
  .chip.new {
    color: var(--status-success-text);
    border-color: var(--status-success);
  }
  .link {
    margin-top: 8px;
    font: inherit;
    font-size: var(--text-xs);
    min-height: 32px;
    padding: 4px 10px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-primary);
    cursor: pointer;
  }
</style>
