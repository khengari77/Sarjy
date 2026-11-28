<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { Conversation } from '../api';
  import ChatHistorySidebar from '../history/ChatHistorySidebar.svelte';

  let {
    conversations,
    current,
    arabic,
    busy,
    loading,
    error,
    callConversation,
    onselect,
    oncreate,
    onretry,
    ondelete,
    wordle,
  }: {
    conversations: Conversation[];
    current: string | null;
    arabic: boolean;
    busy: boolean;
    loading: boolean;
    error: string;
    callConversation: string | null;
    onselect: (id: string) => void;
    oncreate: () => void;
    onretry: () => void;
    ondelete: (id: string) => Promise<string>;
    wordle?: Snippet;
  } = $props();
</script>

<ChatHistorySidebar
  {conversations}
  {current}
  {arabic}
  {busy}
  {loading}
  {error}
  {callConversation}
  {onselect}
  {oncreate}
  {onretry}
  {ondelete}
  {wordle}
/>
