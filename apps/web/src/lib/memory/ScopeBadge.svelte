<script lang="ts">
  import { scopeBadge } from './scope';

  interface Props {
    /** The memory list item's `scope` ('conversation' or 'global'). */
    scope: string;
    arabic?: boolean;
  }

  let { scope, arabic = false }: Props = $props();

  const badge = $derived(scopeBadge(scope, arabic));
</script>

<span
  class="scope-badge"
  data-testid="memory-scope-badge"
  data-scope={badge.scope}
  title={badge.description}
  aria-label={`${badge.label}. ${badge.description}`}
>
  {badge.label}
</span>

<style>
  .scope-badge {
    display: inline-block;
    align-self: flex-start;
    padding: 2px 8px;
    border-radius: var(--radius-pill);
    border: 1px solid var(--border-subtle);
    font-size: 11px;
    line-height: 1.6;
    color: var(--text-muted);
    white-space: nowrap;
  }

  .scope-badge[data-scope='conversation'] {
    border-style: dashed;
  }

  .scope-badge[data-scope='global'] {
    background: color-mix(in srgb, var(--orb-memory) 10%, transparent);
  }
</style>
