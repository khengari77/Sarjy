<script lang="ts">
  import {
    chatMemoryCopy,
    chatMemoryFailureText,
    choiceFor,
    effectiveModeText,
    followsDefault,
    loadChatMemory,
    modeDescription,
    modeLabel,
    saveChatMemory,
    type ChatMemoryChoice,
    type ChatMemoryState,
    type MemoryMode,
  } from './chatMemoryMode';

  interface Props {
    conversationId: string | null;
    /** Same finalised-turn signal the memory explorer refreshes on. */
    revision?: string;
    arabic?: boolean;
  }

  let { conversationId, revision = '', arabic = false }: Props = $props();

  const words = $derived(chatMemoryCopy(arabic));
  const MODES: readonly MemoryMode[] = ['off', 'ask', 'auto'];

  let memoryState = $state<ChatMemoryState | null>(null);
  let loading = $state(false);
  let saving = $state(false);
  let error = $state('');
  let lastKey = '';
  let loadedId: string | null | undefined = undefined;
  let generation = 0;

  const selected: ChatMemoryChoice | null = $derived(memoryState ? choiceFor(memoryState) : null);

  $effect(() => {
    const id = conversationId;
    const key = `${id ?? ''}:${revision}`;
    if (key === lastKey) return;
    lastKey = key;
    if (id !== loadedId) {
      loadedId = id;
      memoryState = null;
      error = '';
    }
    if (id) void load(id, ++generation);
  });

  async function load(id: string, run: number) {
    loading = true;
    try {
      const loaded = await loadChatMemory(id);
      if (run !== generation) return;
      memoryState = loaded;
      error = '';
    } catch {
      if (run !== generation) return;
      error = words.loadFailed;
    } finally {
      if (run === generation) loading = false;
    }
  }

  async function choose(choice: ChatMemoryChoice) {
    if (!conversationId || saving) return;
    // Drop any in-flight read so a stale mode cannot overwrite this choice.
    generation += 1;
    loading = false;
    saving = true;
    error = '';
    try {
      memoryState = await saveChatMemory(conversationId, choice);
    } catch (failure) {
      error = chatMemoryFailureText(failure, arabic);
    } finally {
      saving = false;
    }
  }
</script>

{#if conversationId}
  <section class="chat-memory-mode" data-testid="chat-memory-mode" aria-labelledby="chat-memory-mode-title">
    <header class="mode-head">
      <h3 id="chat-memory-mode-title">{words.title}</h3>
      {#if memoryState}
        <p class="mode-current" data-testid="chat-memory-effective" data-override={!followsDefault(memoryState)}>
          {words.current}<strong>{effectiveModeText(memoryState, arabic)}</strong>
        </p>
        <p class="mode-help">{modeDescription(memoryState.effective_memory_mode, arabic)}</p>
      {:else if loading}
        <p class="mode-help" role="status">{arabic ? 'جارٍ التحميل…' : 'Loading…'}</p>
      {/if}
    </header>

    <div class="mode-options" role="group" aria-label={words.title}>
      <button
        type="button"
        class="mode-button"
        data-choice="default"
        data-active={selected === 'default'}
        aria-pressed={selected === null ? undefined : selected === 'default'}
        disabled={saving}
        title={words.followHint}
        onclick={() => void choose('default')}
      >
        {words.follow}
      </button>
      {#each MODES as mode (mode)}
        <button
          type="button"
          class="mode-button"
          data-choice={mode}
          data-active={selected === mode}
          aria-pressed={selected === null ? undefined : selected === mode}
          disabled={saving}
          onclick={() => void choose(mode)}
        >
          {modeLabel(mode, arabic)}
        </button>
      {/each}
    </div>

    <p class="mode-scope">{words.scope}</p>
    {#if saving}
      <p class="mode-help" role="status">{words.saving}</p>
    {/if}
    {#if error}
      <p class="mode-error" role="status" data-testid="chat-memory-error">{error}</p>
    {/if}
  </section>
{/if}

<style>
  .chat-memory-mode {
    display: flex;
    flex-direction: column;
    gap: 8px;
    padding: 10px 12px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-control);
    background: color-mix(in srgb, var(--orb-memory) 7%, transparent);
  }

  .mode-head {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .mode-head h3 {
    margin: 0;
    font-size: 13px;
    letter-spacing: 0.02em;
  }

  .mode-current,
  .mode-help,
  .mode-scope {
    margin: 0;
    font-size: 12px;
    line-height: 1.45;
    color: var(--text-muted);
  }

  .mode-current strong {
    color: var(--text-primary);
    font-weight: 600;
  }

  .mode-options {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }

  .mode-button {
    font: inherit;
    font-size: 13px;
    flex: 1 1 auto;
    min-height: var(--control-height);
    min-width: 44px;
    padding: 0 10px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--text-muted);
    cursor: pointer;
  }

  .mode-button:hover:not(:disabled) {
    background: var(--surface-hover);
    color: var(--text-primary);
  }

  .mode-button[data-active='true'] {
    background: var(--surface-raised);
    color: var(--accent-text);
    border-color: var(--accent-text);
  }

  .mode-button:disabled {
    cursor: progress;
    opacity: 0.7;
  }

  .mode-error {
    margin: 0;
    font-size: 12px;
    color: var(--text-primary);
  }
</style>
