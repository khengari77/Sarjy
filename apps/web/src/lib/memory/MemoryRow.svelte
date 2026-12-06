<script lang="ts">
  import MemoryIconButton from './MemoryIconButton.svelte';
  import ScopeBadge from './ScopeBadge.svelte';
  import type { MemoryRow } from './memory';
  import { formatTimestamp, provenance, shortId, statusLabel } from './memory';

  interface Props {
    row: MemoryRow;
    busy: boolean;
    error: string;
    onhide: () => void;
    onrestore: () => void;
    ondelete: (trigger: HTMLElement) => void;
  }

  let { row, busy, error, onhide, onrestore, ondelete }: Props = $props();

  const hidden = $derived(row.item.status === 'hidden');
  // Only current versions can be hidden or deleted; earlier versions are read-only.
  const actionable = $derived(row.item.status === 'active' || hidden);
</script>

<li
  class="memory-row"
  data-testid="memory-row"
  data-memory-id={row.item.id}
  data-hidden={hidden}
  data-excluded={row.labels.excluded}
  data-included={row.labels.candidate}
  data-eligible={row.labels.eligible}
  aria-busy={busy}
>
  <div class="memory-row-main">
    <div class="memory-row-text">
      <p class="memory-content">{row.item.content}</p>
      <ScopeBadge scope={row.item.scope} />
      {#if hidden}
        <p class="memory-summary">Hidden. Sarjy doesn't use it anywhere until you restore it.</p>
      {:else}
        <p class="memory-summary">{row.labels.summary}</p>
        {#if row.labels.retrieved}
          <ul class="memory-chips" aria-label="States for this fact">
            <li class="chip chip-retrieved">Matched search</li>
          </ul>
        {/if}
      {/if}
    </div>
    {#if actionable}
      <div class="memory-icon-actions">
        <!-- One toggle: the same button flips between Hide and Restore. -->
        <MemoryIconButton kind={hidden ? 'restore' : 'hide'} disabled={busy} onclick={hidden ? onrestore : onhide} />
        <MemoryIconButton
          kind="delete"
          disabled={busy}
          onclick={(event) => ondelete(event.currentTarget as HTMLElement)}
        />
      </div>
    {/if}
  </div>
  {#if error}
    <p class="memory-row-error" role="status" data-testid="memory-row-error">{error}</p>
  {/if}
  <p class="memory-provenance">Saved {formatTimestamp(row.item.updated_at)}</p>
  <!-- Version, source and record id are for the curious: folded behind each row's Details. -->
  <details class="memory-details">
    <summary>Details</summary>
    <p class="memory-provenance memory-revision">Version {row.item.version} · {statusLabel(row.item.status)}</p>
    <p class="memory-provenance memory-source">{provenance(row.item)}</p>
    <p class="memory-provenance memory-id">Record id <code>{shortId(row.item.id)}</code></p>
  </details>
</li>
