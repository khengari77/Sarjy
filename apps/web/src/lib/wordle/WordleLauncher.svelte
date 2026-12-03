<script lang="ts">
  import { getContext, onMount } from 'svelte';
  import type { VoiceEvent, VoiceRuntime } from '../audio/voice-runtime';
  import { createWordleGame, type WordleGame } from './wordleGame.svelte';
  import { createWordleVoice, speakWordleReply, type PendingKind, type WordleVoice } from './wordleVoice';
  import { applyWordleToolEvent, createActiveSync, sendGuessed } from './wordleActive';
  import { wordleOpenRequests, setWordleDialogOpen, clearWordleOpener } from './wordleOpen.svelte';
  import WordleStage from './WordleStage.svelte';

  let { runtime }: { runtime?: VoiceRuntime } = $props();

  // The shell owns the modal layer; the dialog is moved into its never-inert
  // dialog region so a closed drawer (or an open rail on narrow viewports) can
  // never make the game pointer-inert.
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

  const scopeKey = 'sarjy-wordle-voice-scope';

  function readScope(): string {
    try {
      const existing = sessionStorage.getItem(scopeKey);
      if (existing) return existing;
      const value =
        typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function'
          ? crypto.randomUUID().slice(0, 12)
          : `voice-${Date.now().toString(36)}`;
      sessionStorage.setItem(scopeKey, value);
      return value;
    } catch {
      return 'voice-session';
    }
  }

  // Every recorded guess (typed, or spoken and confirmed) is answered aloud by the voice worker, worded by the
  // model from the stored game; the client only sends the notice.
  const game: WordleGame = createWordleGame({
    onGuessed: (via) => sendGuessed(runtime ? (event) => runtime.sendControl(event) : undefined, via),
  });
  // Per-tab idempotency scope; sessionStorage survives reloads so a retried
  // spoken guess replays the same server request instead of consuming a guess.
  let scope = readScope();

  function speak(text: string) {
    // The worker speaks the exact command result through sarjy.say; the same
    // text stays visible and in the single polite live region. Neither path
    // touches the conversational LLM or conversation history.
    void speakWordleReply(text, {
      announce: (reply) => {
        game.state.voiceReply = reply;
        game.state.announcement = reply;
      },
      say: runtime ? (reply) => runtime.say(reply) : undefined,
    });
  }

  function pendingAction(kind: PendingKind | null) {
    if (!runtime) return;
    void runtime.sendControl({ type: 'wordle.pending', value: kind }).catch(() => {});
  }

  // A recorded guess's line is shown, not spoken here: the worker speaks the reply to it.
  function showOnly(text: string) {
    game.state.voiceReply = text;
    game.state.announcement = text;
  }

  const voice: WordleVoice = createWordleVoice({
    game,
    speak,
    scope: () => scope,
    onPending: pendingAction,
    showOnly,
  });

  function handleVoiceEvent(event: VoiceEvent) {
    // The adapter itself re-checks final/speaker; the runtime also emits
    // assistant and partial segments, which must never dispatch game actions.
    void voice.handleEvent(event);
    activeSync.handleEvent(event);
    applyWordleToolEvent(game, event, voice);
  }

  // The worker gates guess-style intents on an open game, so ordinary speech
  // such as "make your voice a lady" is never swallowed as a Wordle command.
  const activeSync = createActiveSync(
    (event) => (runtime ? runtime.sendControl(event) : Promise.resolve()),
    () => game.state.open,
    () => voice.pending(),
    // Read inside the effect below, so a win or loss re-publishes the flags.
    () => game.state.view === 'won' || game.state.view === 'lost',
  );

  let wasOpen = false;
  $effect(() => {
    const isOpen = game.state.open;
    // Closing the game ends any yes/no it asked for, so a later "yes" belongs to the conversation.
    if (wasOpen && !isOpen) {
      voice.clearPending();
      clearWordleOpener();
    }
    wasOpen = isOpen;
    activeSync.publish();
    setWordleDialogOpen(isOpen);
  });

  // The rail entry is a plain button outside this component; it asks through
  // the shared request counter so the game keeps one owner and one bridge.
  let handledOpenRequest = 0;
  $effect(() => {
    const request = wordleOpenRequests();
    if (request === handledOpenRequest) return;
    handledOpenRequest = request;
    game.open();
  });

  $effect(() => {
    const active = runtime;
    if (!active) return;
    return active.subscribe(handleVoiceEvent);
  });

  onMount(() => {
    if (import.meta.env.DEV) {
      const debug = {
        finalize: (input: { text: string; segmentId?: string; epoch?: number; final?: boolean; speaker?: string }) =>
          voice.handleEvent({
            type: 'transcript',
            text: input.text,
            final: input.final ?? true,
            speaker: (input.speaker as 'user' | 'assistant') ?? 'user',
            segmentId: input.segmentId ?? `dev-${Date.now()}`,
            epoch: input.epoch ?? 1,
          }),
        tool: (action: 'open' | 'refresh' | 'close') => handleVoiceEvent({ type: 'wordle', action, epoch: 1 }),
        spoken: () => game.state.voiceReply,
        state: () => ({ view: game.state.view, open: game.state.open, guesses: game.state.guesses.length }),
      };
      (window as unknown as { __sarjyWordleVoice?: typeof debug }).__sarjyWordleVoice = debug;
    }
  });
</script>

{#if game.state.open}
  <div class="wordle-portal" use:portal><WordleStage {game} /></div>
{/if}
