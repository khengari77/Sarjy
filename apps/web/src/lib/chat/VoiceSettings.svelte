<script lang="ts">
  import type { VoiceOption } from '../api';
  import { friendlyVoiceError } from '../audio/livekitAdapter';
  import type { MemoryControl, MemoryMode } from '../commands/commandStore';
  import { loadUsage, nearLimit, usageText, type Usage } from './usage';
  import { wordsFor } from './words';
  import { voiceStatus, voiceStatusText } from './voice-state';

  let {
    voices,
    voiceId = $bindable(''),
    voiceSearch = $bindable(''),
    nextVoicePage,
    voiceLoading,
    voiceError,
    voiceSaving,
    settingsError,
    live,
    selectedVoice,
    sessionVoice,
    confirmedVoice = null,
    speakingSpeed,
    captionsVisible,
    memory,
    onsearch,
    onloadmore,
    onremember,
    onspeed,
    ontoggleCaptions,
    onmemorymode,
  }: {
    voices: VoiceOption[];
    voiceId?: string;
    voiceSearch?: string;
    nextVoicePage: string | null;
    voiceLoading: boolean;
    voiceError: string;
    voiceSaving: boolean;
    settingsError: string;
    live: boolean;
    selectedVoice: VoiceOption | null;
    sessionVoice: VoiceOption | null;
    confirmedVoice?: VoiceOption | null;
    speakingSpeed: number;
    captionsVisible: boolean;
    memory: MemoryControl;
    onsearch: () => void;
    onloadmore: () => void;
    onremember: () => void;
    onspeed: (speed: number) => Promise<boolean>;
    ontoggleCaptions: () => void;
    onmemorymode: (mode: MemoryMode) => void;
  } = $props();

  const words = $derived(wordsFor());
  const MEMORY_MODES = $derived<{ mode: MemoryMode; label: string }[]>([
    { mode: 'off', label: words.memoryModeOff },
    { mode: 'ask', label: words.memoryModeAsk },
    { mode: 'auto', label: words.memoryModeAuto },
  ]);

  // Mirrors the server contract (SPEAKING_SPEED_MIN/MAX/STEP). The server still
  // validates every write; this only decides which options the picker offers.
  const SPEEDS = [0.8, 0.9, 1, 1.1, 1.2];

  const status = $derived(
    voiceStatus({ selected: selectedVoice, session: sessionVoice, confirmed: confirmedVoice, live }),
  );
  const statusText = $derived(
    voiceStatusText({ selected: selectedVoice, session: sessionVoice, confirmed: confirmedVoice, live }),
  );

  // Mounted each time the drawer's controls panel opens, so this refreshes on open.
  let usage = $state<Usage | null>(null);
  $effect(() => {
    let cancelled = false;
    void loadUsage().then((value) => {
      if (!cancelled) usage = value;
    });
    return () => {
      cancelled = true;
    };
  });

  let speedSaving = $state(false);
  let speedError = $state('');

  async function changeSpeed(event: Event) {
    const speed = Number((event.currentTarget as HTMLSelectElement).value);
    speedSaving = true;
    speedError = '';
    try {
      if (!(await onspeed(speed))) {
        speedError = 'Speaking speed could not be saved. Nothing changed.';
      }
    } finally {
      speedSaving = false;
    }
  }
</script>

