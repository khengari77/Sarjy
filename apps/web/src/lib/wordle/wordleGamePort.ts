import type { PlayMode, WordleGuess, WordleStats } from './wordleApi';

export type WordleView = 'loading' | 'playing' | 'won' | 'lost' | 'unavailable' | 'error';

/**
 * The single shared Wordle game state. The stage renders it and the voice
 * adapter drives it; neither keeps a second copy.
 */
export interface WordleGameState {
  open: boolean;
  view: WordleView;
  puzzleDate: string;
  puzzleTimezone?: string;
  /** Present only while the game is terminal; the stage and voice never read it earlier. */
  answer?: string;
  guesses: WordleGuess[];
  attemptsRemaining?: number;
  draft: string;
  notice: string;
  announcement: string;
  stats: WordleStats | null;
  statsUnavailable: boolean;
  busy: boolean;
  revealedRow: number;
  loaded: boolean;
  /** Last reply produced by the voice adapter, for the visible voice status line. */
  voiceReply: string;
  /** Random rounds are on (the server said so); false until a game is loaded. */
  rounds: boolean;
  /** The id of the game on screen. */
  gameId?: string;
  /** Set while the game on screen is a random round (its id); undefined for today's daily. */
  round?: string;
}

export type GuessOutcome =
  { status: 'ok'; guess: WordleGuess } | { status: 'busy' } | { status: 'error'; code: string };

/**
 * The narrow contract the voice adapter needs. It is deliberately free of
 * Svelte runes so command tests can exercise it with a fake.
 */
export interface WordleGamePort {
  readonly state: WordleGameState;
  open(): void;
  close(): void;
  ensureLoaded(): Promise<void>;
  load(): Promise<void>;
  /** Delete today's game on the server (same puzzle) and show the fresh empty board. */
  reset(): Promise<boolean>;
  /** Re-read the server game in place (no loading flash) and reveal any new row. */
  refresh(): Promise<void>;
  guessWord(word: string, requestId: string): Promise<GuessOutcome>;
  /** True/false from the server word list; null when it could not be checked (the guess itself still is). */
  checkWord(word: string): Promise<boolean | null>;
  /** The server's give-up line: a hint mid-game, the answer once over; null when it could not be fetched. */
  hint(): Promise<string | null>;
  /** Random rounds on: show the game `mode` asks for (the server decides) and load it. */
  play(mode: PlayMode): Promise<void>;
}
