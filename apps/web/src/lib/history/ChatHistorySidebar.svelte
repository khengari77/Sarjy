<script lang="ts">
  import { getContext, tick } from 'svelte';
  import './history.css';
  import type { Conversation } from '../api';
  import { wordsFor } from '../chat/words';
  import ChatRowMenu from './ChatRowMenu.svelte';
  import DrawerCloseButton from '../ui/DrawerCloseButton.svelte';
  import { DRAWER_DISMISS_CONTEXT, type DismissOverlay } from '../ui/drawerCloseContext';
  import WordleEntry from '../wordle/WordleEntry.svelte';
  import { requestWordleOpen } from '../wordle/wordleOpen.svelte';
  import { deleteFocusIndex, focusAfterDelete, focusConfirmAction } from './deleteFlow';
  import HistoryEmpty from './HistoryEmpty.svelte';
  import HistoryFooter from './HistoryFooter.svelte';
  import HistorySearch from './HistorySearch.svelte';
  import { filterConversations } from './chatSearch';
  import { focusMenuItem, moveMenuFocus } from './menuNav';

  interface Props {
    conversations: Conversation[];
    current: string | null;
    busy: boolean;
    loading: boolean;
    error: string;
    retrying: boolean;
    /** The conversation whose call is live, if any. */
    callConversation: string | null;
    onselect: (id: string) => void;
    oncreate: () => void;
    onretry: () => void;
    /** Returns an empty string on success, or a delete failure code. */
    ondelete: (id: string) => Promise<string>;
    /** Returns an empty string on success, or a rename failure code. */
    onrename: (id: string, title: string) => Promise<string>;
  }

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
  }: Props = $props();

  let query = $state(''),
    menuOpenFor = $state<string | null>(null);
  let menuTrigger: HTMLButtonElement | null = null;
  let listElement = $state<HTMLElement | null>(null),
    menuElement = $state<HTMLElement | null>(null);
  let confirmingDelete = $state<string | null>(null),
    deletingId = $state<string | null>(null);
  let deleteError = $state('');
  let renaming = $state(false),
    savingRename = $state(false);

  const words = $derived(wordsFor());

  const filtered = $derived(filterConversations(conversations, query));
  const hasConversations = $derived(conversations.length > 0);
  const noMatches = $derived(hasConversations && filtered.length === 0);

  // Outside the shell (tests, other hosts) there is no overlay to dismiss.
  const dismissOverlay = getContext<DismissOverlay | undefined>(DRAWER_DISMISS_CONTEXT);

  function select(id: string) {
    closeMenu();
    onselect(id);
    void dismissOverlay?.('left');
  }

  function create() {
    oncreate();
    void dismissOverlay?.('left');
  }

  function closeMenu(restoreFocus = false) {
    const trigger = menuTrigger;
    menuOpenFor = null;
    menuTrigger = null;
    menuElement = null;
    confirmingDelete = null;
    deleteError = '';
    renaming = false;
    if (restoreFocus) void tick().then(() => trigger?.focus());
  }

  function toggleMenu(id: string, event: MouseEvent) {
    if (deletingId) return;
    if (menuOpenFor === id) {
      closeMenu();
      return;
    }
    menuTrigger = event.currentTarget as HTMLButtonElement;
    menuOpenFor = id;
    confirmingDelete = null;
    deleteError = '';
    // WAI-ARIA menu button: opening the menu moves focus to its first enabled
    // item, so Arrow keys and Enter act on the menu rather than the trigger.
    void tick().then(() => focusMenuItem(menuElement));
  }

  function onTriggerKeydown(id: string, event: KeyboardEvent) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    if (menuOpenFor === id) return;
    menuTrigger = event.currentTarget as HTMLButtonElement;
    menuOpenFor = id;
    confirmingDelete = null;
    deleteError = '';
    void tick().then(() => focusMenuItem(menuElement, event.key === 'ArrowUp'));
  }

  function onMenuKeydown(event: KeyboardEvent) {
    // While the name is being edited, Tab and the arrow keys belong to the text field and its buttons.
    if (renaming) return;
    if (event.key === 'Tab') {
      // An in-flight delete owns the menu: neither Tab nor Escape may drop it.
      if (deletingId) {
        event.preventDefault();
        return;
      }
      // Close first and let Tab continue from the trigger, so focus never
      // falls to <body> when the menu unmounts.
      menuTrigger?.focus();
      closeMenu();
      return;
    }
    if (moveMenuFocus(menuElement, event.key)) event.preventDefault();
  }

  function askDelete(id: string) {
    if (busy || deletingId || callConversation === id) return;
    confirmingDelete = id;
    deleteError = '';
    void tick().then(() => focusConfirmAction(menuElement));
  }

  function cancelDelete() {
    confirmingDelete = null;
    deleteError = '';
    void tick().then(() => menuTrigger?.focus());
  }

  async function confirmDelete() {
    if (!confirmingDelete || deletingId) return;
    const id = confirmingDelete;
    const focusIndex = deleteFocusIndex(
      filtered.map((chat) => chat.id),
      id,
    );
    deletingId = id;
    deleteError = '';
    const failure = await ondelete(id);
    deletingId = null;
    if (failure) {
      deleteError = failure === 'CONVERSATION_ACTIVE' ? words.deleteActive : words.deleteFailed;
      void tick().then(() => focusConfirmAction(menuElement));
      return;
    }
    closeMenu();
    void tick().then(() => focusAfterDelete(listElement, focusIndex));
  }

  // Dismiss on Escape (returning focus to the trigger) or on any outside
  // pointer interaction. Delete runs a confirmation step inside the menu.
  $effect(() => {
    if (!menuOpenFor) return;
    const onPointerDown = (event: PointerEvent) => {
      if (deletingId || savingRename) return;
      const target = event.target;
      if (!(target instanceof Node)) return;
      if (menuElement?.contains(target) || menuTrigger?.contains(target)) return;
      closeMenu();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // The menu always consumes Escape: the shell would otherwise close the whole dock that holds focus.
      event.preventDefault();
      event.stopPropagation();
      if (!deletingId && !savingRename) closeMenu(true);
    };
    document.addEventListener('pointerdown', onPointerDown, true);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown, true);
      document.removeEventListener('keydown', onKeyDown);
    };
  });
