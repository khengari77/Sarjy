import { describe, expect, it, vi } from 'vitest';
import { sendGuessed } from './wordleActive';
import { createWordleClient, type RequestFn } from './wordleApi';
import { createWordleGame, type GuessSource } from './wordleGame.svelte';

const TODAY = { date: '2026-12-02', available: true, game: { status: 'in_progress', guesses: [] } };
const SAUCE = {
  status: 'in_progress',
  game: {
    status: 'in_progress',
    attempts_remaining: 5,
    guesses: [{ word: 'sauce', marks: ['green', 'yellow', 'gray', 'gray', 'green'] }],
  },
};

function gameWith(guess: (body: unknown) => unknown) {
  const send: RequestFn = async (path, body) => (path === 'wordle/today' ? TODAY : guess(body));
  const guessed: GuessSource[] = [];
  const game = createWordleGame({
    client: createWordleClient(send),
    newRequestId: () => 'id-1',
    onGuessed: (via) => guessed.push(via),
  });
  return { game, guessed };
}

async function typed(game: ReturnType<typeof createWordleGame>, word: string) {
  await game.ensureLoaded();
  for (const letter of word) game.pressKey(letter);
  await game.submitDraft();
}

describe('a guess typed on the board', () => {
  it('tells the voice worker once when it is recorded', async () => {
    const { game, guessed } = gameWith(() => SAUCE);
    await typed(game, 'SAUCE');
    expect(guessed).toEqual(['typed']);
    expect(game.state.guesses.map((guess) => guess.word)).toEqual(['SAUCE']);
  });

  it('sends nothing for an incomplete word or a guess the server refused', async () => {
    const short = gameWith(() => SAUCE);
    await typed(short.game, 'SAU');
    expect(short.guessed).toEqual([]);

    const refused = gameWith(() => {
      throw Object.assign(new Error('not in list'), { code: 'WORDLE_NOT_IN_LIST' });
    });
    await typed(refused.game, 'SAUCX');
    expect(refused.guessed).toEqual([]);
    expect(refused.game.state.guesses).toEqual([]);
  });

  it('marks a spoken guess the client recorded after a yes as voice', async () => {
    const { game, guessed } = gameWith(() => SAUCE);
    await game.ensureLoaded();
    await game.guessWord('SAUCE', 'id-2');
    expect(guessed).toEqual(['voice']);
  });
});

describe('sendGuessed', () => {
  it('sends a notice with no game state, and nothing without a call', async () => {
    const send = vi.fn(async () => {});
    sendGuessed(send, 'typed');
    sendGuessed(undefined, 'typed');
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith({ type: 'wordle.guessed', via: 'typed' });
    expect(() =>
      sendGuessed(() => {
        throw new Error('torn down');
      }, 'typed'),
    ).not.toThrow();
  });
});
