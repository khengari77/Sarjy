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
  import Segmented from '../ui/Segmented.svelte';

  interface Props {
    conversationId: string | null;
    /** Same finalised-turn signal the memory explorer refreshes on. */
    revision?: string;
  }

  let { conversationId, revision = '' }: Props = $props();

  const words = $derived(chatMemoryCopy());
  const MODES: readonly MemoryMode[] = ['off', 'ask', 'auto'];

  let memoryState = $state<ChatMemoryState | null>(null);
  let loading = $state(false);
  let saving = $state(false);
  let error = $state('');
  let lastKey = '';
  let loadedId: string | null | undefined = undefined;
  let generation = 0;

  const selected: ChatMemoryChoice | null = $derived(memoryState ? choiceFor(memoryState) : null);
  const CHOICES: readonly ChatMemoryChoice[] = ['default', ...MODES];
  const options = $derived(
    CHOICES.map((choice) =>
      choice === 'default'
        ? { value: choice, label: words.follow, ariaLabel: words.followName, title: words.followHint }
        : { value: choice, label: modeLabel(choice) },
    ),
  );

  function pick(value: string) {
    const choice = CHOICES.find((candidate) => candidate === value);
    if (choice) void choose(choice);
  }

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
      error = chatMemoryFailureText(failure);
    } finally {
      saving = false;
    }
  }
</script>

{#if conversationId}
  <section class="chat-memory-mode" data-testid="chat-memory-mode" aria-labelledby="chat-memory-mode-title">
    <!-- One compact row: the title and the choices; the current mode in one short line below. -->
    <div class="mode-row">
      <h3 id="chat-memory-mode-title">{words.title}</h3>
      <div class="mode-options">
        <Segmented {options} {selected} label={words.title} disabled={saving} fill onselect={pick} />
      </div>
    </div>
    {#if memoryState}
      <p class="mode-current" data-testid="chat-memory-effective" data-override={!followsDefault(memoryState)}>
        {words.current}<strong>{effectiveModeText(memoryState)}</strong>. {modeDescription(
          memoryState.effective_memory_mode,
        )}
      </p>
    {:else if loading}
      <p class="mode-help" role="status">Loading…</p>
    {/if}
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
    border-radius: var(--radius-control);
    background: color-mix(in srgb, var(--text-muted) 7%, transparent);
  }

  .mode-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 6px 12px;
  }

  .mode-options {
    flex: 1 1 260px;
    min-width: 0;
  }

  .mode-row h3 {
    margin: 0;
    font-size: var(--text-sm);
    letter-spacing: 0.02em;
  }

  .mode-current,
  .mode-help {
    margin: 0;
    font-size: var(--text-xs);
    line-height: 1.45;
    color: var(--text-muted);
  }

  .mode-current strong {
    color: var(--text-primary);
    font-weight: 600;
  }

  .mode-error {
    margin: 0;
    font-size: var(--text-xs);
    color: var(--text-primary);
  }
</style>
