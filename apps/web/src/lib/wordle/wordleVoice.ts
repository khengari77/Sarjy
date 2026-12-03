import type { VoiceEvent } from '../audio/voice-runtime';
import { alreadyGuessed, guessRequestId, parseWordleCommand, type WordleCommand } from './wordleCommands';
import type { WordleGamePort, WordleGameState } from './wordleGamePort';
import { describeGuess, friendlyError, statusText } from './wordleState';

export type TranscriptEvent = Extract<VoiceEvent, { type: 'transcript' }>;

export interface WordleVoiceDeps {
  game: WordleGamePort;
  /** Delivers the exact reply to speech. Never the conversational LLM. */
  speak(text: string): void;
  /** Stable per-install scope for guess request ids. */
  scope(): string;
  /** Tells the worker which spoken yes/no confirmation is pending (it then leaves yes/no to the client). */
  onPending?(kind: PendingKind | null): void;
  /**
   * Shows a recorded guess's line without speaking it: in a call the voice worker words the spoken reply from
   * the stored game. Without it the line is spoken as before.
   */
  showOnly?(text: string): void;
}

/** Deliver one command reply to the visible announcer and the non-LLM TTS RPC. */
export async function speakWordleReply(
  text: string,
  deps: { announce(text: string): void; say?(text: string): Promise<unknown> },
): Promise<void> {
  deps.announce(text);
  if (!deps.say) return;
  try {
    await deps.say(text);
  } catch {
    // No live session (or the worker cannot speak): the reply stays visible
    // and in the polite live region instead of failing the command.
  }
}

export type PendingKind = 'reset' | 'guess';

export interface VoiceResult {
  handled: boolean;
  command?: WordleCommand['kind'];
  spoken?: string;
  ignored?: 'partial' | 'assistant' | 'duplicate' | 'unrecognized' | 'nothing-pending';
}

interface FinalInput {
  text: string;
  segmentId?: string;
  epoch?: number;
}

type Say = (text: string) => string;

const MAX_SEEN = 200;
const SIX_GUESSES = 6;

/** The only place that may expose an answer: a terminal state the server released. */
export function releasedAnswer(state: WordleGameState): string | undefined {
  return state.view === 'won' || state.view === 'lost' ? state.answer : undefined;
}

function guessesLeft(state: WordleGameState): number {
  return state.attemptsRemaining ?? Math.max(0, SIX_GUESSES - state.guesses.length);
}

function statusLine(state: WordleGameState): string {
  const status = state.view === 'won' || state.view === 'lost' ? state.view : 'in_progress';
  return statusText(status, state.guesses.length, releasedAnswer(state), guessesLeft(state));
}

function unavailableText(state: WordleGameState): string | null {
  if (state.view !== 'unavailable' && state.view !== 'error') return null;
  return state.notice || friendlyError(state.view === 'unavailable' ? 'WORDLE_UNAVAILABLE' : 'NETWORK_ERROR');
}

async function playCommand(deps: WordleVoiceDeps, say: Say): Promise<string> {
  deps.game.open();
  await deps.game.ensureLoaded();
  const state = deps.game.state;
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  if (state.view === 'won' || state.view === 'lost') {
    return say(`Today's Wordle is finished. ${statusLine(state)}`);
  }
  return say(
    state.guesses.length === 0
      ? "Today's Wordle is ready. Six guesses. Say guess, then a five-letter word."
      : `Back to today's Wordle. ${statusLine(state)}`,
  );
}

async function guessCommand(deps: WordleVoiceDeps, say: Say, word: string): Promise<string> {
  await deps.game.ensureLoaded();
  const state = deps.game.state;
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  if (state.view !== 'playing') return say(statusLine(state));
  if (alreadyGuessed(state.guesses, word)) return say(`You already guessed ${word}. ${statusLine(state)}`);
  if (state.busy) return say('One moment, the last guess is still saving.');
  const outcome = await deps.game.guessWord(word, guessRequestId(deps.scope(), state.puzzleDate, word));
  if (outcome.status === 'busy') return say('One moment, the last guess is still saving.');
  if (outcome.status === 'error') return say(state.notice || friendlyError(outcome.code));
  const line = `${describeGuess(outcome.guess)} ${statusLine(state)}`;
  if (!deps.showOnly) return say(line);
  deps.showOnly(line);
  return line;
}

