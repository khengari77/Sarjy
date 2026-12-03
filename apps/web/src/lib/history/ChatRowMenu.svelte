<script lang="ts">
  import type { Conversation } from '../api';
  import type { Words } from '../chat/words';
  import DeleteConfirm from './DeleteConfirm.svelte';
  import RenameForm from './RenameForm.svelte';

  /**
   * The items of one chat's menu: Rename (#42) and Delete, or the open rename field, or the delete confirmation.
   * The sidebar owns the menu itself (focus, dismissal) and the delete flow; the rename flow lives here.
   */
  let {
    chat,
    words,
    busy,
    live,
    confirmingDelete,
    deleting,
    deleteError,
    editing = $bindable(false),
    saving = $bindable(false),
    onaskdelete,
    oncanceldelete,
    onconfirmdelete,
    onrename,
    onclose,
  }: {
    chat: Conversation;
    words: Words;
    busy: boolean;
    /** This chat's call is live: it cannot be deleted, but it can be renamed. */
    live: boolean;
    confirmingDelete: boolean;
    deleting: boolean;
    deleteError: string;
    editing?: boolean;
    saving?: boolean;
    onaskdelete: () => void;
    oncanceldelete: () => void;
    onconfirmdelete: () => void;
    /** Returns an empty string on success, or a failure code. */
    onrename: (title: string) => Promise<string>;
    /** Close the menu and give focus back to its trigger. */
    onclose: () => void;
  } = $props();

  let renameError = $state('');

  function startRename() {
    if (busy) return;
    renameError = '';
    editing = true;
  }

  async function save(title: string) {
    if (saving) return;
    if (title === chat.title) {
      onclose();
      return;
    }
    saving = true;
    renameError = '';
    const failure = await onrename(title);
    saving = false;
    if (failure) {
      renameError = words.renameFailed;
      return;
    }
    onclose();
  }
</script>

{#if confirmingDelete}
  <DeleteConfirm {words} {busy} {deleting} error={deleteError} oncancel={oncanceldelete} onconfirm={onconfirmdelete} />
{:else if editing}
  <RenameForm
    {words}
    chatId={chat.id}
    title={chat.title}
    {saving}
    error={renameError}
    oncancel={onclose}
    onsave={(title) => void save(title)}
  />
{:else}
  <button role="menuitem" disabled={busy} onclick={startRename}>{words.rename}</button>
  <button
    role="menuitem"
    disabled={busy}
    aria-disabled={live ? 'true' : undefined}
    aria-describedby={live ? `delete-active-${chat.id}` : undefined}
    onclick={onaskdelete}
  >
    {words.delete}
  </button>
  {#if live}
    <p id={`delete-active-${chat.id}`} role="none">{words.deleteActive}</p>
  {/if}
{/if}
