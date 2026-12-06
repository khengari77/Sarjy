import { expect, test } from '@playwright/test';
import { DATE, openWordle, STATS } from './support/wordleHarness';

// Random rounds (WORDLE_RANDOM_ENABLED): once a game is over the board offers another word, the round has its own
// title, and a typed guess names the game it is for.
test('a finished daily offers a new word, which opens a random round', async ({ page }) => {
  const lost = Array.from({ length: 6 }, (_, index) => ({
    word: ['CRANE', 'ALLEY', 'SLATE', 'BRICK', 'MOUND', 'FUZZY'][index],
    marks: ['absent', 'absent', 'absent', 'absent', 'absent'],
  }));
  const daily = { id: 'daily-1', date: DATE, status: 'lost', attempts_remaining: 0, guesses: lost, answer: 'PLANT' };
  const round = {
    id: 'round-1',
    date: DATE,
    status: 'in_progress',
    attempts_remaining: 6,
    guesses: [],
    kind: 'random',
  };
  const plays: unknown[] = [];
  const guesses: unknown[] = [];
  let shown: Record<string, unknown> = daily;

  await page.route('**/api/v1/wordle/today', (route) =>
    route.fulfill({ json: { date: DATE, available: true, rounds: true, game: shown } }),
  );
  await page.route('**/api/v1/wordle/play', async (route) => {
    plays.push(route.request().postDataJSON());
    shown = round;
    await route.fulfill({ json: { date: DATE, available: true, rounds: true, game: round } });
  });
  await page.route('**/api/v1/wordle/stats', (route) => route.fulfill({ json: STATS }));
  await page.route('**/api/v1/wordle/guesses/check', (route) => route.fulfill({ json: { allowed: true } }));
  await page.route('**/api/v1/wordle/guesses', async (route) => {
    guesses.push(route.request().postDataJSON());
    const marks = ['absent', 'absent', 'absent', 'absent', 'absent'];
    await route.fulfill({
      json: { ...round, kind: 'random', attempts_remaining: 5, guesses: [{ word: 'SLATE', marks }], marks },
    });
  });

  await openWordle(page);
  // The dialog is named by its title, which changes with the game: find it by its class instead.
  const dialog = page.locator('.wordle-stage');
  await expect(dialog).toHaveAttribute('data-view', 'lost');
  await expect(dialog.getByRole('heading', { name: 'Daily Wordle' })).toBeVisible();
  await dialog.getByRole('button', { name: 'New word' }).click();

  await expect(dialog.getByRole('heading', { name: 'Random Wordle' })).toBeVisible();
  await expect(dialog).toHaveAttribute('data-view', 'playing');
  await expect(dialog.getByRole('button', { name: 'New word' })).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: 'Start this round over' })).toBeVisible();
  expect(plays).toEqual([{ mode: 'new' }]);

  await page.keyboard.type('slate');
  await page.keyboard.press('Enter');
  await expect(dialog.locator('.wordle-status')).toHaveText('5 guesses left.');
  expect(guesses).toEqual([expect.objectContaining({ guess: 'SLATE', game_id: 'round-1' })]);
});

test('without rounds a finished daily offers no new word', async ({ page }) => {
  const daily = { id: 'daily-1', date: DATE, status: 'won', attempts_remaining: 5, guesses: [], answer: 'PLANT' };
  await page.route('**/api/v1/wordle/today', (route) =>
    route.fulfill({ json: { date: DATE, available: true, game: daily } }),
  );
  await page.route('**/api/v1/wordle/stats', (route) => route.fulfill({ json: STATS }));
  const dialog = await openWordle(page);
  await expect(dialog).toHaveAttribute('data-view', 'won');
  await expect(dialog.getByRole('button', { name: 'New word' })).toHaveCount(0);
});