async function remainingCommand(deps: WordleVoiceDeps, say: Say): Promise<string> {
  await deps.game.ensureLoaded();
  const state = deps.game.state;
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  if (state.view === 'won' || state.view === 'lost') return say(statusLine(state));
  const left = guessesLeft(state);
  return say(`${left} ${left === 1 ? 'guess' : 'guesses'} left.`);
}

async function guessesCommand(deps: WordleVoiceDeps, say: Say): Promise<string> {
  await deps.game.ensureLoaded();
  const state = deps.game.state;
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  if (!state.guesses.length) return say("You haven't guessed yet today.");
  return say(`You've guessed ${state.guesses.map((guess) => guess.word).join(', ')}. ${statusLine(state)}`);
}

const PROMPTS: Record<Exclude<PendingKind, 'guess'>, string> = {
  reset: "Reset today's game? Say yes to confirm.",
};
const DECLINED: Record<PendingKind, string> = {
  reset: "Okay, I won't reset it.",
  guess: 'Okay, not that one. Say your guess again, or spell it.',
};

/** The read-back for a spoken guess: "C, R, A, N, E. Is that your guess?" (the server uses the same line). */
export function confirmGuessPrompt(word: string): string {
  return `${word.split('').join(', ')}. Is that your guess?`;
}
const NUMBER_WORDS = ['Zero', 'One', 'Two', 'Three', 'Four', 'Five', 'Six'];

async function confirmResetCommand(deps: WordleVoiceDeps, say: Say): Promise<string> {
  if (!(await deps.game.reset())) return say("I couldn't reset the game just now.");
  deps.game.open();
  const left = guessesLeft(deps.game.state);
  return say(`Game reset. ${NUMBER_WORDS[left] ?? left} ${left === 1 ? 'guess' : 'guesses'} left.`);
}

/**
 * "Reveal the answer" or giving up: the answer once the game is over, otherwise the server's hint (owner, 3 Dec:
 * "You haven't tried A. How about Aster?"). Nothing is asked first, and the client never holds the answer mid-game.
 */
async function revealCommand(deps: WordleVoiceDeps, say: Say): Promise<string> {
  // Refresh first so a terminal result reached on another device is honoured.
  await deps.game.load();
  const state = deps.game.state;
  const answer = releasedAnswer(state);
  if (answer) return say(`The answer was ${answer}.`);
  const unavailable = unavailableText(state);
  if (unavailable) return say(unavailable);
  return say((await deps.game.hint()) ?? "Don't give up yet. You can still get it.");
}

/**
 * Finalized-transcript Wordle adapter (#110).
 *
 * The adapter owns no game state and calls no conversational generation: every
 * command is deterministic, idempotent by segment id, and speaks from the
 * server-owned state shared with the stage.
 */
