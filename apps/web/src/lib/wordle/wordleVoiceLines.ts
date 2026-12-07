import type { PlayMode } from './wordleApi';
import type { WordleGamePort, WordleGameState } from './wordleGamePort';
import { friendlyError, statusText } from './wordleState';

/** Lines the Wordle voice adapter speaks about the whole game, and the play command (random rounds aware). */
export type Say = (text: string) => string;

const SIX_GUESSES = 6;

/** The only place that may expose an answer: a terminal state the server released. */
export function releasedAnswer(state: WordleGameState): string | undefined {
  return state.view === 'won' || state.view === 'lost' ? state.answer : undefined;
}

export function guessesLeft(state: WordleGameState): number {
  return state.attemptsRemaining ?? Math.max(0, SIX_GUESSES - state.guesses.length);
}

export function statusLine(state: WordleGameState): string {
  const status = state.view === 'won' || state.view === 'lost' ? state.view : 'in_progress';
  return statusText(status, state.guesses.length, releasedAnswer(state), guessesLeft(state));
}

export function unavailableText(state: WordleGameState): string | null {
  if (state.view !== 'unavailable' && state.view !== 'error') return null;
  return state.notice || friendlyError(state.view === 'unavailable' ? 'WORDLE_UNAVAILABLE' : 'NETWORK_ERROR');
}

/**
 * Open the popup on the game the request asks for. With random rounds on the server picks it (today's daily first,
 * then a random round; `daily` always the daily); off, it is today's daily as before.
 */
export async function playCommand(game: WordleGamePort, say: Say, mode: PlayMode): Promise<string> {
  game.open();
  await game.ensureLoaded();
  if (game.state.rounds) await game.play(mode);
  const state = game.state;
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  if (state.round) {
    if (state.view === 'won' || state.view === 'lost') return say(`This Wordle is finished. ${statusLine(state)}`);
    return say(
      state.guesses.length === 0
        ? "Here's a random Wordle. Six guesses. Say guess, then a five-letter word."
        : `Back to your random Wordle. ${statusLine(state)}`,
    );
  }
  if (state.view === 'won' || state.view === 'lost') {
    return say(`Today's Wordle is finished. ${statusLine(state)}`);
  }
  return say(
    state.guesses.length === 0
      ? "Today's Wordle is ready. Six guesses. Say guess, then a five-letter word."
      : `Back to today's Wordle. ${statusLine(state)}`,
  );
}

/** Whether the server has random rounds on; it is asked (today's game is read) the first time. */
export async function roundsOn(game: WordleGamePort): Promise<boolean> {
  await game.ensureLoaded();
  return game.state.rounds;
}
