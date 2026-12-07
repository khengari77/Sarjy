<script lang="ts">
  import { getContext, tick } from 'svelte';
  import type { Turn } from '../api';
  import type { OrbPresentation } from '../orb/orbState';
  import VoiceOrb from '../orb/VoiceOrb.svelte';
  import CaptionBubble from './CaptionBubble.svelte';
  import StageMessages from './StageMessages.svelte';
  import type { Words } from './words';
  import type { ProvisionalTranscript } from '../voice/connection';
  import type { VoiceGreeting } from '../voice/greeting';
  import type { PendingIntent } from './intent';

  // "Tap the orb" on a touch screen, "Click the orb" with a mouse. Read after hydration, so the server's text and
  // the first client render match; only the words change, never the markup.
  let touch = $state(false);
  $effect(() => {
    const coarse = window.matchMedia('(pointer: coarse)');
    touch = coarse.matches;
    const update = (event: MediaQueryListEvent) => (touch = event.matches);
    coarse.addEventListener('change', update);
    return () => coarse.removeEventListener('change', update);
  });

  let {
    presentation,
    micLevel,
    outputLevel,
    live,
    connecting,
    connectionLost,
    voiceErrorCode,
    voiceErrorText,
    audioBlocked,
    pendingIntent = null,
    turns,
    conversationId = null,
    provisional = null,
    greeting = null,
    captionsVisible,
    waitingAfterGreeting = false,
    slowConnect = false,
    busy,
    words,
    returning = false,
    learnedKey = null,
    onretrymic,
    onreconnect,
    onend,
    onenableaudio,
    onorb,
    ontranscript,
    oncancelintent,
    onconfirmintent,
  }: {
    presentation: OrbPresentation;
    micLevel: number;
    outputLevel: number;
    live: boolean;
    connecting: boolean;
    connectionLost: boolean;
    voiceErrorCode: string;
    voiceErrorText: string;
    audioBlocked: boolean;
    pendingIntent?: PendingIntent;
    turns: Turn[];
    /** The open chat, for the phone message list's "Why this answer" receipts. */
    conversationId?: string | null;
    provisional?: ProvisionalTranscript | null;
    greeting?: VoiceGreeting | null;
    captionsVisible: boolean;
    /** Adaptive greeting: the clip ended and Sarjy is still connecting. */
    waitingAfterGreeting?: boolean;
    /** Adaptive greeting: still connecting well after the clip ended. */
    slowConnect?: boolean;
    busy: boolean;
    words: Words;
    returning?: boolean;
    /** The id of a memory Sarjy has just saved (`learnedPulseKey`); each new id plays the orb's ring once. */
    learnedKey?: string | null;
    onretrymic: () => void;
    onreconnect: () => void;
    onend: () => void;
    onenableaudio: () => void;
    onorb: () => void;
    /** Opens the right drawer on its Transcript tab; `opener` receives focus back. */
    ontranscript: (opener: HTMLElement) => void;
    oncancelintent: () => void;
    onconfirmintent: () => void;
  } = $props();

  const idleHero = $derived(!live && !connecting && !turns.length && !provisional && !greeting);
  // The transcript stays reachable whenever there is, or could soon be, text.
  // The phone chat screen (≤655px, chat.css) lists the messages above a compact orb once the chat has any.
  const hasMessages = $derived(turns.length > 0 || provisional !== null);
  const showBubble = $derived(live || connecting || turns.length > 0 || provisional !== null || greeting !== null);
  const hasNotice = $derived(Boolean(voiceErrorText) || (connectionLost && live) || audioBlocked);
  const statusText = $derived(presentation.statusLabel.en);
  const stageStatusText = $derived(
    connectionLost
      ? words.offline
      : live && presentation.effectivePhase === 'connecting'
        ? words.reconnecting
        : !live && slowConnect
          ? words.slowConnect
          : !live && waitingAfterGreeting
            ? words.almostReady
            : statusText,
  );

  // The shell owns the modal layer; this dialog is moved into its region so it
  // is never inside the inert stage (see AppShell's `stageDialogOpen`).
  const dialogRegion = getContext<(() => HTMLElement | null) | undefined>('shell-dialog-region');

  function portal(node: HTMLElement) {
    const target = dialogRegion?.();
    if (!target) return;
    target.appendChild(node);
    return {
      destroy() {
        node.remove();
      },
    };
  }

  // The only Escape handler for the dialog: the shell yields Escape while
  // `stageDialogOpen`, and a window listener fires wherever focus is. Keeping
  // it off the dialog element avoids one keypress cancelling twice.
  function onDialogEscape(event: KeyboardEvent) {
    if (event.key === 'Escape') oncancelintent();
  }

  let switchCancel: HTMLButtonElement | undefined = $state();

  $effect(() => {
    if (!pendingIntent) return;
    // A drawer may have been open when this dialog was requested; the shell
    // hands off modal ownership asynchronously, so focus once that settles.
    void tick().then(() => switchCancel?.focus());
  });
