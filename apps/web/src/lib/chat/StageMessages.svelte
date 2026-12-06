<script lang="ts">
  import { tick } from 'svelte';
  import type { Turn } from '../api';
  import type { ProvisionalTranscript } from '../voice/connection';
  import TranscriptPanel from './TranscriptPanel.svelte';

  /**
   * The phone chat screen (≤655px, where the 328px drawer would cover more than half the screen): the conversation's
   * messages on the stage itself, above the compact orb, instead of only in the drawer's Transcript tab. It renders the
   * same TranscriptPanel (bubbles variant), so the turns and "Why this answer" come from one place. Wider screens hide
   * it (chat.css) and keep today's orb-centred stage.
   *
   * The list stays pinned to the newest message: a new turn or a growing live line scrolls it down, unless the user
   * has scrolled up to read, which leaves it where it is.
   */
  let {
    conversationId,
    turns,
    provisional = null,
  }: {
    conversationId: string | null;
    turns: Turn[];
    provisional?: ProvisionalTranscript | null;
  } = $props();

  /** Within this distance of the bottom the list counts as following the newest message. */
  const FOLLOW_SLACK_PX = 48;

  let scroller = $state<HTMLElement | null>(null);
  let following = true;
  let shownConversation: string | null = null;

  function onscroll() {
    if (!scroller) return;
    following = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= FOLLOW_SLACK_PX;
  }

  function toNewest() {
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
  }

  // The list is hidden above 655px; when it appears (a phone turned from landscape to portrait), changes size or its
  // content grows, a list that was following the newest message shows it again instead of stopping short of it.
  $effect(() => {
    const element = scroller;
    if (!element) return;
    const observer = new ResizeObserver(() => {
      if (following) toNewest();
    });
    observer.observe(element);
    // The content too: it can grow after the first scroll (a reply arriving, a font or a receipt button loading).
    if (element.firstElementChild) observer.observe(element.firstElementChild);
    return () => observer.disconnect();
  });

  $effect(() => {
    // Track what can grow the list: a new turn, a new chat, the live line.
    void turns.length;
    void turns.at(-1)?.text;
    void provisional?.text;
    const chatChanged = conversationId !== shownConversation;
    shownConversation = conversationId;
    if (chatChanged) following = true;
    if (!following) return;
    void tick().then(toNewest);
  });
</script>

<div class="stage-messages" bind:this={scroller} {onscroll} data-testid="stage-messages">
  <TranscriptPanel {conversationId} {turns} tools={[]} {provisional} variant="stage" />
</div>