</script>

<div class="sidebar-inner chat-history" bind:this={listElement}>
  <DrawerCloseButton panel="left" />

  <button class="new-chat" disabled={busy} onclick={create}>
    <svg class="new-chat-icon" aria-hidden="true" viewBox="0 0 24 24" width="18" height="18" fill="none">
      <path d="M12 5.5v13M5.5 12h13" stroke="currentColor" stroke-width="2" stroke-linecap="round" />
    </svg>
    <span>New conversation</span>
  </button>

  <div class="wordle-quick-entry"><WordleEntry onopen={requestWordleOpen} /></div>

  <HistorySearch bind:query />

  <div class="history-head">
    <p class="sidebar-label section-label">RECENT</p>
  </div>

  {#if error}
    <div class="panel-error" role="alert" data-code={error}>
      <p>{retrying ? words.listRetrying : words.listError}</p>
      <button class="ghost-button" onclick={onretry}>Retry</button>
    </div>
  {:else if loading}
    <div class="skeleton" aria-busy="true" aria-label="Loading conversations">
      <span></span><span></span><span></span>
    </div>
  {:else if !hasConversations}
    <HistoryEmpty mode="empty" onclear={() => (query = '')} />
  {:else if noMatches}
    <HistoryEmpty mode="noMatches" onclear={() => (query = '')} />
  {:else}
    <nav class="chat-list" aria-label="Conversation list">
      {#each filtered as chat (chat.id)}
        <div class="chat-row" class:chosen={current === chat.id}>
          <button
            class="chat-item"
            class:chosen={current === chat.id}
            aria-current={current === chat.id ? 'page' : undefined}
            disabled={busy}
            onclick={() => select(chat.id)}
          >
            <svg class="chat-glyph" aria-hidden="true" viewBox="0 0 24 24" width="17" height="17" fill="none">
              <path
                d="M20.4 11.6a7.6 7.6 0 0 1-7.6 7.6H6.2L3.4 21.5v-9.9a7.6 7.6 0 0 1 7.6-7.6h1.8a7.6 7.6 0 0 1 7.6 7.6Z"
                stroke="currentColor"
                stroke-width="1.6"
                stroke-linejoin="round"
              />
            </svg>
            <span class="title" dir="auto">{chat.title}</span>
          </button>
          <button
            class="menu-toggle"
            type="button"
            aria-haspopup="menu"
            aria-expanded={menuOpenFor === chat.id}
            aria-label={'Conversation actions for ' + chat.title}
            onclick={(event) => toggleMenu(chat.id, event)}
            onkeydown={(event) => onTriggerKeydown(chat.id, event)}
          >
            ⋯
          </button>
          {#if menuOpenFor === chat.id}
            <div class="menu" role="menu" tabindex="-1" bind:this={menuElement} onkeydown={onMenuKeydown}>
              <ChatRowMenu
                {chat}
                {words}
                {busy}
                live={callConversation === chat.id}
                confirmingDelete={confirmingDelete === chat.id}
                deleting={deletingId === chat.id}
                {deleteError}
                bind:editing={renaming}
                bind:saving={savingRename}
                onaskdelete={() => askDelete(chat.id)}
                oncanceldelete={cancelDelete}
                onconfirmdelete={() => void confirmDelete()}
                onrename={(title) => onrename(chat.id, title)}
                onclose={() => closeMenu(true)}
              />
            </div>
          {/if}
        </div>
      {/each}
    </nav>
  {/if}

  <HistoryFooter />
</div>