<div class="sidebar-inner">
  {#if usage?.enabled}
    <section class="panel-block usage-block">
      <h2 id="usage-label" class="section-label">Usage</h2>
      <meter
        class="usage-meter"
        min="0"
        max="100"
        high={80}
        value={usage.percent_used}
        aria-labelledby="usage-label"
        aria-describedby="usage-text"
      ></meter>
      <small class="muted-text" id="usage-text">{usageText(usage)}</small>
      {#if nearLimit(usage)}
        <p class="voice-error" role="status">You're close to your limit.</p>
      {/if}
    </section>
  {/if}
  <section class="panel-block">
    <h2 class="section-label">Voice</h2>
    <p class="voice-status" data-voice-status={status}>{statusText}</p>
    <form
      class="voice-search"
      onsubmit={(event) => {
        event.preventDefault();
        onsearch();
      }}
    >
      <input
        aria-label="Search voices"
        bind:value={voiceSearch}
        maxlength="120"
        placeholder="Search by voice name or language"
      />
      <button type="submit" class="ghost-button" disabled={voiceLoading}> Find voices </button>
    </form>
    <label class="field-label" for="assistant-voice">Choose voice</label>
    <select id="assistant-voice" bind:value={voiceId} disabled={voiceSaving} onchange={onremember}>
      <option value="">Server default voice</option>
      {#if voiceId && !voices.some((voice) => voice.id === voiceId)}
        <option value={voiceId}>Saved voice (reload list)</option>
      {/if}
      {#each voices as voice (voice.id)}
        <option value={voice.id}>{voice.name}{voice.languages?.length ? ' · ' + voice.languages.join(', ') : ''}</option
        >
      {/each}
    </select>
    {#if nextVoicePage}
      <button class="ghost-button" disabled={voiceLoading} onclick={onloadmore}> Load more </button>
    {/if}
    {#if voiceSaving}
      <small class="muted-text">Saving voice selection…</small>
    {/if}
    {#if voiceError}
      <p class="voice-error" role="status">{friendlyVoiceError(voiceError)}</p>
    {/if}
    {#if settingsError}
      <p class="voice-error" role="alert">{friendlyVoiceError(settingsError)}</p>
    {/if}
    {#if voices.length === 0 && !voiceLoading && !voiceError}
      <small class="muted-text">
        {#if voiceId}
          The saved voice is not in the loaded list. Load voices to confirm its name.
        {:else}
          The default voice will be used. Load voices to choose a different one.
        {/if}
      </small>
    {/if}
    <small class="muted-text">
      A new voice takes over from Sarjy's next reply, during a call too. Language labels do not guarantee pronunciation
      quality.
    </small>
  </section>

  <section class="panel-block">
    <h2 class="section-label">Speed</h2>
    <label class="field-label" for="assistant-speed">Speaking speed</label>
    <select
      id="assistant-speed"
      value={speakingSpeed}
      disabled={speedSaving}
      onchange={changeSpeed}
      aria-describedby="assistant-speed-note"
    >
      {#each SPEEDS as speed (speed)}
        <option value={speed}>{speed.toFixed(1)}×</option>
      {/each}
    </select>
    <small class="muted-text" id="assistant-speed-note"> Speed applies to the next turn in the call. </small>
    {#if speedSaving}
      <small class="muted-text">Saving speed…</small>
    {/if}
    {#if speedError}
      <p class="voice-error" role="alert">{speedError}</p>
    {/if}
  </section>

  <section class="panel-block">
    <h2 class="section-label">{words.memoryMode}</h2>
    <span class="field-label" id="memory-mode-label"> Memory capture </span>
    <div class="segmented-control" role="group" aria-labelledby="memory-mode-label">
      {#each MEMORY_MODES as option (option.mode)}
        <button
          type="button"
          class="segmented-button"
          data-active={memory.mode === option.mode}
          aria-pressed={memory.mode === option.mode}
          disabled={memory.saving}
          onclick={() => onmemorymode(option.mode)}
        >
          {option.label}
        </button>
      {/each}
    </div>
    <small class="muted-text">{words.memoryModeNote}</small>
    {#if memory.error}
      <p class="voice-error" role="alert">{memory.error}</p>
    {/if}
  </section>

  <section class="panel-block">
    <h2 class="section-label">Display</h2>
    <label class="toggle-row">
      <input type="checkbox" checked={captionsVisible} onchange={ontoggleCaptions} />
      <span>Show captions</span>
    </label>
    <small class="muted-text">
      Live captions appear on the stage; they do not change the voice or what the assistant hears.
    </small>
  </section>
</div>

<style>
  .usage-meter {
    width: 100%;
    height: 8px;
    border-radius: var(--radius-pill);
    background: var(--surface-elevated);
    border: 1px solid var(--border-subtle);
    accent-color: var(--accent);
  }
</style>
