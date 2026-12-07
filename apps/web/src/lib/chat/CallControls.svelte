<script lang="ts">
  import type { SessionConfig } from '../api';
  import HangUp from '../ui/icons/HangUp.svelte';
  import Mic from '../ui/icons/Mic.svelte';
  import MicOff from '../ui/icons/MicOff.svelte';
  import Stop from '../ui/icons/Stop.svelte';
  import type { Words } from './words';

  let {
    live,
    connecting,
    busy,
    muted,
    connectionLost,
    canInterrupt,
    cleanupRequired,
    words,
    onend,
    onretrycleanup,
    oncancel,
    ontoggle,
    oninterrupt,
  }: {
    live: SessionConfig | null;
    connecting: boolean;
    busy: boolean;
    muted: boolean;
    connectionLost: boolean;
    canInterrupt: boolean;
    cleanupRequired: boolean;
    words: Words;
    onend: () => void;
    onretrycleanup: () => void;
    oncancel: () => void;
    ontoggle: () => void;
    oninterrupt: () => void;
  } = $props();

  const muteLabel = $derived(muted ? words.unmute : words.mute);
</script>

<div class="controls">
  {#if connecting}
    <button class="ghost-button" onclick={oncancel}>{words.cancelConnecting}</button>
  {:else if live}
    <button
      class="icon-action has-tooltip"
      data-tooltip="center"
      type="button"
      aria-label={muteLabel}
      disabled={busy || connectionLost}
      onclick={ontoggle}
    >
      {#if muted}<MicOff />{:else}<Mic />{/if}
    </button>
    <button
      class="icon-action has-tooltip"
      data-tooltip="center"
      type="button"
      aria-label={words.interrupt}
      disabled={busy || !canInterrupt}
      onclick={oninterrupt}
    >
      <Stop />
    </button>
    <button
      class="icon-action danger has-tooltip"
      data-tooltip="center"
      type="button"
      aria-label={words.end}
      disabled={busy}
      onclick={onend}
    >
      <HangUp />
    </button>
  {:else}
    {#if cleanupRequired}
      <button class="ghost-button" disabled={busy} onclick={onretrycleanup}>{words.retryCleanup}</button>
    {/if}
  {/if}
</div>