</script>

<svelte:window onkeydown={pendingIntent ? onDialogEscape : undefined} />

<section
  class="voice-stage"
  data-live={live}
  data-call={live || connecting}
  data-idle={idleHero}
  data-messages={hasMessages}
>
  <svg class="stage-waves" viewBox="0 0 1440 900" preserveAspectRatio="none" aria-hidden="true" focusable="false">
    <path class="wave wave-primary" d="M-40 560 C 220 470 420 650 720 610 S 1180 470 1480 545" />
    <path class="wave wave-accent" d="M-40 615 C 240 530 460 735 760 670 S 1200 525 1480 600" />
  </svg>

  {#if pendingIntent}
    <div class="confirm-scrim" role="presentation" use:portal>
      <div class="confirm-dialog" role="dialog" aria-modal="true" tabindex="-1" aria-labelledby="switch-title">
        <h2 id="switch-title">End the current voice session?</h2>
        <p>
          {pendingIntent.type === 'create'
            ? 'Starting a new conversation ends the live call. The transcript stays saved.'
            : 'Switching conversations ends the live call. The transcript stays saved.'}
        </p>
        <div class="confirm-actions">
          <button class="ghost-button" bind:this={switchCancel} onclick={oncancelintent}> Cancel </button>
          <button class="primary-button" onclick={onconfirmintent}>
            {pendingIntent.type === 'create' ? 'End & start' : 'End & switch'}
          </button>
        </div>
      </div>
    </div>
  {/if}

  {#if live}
    <h1 class="sr-only">{words.conversationTitle}</h1>
  {/if}

  {#if hasMessages}
    <StageMessages {conversationId} {turns} {provisional} />
  {/if}

  <div class="orb-zone">
    <div class="orb-block">
      {#if idleHero}
        <h1 class="hero-title">{returning ? words.welcomeBack : words.title}</h1>
      {/if}
      <div class="orb-wrap" style:--orb-glow-color={presentation.primaryColor}>
        <span class="orb-glow" aria-hidden="true"></span>
        {#if learnedKey}
          <!-- Decorative: the change toast carries the words. Remounted per saved change, so its animation replays. -->
          {#key learnedKey}
            <span class="orb-learned" aria-hidden="true"></span>
          {/key}
        {/if}
        <VoiceOrb
          {presentation}
          {micLevel}
          {outputLevel}
          label={presentation.ariaLabel.en}
          disabled={busy}
          onactivate={onorb}
        />
      </div>
      <p class="status-line" data-phase={presentation.effectivePhase}>{stageStatusText}</p>
      {#if greeting}
        <p class="sr-only" role="status">{words.greeting}</p>
      {/if}
      {#if idleHero && !hasNotice}
        <p class="intro">{touch ? words.introTouch : words.intro}</p>
      {/if}
    </div>

    <!-- Caption and notices share one reserved area at the bottom of the
         stage, directly above the composer, so growing text never moves the
         orb or the controls. -->
    {#if hasNotice || !idleHero}
      <div class="caption-slot" data-notice={hasNotice}>
        {#if hasNotice}
          {@render notices()}
        {/if}
        {#if showBubble}
          <CaptionBubble {turns} {provisional} {greeting} {captionsVisible} onopen={ontranscript} />
        {/if}
      </div>
    {/if}
  </div>
</section>

{#snippet notices()}
  <div class="stage-notices">
    {#if audioBlocked}
      <div class="stage-notice" role="status">
        <span>{words.audioBlocked}</span>
        <button class="primary-button" onclick={onenableaudio}> Enable audio </button>
      </div>
    {/if}
    {#if voiceErrorText}
      <div class="stage-notice" data-code={voiceErrorCode}>
        <span>{voiceErrorText}</span>
        {#if voiceErrorCode.startsWith('MICROPHONE_')}
          <button class="ghost-button" disabled={busy} onclick={onretrymic}> Retry microphone </button>
        {/if}
      </div>
    {/if}
    {#if connectionLost && live}
      <div class="stage-notice" data-code="CONNECTION_LOST">
        <span>Connection lost.</span>
        <button class="ghost-button" disabled={busy} onclick={onreconnect}> Reconnect </button>
        <button class="ghost-button" disabled={busy} onclick={onend}> End </button>
      </div>
    {/if}
  </div>
{/snippet}
