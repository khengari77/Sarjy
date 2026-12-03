<script lang="ts">
  import { onMount, tick } from 'svelte';
  import type { Words } from '../chat/words';

  let {
    words,
    chatId,
    title,
    saving,
    error,
    oncancel,
    onsave,
  }: {
    words: Words;
    chatId: string;
    title: string;
    saving: boolean;
    error: string;
    oncancel: () => void;
    /** Called with the trimmed title; never with an empty one. */
    onsave: (title: string) => void;
  } = $props();

  let value = $state('');
  let input = $state<HTMLInputElement | null>(null);
  const trimmed = $derived(value.trim());
  const inputId = $derived(`rename-${chatId}`);

  onMount(() => {
    value = title;
    // Start with the whole old name selected, so typing replaces it.
    void tick().then(() => {
      input?.focus();
      input?.select();
    });
  });

  // A failed save re-enables the field: hand focus back so the user can correct it or retry.
  $effect(() => {
    if (!saving && error) void tick().then(() => input?.focus());
  });

  function submit(event: SubmitEvent) {
    event.preventDefault();
    if (trimmed && !saving) onsave(trimmed);
  }
</script>

<form class="menu-confirm rename-form" aria-label={words.renameLabel} onsubmit={submit}>
  <label class="menu-confirm-title" for={inputId}>{words.renameLabel}</label>
  <input
    id={inputId}
    bind:this={input}
    bind:value
    maxlength="120"
    autocomplete="off"
    spellcheck="false"
    dir="auto"
    readonly={saving}
  />
  <div class="menu-actions">
    <button
      type="button"
      aria-disabled={saving ? 'true' : undefined}
      onclick={() => {
        if (!saving) oncancel();
      }}
    >
      {words.cancel}
    </button>
    <button type="submit" disabled={saving || !trimmed}>
      {saving ? words.renameSaving : words.renameSave}
    </button>
  </div>
  {#if error}
    <p class="menu-error" role="alert">{error}</p>
  {/if}
</form>
