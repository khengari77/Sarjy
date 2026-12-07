<script lang="ts">
  import Search from '../ui/icons/Search.svelte';
  import Close from '../ui/icons/Close.svelte';
  let { query = $bindable('') }: { query?: string } = $props();
  const label = 'Search conversations';
</script>

<label class="search">
  <span class="sr-only">{label}</span>
  <span class="search-icon"><Search /></span>
  <input type="search" bind:value={query} placeholder={label} aria-label={label} />
  {#if query}
    <button type="button" class="clear" onclick={() => (query = '')} aria-label="Clear search"><Close /></button>
  {/if}
</label>
