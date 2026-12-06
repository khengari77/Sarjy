<script lang="ts">
  import { tick } from 'svelte';
  import MemoryRowView from './MemoryRow.svelte';
  import type { MemoryRow } from './memory';

  interface Props {
    rows: MemoryRow[];
    loading: boolean;
    error: string;
    total: number;
    hasMore: boolean;
    loadingMore: boolean;
    busy: Record<string, boolean>;
    rowErrors: Record<string, string>;
    searchRan: boolean;
    outsideSearchMatches: number;
    onretry: () => void;
    onloadmore: () => void;
    /** Resolve once the server answered; the row's new status says whether it moved. */
    onhide: (row: MemoryRow) => Promise<unknown>;
    onrestore: (row: MemoryRow) => Promise<unknown>;
    ondelete: (row: MemoryRow, trigger: HTMLElement) => void;
  }

  let {
    rows,
    loading,
    error,
    total,
    hasMore,
    loadingMore,
    busy,
    rowErrors,
    searchRan,
    outsideSearchMatches,
    onretry,
    onloadmore,
    onhide,
    onrestore,
    ondelete,
  }: Props = $props();

  // Active facts are the list; hidden facts and earlier versions fold away below it. The server never returns
  // deleted facts.
  const active = $derived(rows.filter((row) => row.item.status === 'active'));
  const hidden = $derived(rows.filter((row) => row.item.status === 'hidden'));
  const earlier = $derived(rows.filter((row) => row.item.status !== 'active' && row.item.status !== 'hidden'));

  let hiddenOpen = $state(false);
  let listEl = $state<HTMLElement | null>(null);

  /** A hidden or restored row moves to the other group: follow it so its undo button keeps focus. */
  async function move(row: MemoryRow, change: (row: MemoryRow) => Promise<unknown>, to: string, button: string) {
    await change(row);
    const now = rows.find((candidate) => candidate.item.id === row.item.id);
    if (now?.item.status !== to) return;
    if (to === 'hidden') hiddenOpen = true;
    await tick();
    const target = listEl?.querySelector<HTMLElement>(
      `[data-memory-id="${CSS.escape(row.item.id)}"] button[aria-label="${button}"]`,
    );
    target?.focus();
  }
</script>

{#snippet rowView(row: MemoryRow)}
  <MemoryRowView
    {row}
    busy={busy[row.item.id] === true}
    error={rowErrors[row.item.id] ?? ''}
    onhide={() => void move(row, onhide, 'hidden', 'Restore memory')}
    onrestore={() => void move(row, onrestore, 'active', 'Hide memory')}
    ondelete={(trigger) => ondelete(row, trigger)}
  />
{/snippet}

<section class="memory-list" aria-label="Saved facts" data-testid="memory-list-active" bind:this={listEl}>
  {#if loading}
    <p class="memory-muted">Loading saved facts…</p>
  {:else if error}
    <div class="memory-error-block" role="alert">
      <p>{error}</p>
      <button class="ghost-button" onclick={onretry}>Retry</button>
    </div>
  {:else if rows.length === 0}
    <div class="memory-empty">
      <p>No saved facts yet.</p>
      <p class="memory-muted">Facts Sarjy saves will appear here, with where they came from.</p>
    </div>
  {:else}
    {#if searchRan}
      <p class="memory-muted">Highlighted facts matched your search. Matches are approximate.</p>
    {/if}
    {#if outsideSearchMatches > 0}
      <p class="memory-muted" role="status">
        {outsideSearchMatches} more {outsideSearchMatches === 1 ? 'match is' : 'matches are'} further down. Load more to see
        {outsideSearchMatches === 1 ? 'it' : 'them'}.
      </p>
    {/if}
    {#if active.length === 0}
      <p class="memory-muted">No facts in use right now.</p>
    {:else}
      <ul class="memory-rows">
        {#each active as row (row.item.id)}
          {@render rowView(row)}
        {/each}
      </ul>
    {/if}
    {#if hidden.length > 0}
      <details class="memory-group" data-testid="memory-hidden-group" bind:open={hiddenOpen}>
        <summary>Hidden ({hidden.length})</summary>
        <ul class="memory-rows">
          {#each hidden as row (row.item.id)}
            {@render rowView(row)}
          {/each}
        </ul>
      </details>
    {/if}
    {#if earlier.length > 0}
      <details class="memory-group" data-testid="memory-earlier-group">
        <summary>Earlier versions ({earlier.length})</summary>
        <ul class="memory-rows">
          {#each earlier as row (row.item.id)}
            {@render rowView(row)}
          {/each}
        </ul>
      </details>
    {/if}
    {#if hasMore}
      <p class="memory-count">Showing {rows.length} of {total} facts</p>
      <button class="ghost-button memory-load-more" disabled={loadingMore} onclick={onloadmore}>
        {loadingMore ? 'Loading…' : 'Load more'}
      </button>
    {/if}
  {/if}
</section>
