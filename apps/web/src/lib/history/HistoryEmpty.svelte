<script lang="ts">
  let {
    arabic,
    mode,
    onclear,
  }: {
    arabic: boolean;
    mode: 'empty' | 'noMatches';
    onclear: () => void;
  } = $props();
</script>

{#if mode === 'empty'}
  <div class="empty">
    <p class="empty-title">{arabic ? 'لا توجد محادثات بعد' : 'No conversations yet'}</p>
    <p class="empty-copy">{arabic ? 'ستظهر محادثاتك هنا.' : 'Your chats will appear here.'}</p>
    <div class="empty-hint">
      <p class="empty-hint-title">{arabic ? 'ابدأ بصوتك' : 'Start with your voice'}</p>
      <p class="empty-hint-copy">{arabic ? 'أو استخدم مربّع الرسائل.' : 'Or use the message box.'}</p>
    </div>
  </div>
{:else}
  <div class="empty">
    <p class="empty-title">{arabic ? 'لا توجد نتائج مطابقة.' : 'No matching conversations.'}</p>
    <button class="ghost-button" onclick={onclear}>{arabic ? 'مسح البحث' : 'Clear search'}</button>
  </div>
{/if}
