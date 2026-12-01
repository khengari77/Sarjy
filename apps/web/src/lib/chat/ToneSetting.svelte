<script lang="ts">
  import { onMount } from 'svelte';
  import { loadToneOffer, sectorLabel, toneLabel, type ToneControl, type ToneOffer } from '../commands/tone';

  let { tone, arabic }: { tone: ToneControl; arabic: boolean } = $props();

  // The server decides which tones exist and whether they are on (PERSONA_ENABLED); hidden until it says so.
  let offer = $state<ToneOffer | null>(null);
  onMount(() => {
    void loadToneOffer().then((value) => (offer = value));
  });

  function change(event: Event) {
    const value = (event.currentTarget as HTMLSelectElement).value;
    void tone.set(value === '' ? null : value);
  }
</script>

{#if offer?.enabled}
  <div class="tone-setting" dir={arabic ? 'rtl' : 'ltr'}>
    <section class="panel-block">
      <h2>Tone</h2>
      <label class="field-label" for="assistant-tone">How Sarjy talks</label>
      <select
        id="assistant-tone"
        value={tone.tone ?? ''}
        disabled={tone.saving}
        onchange={change}
        aria-describedby="assistant-tone-note"
      >
        <option value="">Sarjy's own (playful)</option>
        {#each offer.groups as group (group.sector)}
          <optgroup label={sectorLabel(group.sector)}>
            {#each group.tones as name (name)}
              <option value={name}>{toneLabel(name)}</option>
            {/each}
          </optgroup>
        {/each}
      </select>
      <small class="muted-text" id="assistant-tone-note">
        From the wheel of emotions; applies from the next reply. You can also say "be more critical" or "be yourself
        again".
      </small>
      {#if tone.saving}
        <small class="muted-text">Saving tone…</small>
      {/if}
      {#if tone.error}
        <p class="voice-error" role="alert">{tone.error}</p>
      {/if}
    </section>
  </div>
{/if}

<style>
  /* VoiceSettings' wrapper fills the drawer (min-height: 100%), so this section follows it with the same padding. */
  .tone-setting {
    padding: 0 16px 18px;
  }
</style>
