<script lang="ts">
  import { contextWords } from './copy';
  import { barSegments } from './inspector';
  import type { TurnContext } from './context';

  interface Props {
    data: TurnContext;
    arabic?: boolean;
  }

  let { data, arabic = false }: Props = $props();
  const words = $derived(contextWords(arabic));
  const segments = $derived(barSegments(data));
  const names = $derived({ memories: words.memories, history: words.historyBlock, tools: words.tools });
  const colors = { memories: 'var(--orb-memory)', history: 'var(--orb-listening)', tools: 'var(--orb-amber)' };
</script>

<div class="block-bar">
  <div class="track" role="img" aria-label={words.barLabel}>
    {#each segments as seg (seg.block)}
      {#if seg.percent > 0}
        <span style:width="{seg.percent}%" style:background={colors[seg.block]}></span>
      {/if}
    {/each}
  </div>
  <ul class="legend">
    {#each segments as seg (seg.block)}
      <li>
        <i style:background={colors[seg.block]} aria-hidden="true"></i>
        {names[seg.block]}: {seg.chars.toLocaleString()} / {data.budget.limit_chars.toLocaleString()}
        {words.characters}
      </li>
    {/each}
  </ul>
</div>

<style>
  .track {
    display: flex;
    height: 10px;
    border-radius: var(--radius-pill);
    background: var(--surface-elevated);
    overflow: hidden;
  }
  .track span {
    display: block;
    min-width: 2px;
  }
  .legend {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 14px;
    margin: 8px 0 0;
    padding: 0;
    list-style: none;
    font-size: 12px;
    color: var(--text-muted);
  }
  .legend i {
    display: inline-block;
    width: 10px;
    height: 10px;
    margin-inline-end: 6px;
    border-radius: 2px;
  }
</style>