export function createWordleVoice(deps: WordleVoiceDeps) {
  const seen = new Set<string>();
  let pending: PendingKind | null = null;
  // The spoken guess awaiting a yes; nothing is sent to the game until then.
  let pendingWord: string | null = null;

  const say: Say = (text) => {
    deps.speak(text);
    return text;
  };

  function remember(key: string) {
    seen.add(key);
    if (seen.size > MAX_SEEN) {
      const oldest = seen.values().next().value;
      if (oldest !== undefined) seen.delete(oldest);
    }
  }

  function setPending(kind: PendingKind | null, word: string | null = null) {
    pending = kind;
    pendingWord = kind === 'guess' ? word : null;
    deps.onPending?.(kind);
  }

  /** A guess waits for its yes only while the game is open and still being played. */
  function dropStaleGuess() {
    if (pending === 'guess' && (!deps.game.state.open || deps.game.state.view !== 'playing')) setPending(null);
  }

  async function askGuess(word: string): Promise<string> {
    // Check the word list first so a mishear that is not a word never costs a confirmation turn.
    if ((await deps.game.checkWord(word)) === false) {
      setPending(null);
      return say(`${word} isn't in the word list. Try another word.`);
    }
    setPending('guess', word);
    return say(confirmGuessPrompt(word));
  }

  function ask(kind: Exclude<PendingKind, 'guess'>): string {
    setPending(kind);
    return say(PROMPTS[kind]);
  }

  async function confirm(): Promise<string> {
    const kind = pending;
    const word = pendingWord;
    setPending(null);
    if (kind === 'guess' && word) return await guessCommand(deps, say, word);
    return await confirmResetCommand(deps, say);
  }

  async function execute(command: WordleCommand): Promise<VoiceResult> {
    switch (command.kind) {
      case 'play':
        return { handled: true, command: command.kind, spoken: await playCommand(deps, say) };
      case 'guess':
        if (!command.spelled) {
          return { handled: true, command: command.kind, spoken: await askGuess(command.word) };
        }
        // Spelled letters count straight away and replace any guess still awaiting a yes.
        setPending(null);
        return { handled: true, command: command.kind, spoken: await guessCommand(deps, say, command.word) };
      case 'guess_invalid':
        return { handled: true, command: command.kind, spoken: say(command.spoken) };
      case 'remaining':
        return { handled: true, command: command.kind, spoken: await remainingCommand(deps, say) };
      case 'guesses':
        return { handled: true, command: command.kind, spoken: await guessesCommand(deps, say) };
      case 'quit':
        // Closing the game drops any yes/no it was waiting for; a later "yes" belongs to the conversation.
        if (pending) setPending(null);
        deps.game.close();
        return {
          handled: true,
          command: command.kind,
          spoken: say('Wordle closed. Your progress is saved, and the call is still on.'),
        };
      case 'reveal':
        // Asking reveals nothing mid-game now (a hint instead), so a pending yes/no is over and none is asked.
        if (pending) setPending(null);
        return { handled: true, command: command.kind, spoken: await revealCommand(deps, say) };
      case 'reset':
        return { handled: true, command: command.kind, spoken: ask(command.kind) };
      case 'confirm':
        dropStaleGuess();
        if (!pending) return { handled: false, ignored: 'nothing-pending' };
        return { handled: true, command: command.kind, spoken: await confirm() };
      case 'cancel': {
        dropStaleGuess();
        if (!pending) return { handled: false, ignored: 'nothing-pending' };
        const kind = pending;
        setPending(null);
        return { handled: true, command: command.kind, spoken: say(DECLINED[kind]) };
      }
      case 'ambiguous':
        // Ambiguity mutates nothing and never reaches the game service.
        return { handled: true, command: command.kind, spoken: say(command.spoken) };
    }
  }

  async function handleFinalized(input: FinalInput): Promise<VoiceResult> {
    const key = input.segmentId ? `${input.epoch ?? 0}:${input.segmentId}` : null;
    if (key && seen.has(key)) return { handled: false, ignored: 'duplicate' };
    if (key) remember(key);

    const command = parseWordleCommand(input.text, { active: deps.game.state.open });
    if (!command) {
      // A guess awaiting its yes survives noise or an unrelated remark (the worker nudges back to the game);
      // only a new guess or a no replaces it. A spoken word the worker reads back re-arms it with that word.
      if (pending && pending !== 'guess') setPending(null);
      return { handled: false, ignored: 'unrecognized' };
    }
    // Any new instruction supersedes a pending confirmation, unless it restates the pending question.
    const restates = command.kind === pending;
    if (pending && command.kind !== 'confirm' && command.kind !== 'cancel' && !restates) setPending(null);
    return execute(command);
  }

  async function handleEvent(event: VoiceEvent): Promise<VoiceResult> {
    if (event.type !== 'transcript') return { handled: false, ignored: 'unrecognized' };
    if (event.speaker !== 'user') return { handled: false, ignored: 'assistant' };
    if (!event.final) return { handled: false, ignored: 'partial' };
    return handleFinalized({ text: event.text, segmentId: event.segmentId, epoch: event.epoch });
  }

  return {
    handleEvent,
    handleFinalized,
    pending: () => pending,
    pendingWord: () => pendingWord,
    expectReset: () => setPending('reset'),
    /** The popup closed: any yes/no it was waiting for (guess, reset or reveal) is over. */
    clearPending: () => {
      if (pending) setPending(null);
    },
    /** The worker read a spoken guess back: arm the yes/no for that word (it already spoke the question). */
    expectGuess: (word: string) => setPending('guess', word),
  };
}

export type WordleVoice = ReturnType<typeof createWordleVoice>;
