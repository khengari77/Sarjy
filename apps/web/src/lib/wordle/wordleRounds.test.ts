import { describe, expect, it, vi } from 'vitest';
import { createWordleClient, normalizeToday, type RequestFn } from './wordleApi';
import { parseWordleCommand } from './wordleCommands';
import { createWordleGame } from './wordleGame.svelte';
import { setup, transcript } from './wordleVoiceSupport';

const ROUND = { id: 'round-1', kind: 'random', status: 'in_progress', guesses: [], attempts_remaining: 6 };

describe('random rounds: the shared phrase rows', () => {
  it('names the daily or asks for a round, and remembers what the words meant before', () => {
    expect(parseWordleCommand("Play today's Wordle.")).toEqual({
      kind: 'play',
      mode: 'daily',
      fallback: { kind: 'play' },
    });
    expect(parseWordleCommand('play the daily wordle')).toMatchObject({
      kind: 'play',
      mode: 'daily',
      fallback: { kind: 'ambiguous' },
    });
    for (const text of [
      'play another wordle',
      'play a random wordle round',
      'play wordle again',
      'start a new wordle game',
    ]) {
      expect(parseWordleCommand(text)).toMatchObject({ kind: 'play', mode: 'any', fallback: { kind: 'ambiguous' } });
    }
    // Plain requests are unchanged.
    expect(parseWordleCommand('play wordle')).toEqual({ kind: 'play' });
    expect(parseWordleCommand('play the wordle game')).toEqual({ kind: 'play' });
  });
});

describe('random rounds: the voice adapter', () => {
  it('asks the server for the game when rounds are on and words the round', async () => {
    const { fake, voice } = setup({ open: false, rounds: true, guesses: [] });
    fake.played = () => ({ round: 'round-1', gameId: 'round-1', view: 'playing', guesses: [] });
    const result = await voice.handleEvent(transcript('play another wordle', 's1'));
    expect(result).toMatchObject({ handled: true, command: 'play' });
    expect(fake.calls.plays).toEqual(['any']);
    expect(fake.spoken).toEqual(["Here's a random Wordle. Six guesses. Say guess, then a five-letter word."]);

    await voice.handleEvent(transcript("play today's wordle", 's2'));
    expect(fake.calls.plays).toEqual(['any', 'daily']);
  });

  it('keeps every earlier answer while the server has rounds off', async () => {
    const { fake, voice } = setup({ open: false, rounds: false });
    await voice.handleEvent(transcript('play another wordle', 's1'));
    expect(fake.calls.plays).toEqual([]);
    expect(fake.calls.open).toBe(0);
    expect(fake.spoken).toEqual(['I can play Wordle, take a guess, read your guesses, or quit. What would you like?']);

    await voice.handleEvent(transcript('play wordle', 's2'));
    expect(fake.calls.plays).toEqual([]);
    expect(fake.spoken.at(-1)).toBe("Today's Wordle is ready. Six guesses. Say guess, then a five-letter word.");
  });

  it('keys a spoken guess to the round and asks to restart the round, not today', async () => {
    const { fake, voice } = setup({ rounds: true, round: 'round-1', gameId: 'round-1' });
    await voice.handleEvent(transcript('guess c r a n e', 's1'));
    expect(fake.calls.guesses[0].id).toBe('scope1-round-1-CRANE');
    await voice.handleEvent(transcript('restart wordle', 's2'));
    expect(fake.spoken.at(-1)).toBe('Start this round over? Say yes to confirm.');
  });
});

describe('random rounds: the API client and game', () => {
  it('reads the round flag and kind, and plays through the play route', async () => {
    const today = normalizeToday({ date: '2026-12-04', available: true, rounds: true, game: ROUND });
    expect(today.rounds).toBe(true);
    expect(today.game?.kind).toBe('random');
    expect(normalizeToday({ date: '2026-12-04', available: true, game: { status: 'in_progress' } })).not.toHaveProperty(
      'rounds',
    );

    const send = vi.fn<RequestFn>(async (path) =>
      path === 'wordle/guesses'
        ? { status: 'in_progress', marks: ['absent', 'absent', 'absent', 'absent', 'absent'] }
        : { date: '2026-12-04', available: true, rounds: true, game: ROUND },
    );
    const client = createWordleClient(send);
    await client.play('new');
    expect(send).toHaveBeenCalledWith('wordle/play', { mode: 'new' });
    await client.guess('CRANE', 'r1', 'round-1');
    expect(send).toHaveBeenLastCalledWith('wordle/guesses', { guess: 'CRANE', request_id: 'r1', game_id: 'round-1' });
    await client.guess('CRANE', 'r2');
    expect(send).toHaveBeenLastCalledWith('wordle/guesses', { guess: 'CRANE', request_id: 'r2' });
  });

  it('shows the round it was given and sends its id with a typed guess', async () => {
    const send = vi.fn<RequestFn>(async (path) =>
      path === 'wordle/guesses'
        ? { status: 'in_progress', marks: ['absent', 'absent', 'absent', 'absent', 'absent'] }
        : path === 'wordle/stats'
          ? { played: 0, won: 0, current_streak: 0, max_streak: 0 }
          : { date: '2026-12-04', available: true, rounds: true, game: ROUND },
    );
    const game = createWordleGame({ client: createWordleClient(send), newRequestId: () => 'typed-1' });
    await game.play('any');
    expect(game.state).toMatchObject({ rounds: true, round: 'round-1', gameId: 'round-1', view: 'playing' });
    for (const key of 'CRANE') game.pressKey(key);
    await game.submitDraft();
    expect(send).toHaveBeenCalledWith('wordle/guesses', { guess: 'CRANE', request_id: 'typed-1', game_id: 'round-1' });
  });

  it('reloads the board when the game on screen changed, typed or spoken', async () => {
    const DAILY = { id: 'daily-2', status: 'in_progress', guesses: [], attempts_remaining: 6 };
    let shown: Record<string, unknown> = ROUND;
    const send = vi.fn<RequestFn>(async (path) => {
      if (path === 'wordle/guesses') {
        shown = DAILY;
        throw new Error('WORDLE_GAME_CHANGED');
      }
      if (path === 'wordle/stats') return { played: 0, won: 0, current_streak: 0, max_streak: 0 };
      return { date: '2026-12-05', available: true, rounds: true, game: shown };
    });
    const game = createWordleGame({ client: createWordleClient(send), newRequestId: () => 'typed-1' });
    await game.load();
    expect(game.state.round).toBe('round-1');
    for (const key of 'CRANE') game.pressKey(key);
    await game.submitDraft();
    expect(game.state).toMatchObject({ gameId: 'daily-2', view: 'playing', guesses: [] });
    expect(game.state.round).toBeUndefined();
    expect(game.state.notice).toBe("The game changed. Here's the current board.");

    shown = ROUND;
    await game.load();
    const outcome = await game.guessWord('CRANE', 'spoken-1');
    expect(outcome).toEqual({ status: 'error', code: 'WORDLE_GAME_CHANGED' });
    expect(game.state.gameId).toBe('daily-2');
    expect(game.state.notice).toBe("The game changed. Here's the current board.");
  });
});
