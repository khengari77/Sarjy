<script lang="ts">
  let {
    mode,
    onclear,
  }: {
    mode: 'empty' | 'noMatches';
    onclear: () => void;
  } = $props();
</script>

{#if mode === 'empty'}
  <div class="empty">
    <p class="empty-title">No conversations yet</p>
    <p class="empty-copy">Your chats will appear here.</p>
    <div class="empty-hint">
      <p class="empty-hint-title">Start with your voice</p>
      <p class="empty-hint-copy">Or use the message box.</p>
    </div>
  </div>
{:else}
  <div class="empty">
    <p class="empty-title">No matching conversations.</p>
    <button class="ghost-button" onclick={onclear}>Clear search</button>
  </div>
{/if}
