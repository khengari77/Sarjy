import { errorCode } from '../voice/errors';
import { createWordleClient, type PlayMode, type WordleClient, type WordleToday } from './wordleApi';
import type { GuessOutcome, WordleGamePort, WordleGameState } from './wordleGamePort';
import { applyResult, applyToday, remainingFor, statusLineFor } from './wordleGameApply';
import { refreshGame, resetGame } from './wordleGameReset';
import { friendlyError, requestId as newRequestId } from './wordleState';

/** How a recorded guess was made: typed on the board, or a spoken guess the client recorded after a yes. */
export type GuessSource = 'typed' | 'voice';

export interface WordleGameOptions {
  client?: WordleClient;
  newRequestId?: () => string;
  /** A guess was recorded: the voice worker reads the stored game and words the spoken reply. */
  onGuessed?: (via: GuessSource) => void;
}

export interface WordleGame extends WordleGamePort {
  pressKey(key: string): void;
  submitDraft(): Promise<void>;
  statusLine(): string;
  remaining(): number;
}

function initialState(): WordleGameState {
  return {
    open: false,
    view: 'loading',
    puzzleDate: '',
    puzzleTimezone: undefined,
    answer: undefined,
    guesses: [],
    attemptsRemaining: undefined,
    draft: '',
    notice: '',
    announcement: '',
    stats: null,
    statsUnavailable: false,
    busy: false,
    revealedRow: -1,
    loaded: false,
    voiceReply: '',
    rounds: false,
    gameId: undefined,
    round: undefined,
  };
}

/** The game a guess is for, sent only while random rounds are on (a guess never lands on another game). */
function gameFor(state: WordleGameState): string | undefined {
  return state.rounds ? state.gameId : undefined;
}

interface GuessActions {
  submitDraft(): Promise<void>;
  guessWord(word: string, requestId: string): Promise<GuessOutcome>;
  clearPending(): void;
}

function createGuessActions(
  state: WordleGameState,
  client: WordleClient,
  newId: () => string,
  onTerminal: () => void,
  onGuessed: (via: GuessSource) => void = () => {},
): GuessActions {
  let pendingId: string | null = null;
  let pendingWord: string | null = null;

  function clearPending() {
    pendingId = null;
    pendingWord = null;
  }

  async function submitDraft(): Promise<void> {
    if (state.view !== 'playing' || state.busy) return;
    if (state.draft.length < 5) {
      state.notice = 'Enter a five-letter word.';
      state.announcement = state.notice;
      return;
    }
    const word = state.draft;
    // Reuse an id only for a retry of the same word; a new word is a new guess.
    const requestId = pendingWord === word && pendingId ? pendingId : newId();
    pendingId = requestId;
    pendingWord = word;
    state.busy = true;
    state.notice = '';
    try {
      applyResult(state, word, await client.guess(word, requestId, gameFor(state)));
      if (state.view !== 'playing') onTerminal();
      onGuessed('typed');
    } catch (error) {
      // Keep the draft so the player can fix or resend it; the id is only
      // reused while the word is unchanged.
      state.notice = friendlyError(errorCode(error));
      state.announcement = state.notice;
    } finally {
      state.busy = false;
    }
  }

  async function guessWord(word: string, requestId: string): Promise<GuessOutcome> {
    if (state.busy) return { status: 'busy' };
    if (state.view !== 'playing') return { status: 'error', code: 'WORDLE_GAME_OVER' };
    state.busy = true;
    state.notice = '';
    try {
      applyResult(state, word, await client.guess(word, requestId, gameFor(state)));
      if (state.view !== 'playing') onTerminal();
      const guess = state.guesses.at(-1);
      if (guess) onGuessed('voice');
      return guess ? { status: 'ok', guess } : { status: 'error', code: 'WORDLE_RESPONSE_INVALID' };
    } catch (error) {
      const code = errorCode(error);
      state.notice = friendlyError(code);
      state.announcement = state.notice;
      return { status: 'error', code };
    } finally {
      state.busy = false;
    }
  }

  return { submitDraft, guessWord, clearPending };
}

