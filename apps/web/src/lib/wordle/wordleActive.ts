import type { VoiceEvent } from '../audio/voice-runtime';
import type { WordleGamePort } from './wordleGamePort';

/**
 * Keeps the worker's `wordle.active` flag in step with the open game. The room
 * may not exist (or the worker may not have joined) when the game opens, so the
 * current value is re-sent whenever the transport or the agent reports a status.
 * `wordle.finished` rides along: once today's game is won or lost the worker
 * stops asking for guesses and offers to close instead.
 */
export function createActiveSync(
  send: (event: Record<string, unknown>) => Promise<void>,
  isOpen: () => boolean,
  pending: () => string | null = () => null,
  finished: () => boolean = () => false,
) {
  function publish(): void {
    try {
      void send({ type: 'wordle.active', value: isOpen() }).catch(() => {});
      // The pending yes/no is re-sent too: a flag dropped while the room was not connected is re-armed here.
      void send({ type: 'wordle.pending', value: pending() }).catch(() => {});
      void send({ type: 'wordle.finished', value: finished() }).catch(() => {});
    } catch {
      // A runtime without control support (or a torn-down one) must never break the page.
    }
  }
  return {
    publish,
    handleEvent(event: VoiceEvent): void {
      if (event.type === 'status' && event.text !== 'disconnected' && event.text !== 'reconnecting') publish();
    },
  };
}

/**
 * The model's Wordle tools changed the server game: show the popup (opening it
 * if needed) and re-read the authoritative board in place, exactly as if the
 * player had typed the guess.
 */
export function applyWordleToolEvent(
  game: Pick<WordleGamePort, 'open' | 'close' | 'refresh' | 'state'>,
  event: VoiceEvent,
  voice?: { expectReset(): void; expectGuess(word: string): void; clearPending(): void },
): void {
  if (event.type !== 'wordle') return;
  if (event.action === 'confirm_guess') {
    // The worker spoke the read-back; the client arms the yes/no for this exact word.
    if (event.word) voice?.expectGuess(event.word);
    return;
  }
  if (event.action === 'confirm_reset') {
    // The worker speaks the question; the client only arms the yes/no answer.
    voice?.expectReset();
    return;
  }
  if (event.action === 'close') {
    game.close();
    return;
  }
  // The worker recorded a guess (or started the game) itself: a read-back still awaiting a yes is stale now.
  if (event.action === 'open') voice?.clearPending();
  if (event.action === 'open' && !game.state.open) game.open();
  void game.refresh();
}

/**
 * A guess was recorded (typed on the board, or a spoken guess the client
 * recorded after a yes): tell the voice worker so it reads the stored game and
 * speaks a reply. The notice carries no game state; nothing is sent without a call.
 */
export function sendGuessed(send: ((event: Record<string, unknown>) => Promise<void>) | undefined, via: string): void {
  if (!send) return;
  try {
    void send({ type: 'wordle.guessed', via }).catch(() => {});
  } catch {
    // A runtime without control support (or a torn-down one) must never break the game.
  }
}
