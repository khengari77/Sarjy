<script lang="ts">
  import type { Conversation } from '../api';
  import ChatHistorySidebar from '../history/ChatHistorySidebar.svelte';

  let {
    conversations,
    current,
    busy,
    loading,
    error,
    retrying,
    callConversation,
    onselect,
    oncreate,
    onretry,
    ondelete,
    onrename,
  }: {
    conversations: Conversation[];
    current: string | null;
    busy: boolean;
    loading: boolean;
    error: string;
    retrying: boolean;
    callConversation: string | null;
    onselect: (id: string) => void;
    oncreate: () => void;
    onretry: () => void;
    ondelete: (id: string) => Promise<string>;
    onrename: (id: string, title: string) => Promise<string>;
  } = $props();
</script>

<ChatHistorySidebar
  {conversations}
  {current}
  {busy}
  {loading}
  {error}
  {retrying}
  {callConversation}
  {onselect}
  {oncreate}
  {onretry}
  {ondelete}
  {onrename}
/>