/** A read whose failure only means "unknown": the caller goes on without it. */
async function orNull<T>(read: () => Promise<T>): Promise<T | null> {
  try {
    return await read();
  } catch {
    return null;
  }
}

/**
 * Server-owned state for one daily Wordle. The board and the voice adapter read
 * the same object; nothing is scored or stored locally except the draft and the
 * terminal answer the server already released.
 */
export function createWordleGame(options: WordleGameOptions = {}): WordleGame {
  const client = options.client ?? createWordleClient();
  const newId = options.newRequestId ?? newRequestId;

  const state = $state<WordleGameState>(initialState());
  let loadToken = 0;
  let inflight: Promise<void> | null = null;

  async function loadStats(token: number) {
    state.statsUnavailable = false;
    try {
      const value = await client.stats();
      if (token === loadToken) state.stats = value;
    } catch {
      if (token !== loadToken) return;
      state.stats = null;
      state.statsUnavailable = true;
    }
  }

  async function performLoad(fetchGame: () => Promise<WordleToday> = () => client.today()) {
    const token = ++loadToken;
    state.view = 'loading';
    state.notice = '';
    state.announcement = '';
    state.guesses = [];
    state.stats = null;
    state.statsUnavailable = false;
    state.attemptsRemaining = undefined;
    state.answer = undefined;
    state.loaded = false;
    try {
      const today = await fetchGame();
      if (token !== loadToken) return;
      applyToday(state, today);
      if (state.loaded && !state.notice) void loadStats(token);
    } catch (error) {
      if (token !== loadToken) return;
      const code = errorCode(error);
      state.view =
        code === 'WORDLE_UNAVAILABLE' || code === 'WORDLE_DISABLED' || code === 'WORDLE_TIMEZONE_INVALID'
          ? 'unavailable'
          : 'error';
      state.notice = friendlyError(code);
      state.loaded = true;
    }
  }

  /** Refresh from the server, always issuing one request (`fetchGame`: a play instead of today's read). */
  function load(fetchGame?: () => Promise<WordleToday>): Promise<void> {
    if (inflight) return inflight;
    inflight = performLoad(fetchGame).finally(() => {
      inflight = null;
    });
    return inflight;
  }

  const reset = () =>
    resetGame(state, client, {
      bump: () => ++loadToken,
      clearPending: () => actions.clearPending(),
      loadStats,
    });

  const refresh = () =>
    refreshGame(state, client, {
      inflight: () => inflight,
      load,
      token: () => loadToken,
      loadStats,
    });

  /** Ask the server for the game `mode` names (random rounds on) and show it; a load in flight finishes first. */
  async function play(mode: PlayMode): Promise<void> {
    await inflight;
    actions.clearPending();
    return load(() => client.play(mode));
  }

  /** Load once; a stage mount and a voice "play" share the same request. */
  function ensureLoaded(): Promise<void> {
    if (state.loaded && !inflight) return Promise.resolve();
    return load();
  }

  function pressKey(key: string) {
    if (state.view !== 'playing' || state.busy) return;
    if (key === 'ENTER') {
      void actions.submitDraft();
    } else if (key === 'BACKSPACE') {
      if (state.draft) state.draft = state.draft.slice(0, -1);
      actions.clearPending();
      state.notice = '';
    } else if (state.draft.length < 5) {
      state.draft += key.toUpperCase();
      actions.clearPending();
      state.notice = '';
    }
  }

  const actions = createGuessActions(state, client, newId, () => void loadStats(loadToken), options.onGuessed);

  return {
    state,
    open: () => {
      state.open = true;
    },
    close: () => {
      state.open = false;
    },
    load,
    reset,
    refresh,
    ensureLoaded,
    guessWord: actions.guessWord,
    checkWord: (word: string) => orNull(() => client.check(word)),
    hint: () => orNull(() => client.hint()),
    play,
    pressKey,
    submitDraft: actions.submitDraft,
    statusLine: () => statusLineFor(state),
    remaining: () => remainingFor(state),
  };
}
