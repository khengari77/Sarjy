<script lang="ts">
  import type { VoiceOption } from '../api';
  import { friendlyVoiceError } from '../audio/livekitAdapter';
  import type { MemoryControl, MemoryMode } from '../commands/commandStore';
  import { wordsFor } from './words';
  import { voiceStatus, voiceStatusText } from './voice-state';
  import Segmented from '../ui/Segmented.svelte';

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
  const MEMORY_MODES = $derived<{ value: MemoryMode; label: string }[]>([
    { value: 'off', label: words.memoryModeOff },
    { value: 'ask', label: words.memoryModeAsk },
    { value: 'auto', label: words.memoryModeAuto },
  ]);

  function chooseMemoryMode(value: string) {
    const option = MEMORY_MODES.find((candidate) => candidate.value === value);
    if (option) onmemorymode(option.value);
  }

  // Mirrors the server contract (SPEAKING_SPEED_MIN/MAX/STEP). The server still
  // validates every write; this only decides which options the picker offers.
  const SPEEDS = [0.8, 0.9, 1, 1.1, 1.2];

  const status = $derived(
    voiceStatus({ selected: selectedVoice, session: sessionVoice, confirmed: confirmedVoice, live }),
  );
  const statusText = $derived(
    voiceStatusText({ selected: selectedVoice, session: sessionVoice, confirmed: confirmedVoice, live }),
  );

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
      <option value="">Default voice</option>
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
          Your saved voice isn't in this list. Find voices to see its name.
        {:else}
          Sarjy uses the default voice. Find voices to pick another.
        {/if}
      </small>
    {/if}
    <small class="muted-text"> A new voice takes over from Sarjy's next reply, during a call too. </small>
  </section>

  <section class="panel-block">
    <h2 class="section-label">Speech</h2>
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
    <span class="field-label" id="memory-mode-label"> Saving new facts </span>
    <Segmented
      options={MEMORY_MODES}
      selected={memory.mode}
      labelledby="memory-mode-label"
      disabled={memory.saving}
      onselect={chooseMemoryMode}
    />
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
    <small class="muted-text"> Captions show on the stage. They don't change what Sarjy hears. </small>
  </section>
</div>
