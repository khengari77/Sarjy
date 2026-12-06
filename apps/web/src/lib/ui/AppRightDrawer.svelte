<script lang="ts">
  import type { Turn, VoiceOption } from '../api';
  import TranscriptPanel from '../chat/TranscriptPanel.svelte';
  import type { ProvisionalTranscript } from '../voice/connection';
  import VoiceSettings from '../chat/VoiceSettings.svelte';
  import ToneSetting from '../chat/ToneSetting.svelte';
  import type { ToneControl } from '../commands/tone';
  import ResetAccountSection from '../account/ResetAccountSection.svelte';
  import type { CatalogState } from '../voice/catalog';
  import type { MemoryControl, MemoryMode } from '../commands/commandStore';
  import RightDrawer from './RightDrawer.svelte';

  interface Props {
    conversationId: string | null;
    catalog: CatalogState;
    selectedVoice: VoiceOption | null;
    sessionVoice: VoiceOption | null;
    confirmedVoice?: VoiceOption | null;
    live: boolean;
    speakingSpeed: number;
    captionsVisible: boolean;
    memory: MemoryControl;
    /** The wheel-of-emotions tone control; shown only while the server offers tones. */
    tone: ToneControl;
    turns: Turn[];
    provisional?: ProvisionalTranscript | null;
    tools: { id: string; name: string; result: unknown }[];
    activeTab?: 'controls' | 'transcript';
    onsearch: () => void;
    onloadmore: () => void;
    onremember: () => void;
    onspeed: (speed: number) => Promise<boolean>;
    ontoggleCaptions: () => void;
    onmemorymode: (mode: MemoryMode) => void;
  }

  let {
    conversationId,
    catalog,
    selectedVoice,
    sessionVoice,
    confirmedVoice = null,
    live,
    speakingSpeed,
    captionsVisible,
    memory,
    tone,
    turns,
    provisional = null,
    tools,
    activeTab = $bindable('controls'),
    onsearch,
    onloadmore,
    onremember,
    onspeed,
    ontoggleCaptions,
    onmemorymode,
  }: Props = $props();
</script>

<RightDrawer bind:activeTab>
  {#snippet transcriptPanel()}
    <TranscriptPanel {conversationId} {turns} {provisional} {tools} />
  {/snippet}
  {#snippet voicePanel()}
    <VoiceSettings
      voices={catalog.voices}
      bind:voiceId={catalog.voiceId}
      bind:voiceSearch={catalog.search}
      nextVoicePage={catalog.nextPage}
      voiceLoading={catalog.loading}
      voiceError={catalog.error}
      voiceSaving={catalog.saving}
      settingsError={catalog.settingsError}
      {live}
      {selectedVoice}
      {sessionVoice}
      {confirmedVoice}
      {speakingSpeed}
      {captionsVisible}
      {memory}
      {onsearch}
      {onloadmore}
      {onremember}
      {onspeed}
      {ontoggleCaptions}
      {onmemorymode}
    />
    <ToneSetting {tone} />
    <!-- Settings order (U3): Voice, Speech, Memory, Display, Tone, then Account (usage and Reset account) last. -->
    <ResetAccountSection {live} />
  {/snippet}
</RightDrawer>
