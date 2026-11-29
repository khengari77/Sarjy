import { expect, test, type Locator, type Page } from '@playwright/test';
import { mockWordle, type Mark } from './support/wordleHarness';

type Hosted = {
  __sarjyWordleVoice?: { tool(action: 'open' | 'refresh' | 'close'): void };
};

const MARKS: Mark[] = ['absent', 'present', 'absent', 'absent', 'correct'];

async function boot(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  await mockWordle(page);
  await page.goto('/');
  // The game (and this DEV bridge) lives at stage/page level, never inside the
  // rail: it must exist even while the narrow rail drawer is closed.
  await page.waitForFunction(() => Boolean((window as unknown as Hosted).__sarjyWordleVoice));
}

async function openRail(page: Page) {
  await page.getByRole('button', { name: 'Show conversations' }).click();
  const rail = page.locator('#shell-left');
  await expect(rail).toHaveAttribute('data-open', 'true');
  return rail;
}

async function expectInsideViewportAndHit(page: Page, dialog: Locator) {
  const viewport = page.viewportSize()!;
  const box = await dialog.boundingBox();
  expect(box, 'dialog has a box').not.toBeNull();
  expect(box!.x, 'dialog left inside viewport').toBeGreaterThanOrEqual(0);
  expect(box!.y, 'dialog top inside viewport').toBeGreaterThanOrEqual(0);
  expect(box!.x + box!.width, 'dialog right inside viewport').toBeLessThanOrEqual(viewport.width);
  expect(box!.y + box!.height, 'dialog bottom inside viewport').toBeLessThanOrEqual(viewport.height);

  const hit = await dialog.evaluate((el) => {
    const rect = el.getBoundingClientRect();
    const node = document.elementFromPoint(rect.x + rect.width / 2, rect.y + rect.height / 2);
    return node !== null && el.contains(node);
  });
  expect(hit, 'dialog centre is hit-testable').toBe(true);
}

for (const viewport of [
  { width: 390, height: 844 },
  { width: 900, height: 1000 },
]) {
  test(`${viewport.width}x${viewport.height}: voice-open Wordle escapes the rail and keeps the rail state`, async ({
    page,
  }) => {
    const state = await mockWordle(page);
    await page.setViewportSize(viewport);
    await page.goto('/');
    await page.waitForFunction(() => Boolean((window as unknown as Hosted).__sarjyWordleVoice));

    const rail = page.locator('#shell-left');
    const dialog = page.getByRole('dialog', { name: 'Daily Wordle' });
    await expect(dialog).toBeHidden();

    // Closed rail: the stage-level game still opens, is fully on screen and is
    // hit-testable. This is the case the rail-mounted launcher broke.
    await page.evaluate(() => (window as unknown as Hosted).__sarjyWordleVoice!.tool('open'));
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute('data-view', 'playing');
    await expectInsideViewportAndHit(page, dialog);
    await page.evaluate(() => (window as unknown as Hosted).__sarjyWordleVoice!.tool('close'));
    await expect(dialog).toHaveCount(0);

    // Below 1200px the rail is an overlay drawer. Open it so the Escape check
    // proves the dialog, not the drawer, owns the key.
    await openRail(page);

    // A voice/tool-opened game works even though the stage body is inert while
    // the drawer is modal; the dialog is mounted in the shell's dialog region.
    await page.evaluate(() => (window as unknown as Hosted).__sarjyWordleVoice!.tool('open'));
    await expect(dialog).toBeVisible();
    await expect(dialog).toHaveAttribute('data-view', 'playing');
    await expectInsideViewportAndHit(page, dialog);

    // The board refreshes in place on the worker's follow-up signal.
    state.guesses.push({ word: 'CRANE', marks: MARKS });
    await page.evaluate(() => (window as unknown as Hosted).__sarjyWordleVoice!.tool('refresh'));
    await expect(dialog.getByRole('gridcell', { name: 'E, correct position' })).toBeVisible();
    await expect(dialog.getByRole('gridcell', { name: 'R, in the word, wrong position' })).toBeVisible();

    // Escape closes only the dialog: the rail stays open behind it.
    await page.keyboard.press('Escape');
    await expect(dialog).toHaveCount(0);
    await expect(rail).toHaveAttribute('data-open', 'true');
    await expect(rail).toBeVisible();
  });
}

test('the rail entry stays reachable and opens the game at 640x400', async ({ page }) => {
  await boot(page, 640, 400);
  await openRail(page);

  const entry = page.locator('.sidebar-left .wordle-entry');
  await expect(entry).toBeVisible();
  await expect(entry).toBeEnabled();
  await entry.click();

  const dialog = page.getByRole('dialog', { name: 'Daily Wordle' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toHaveAttribute('data-view', 'playing');
  await expectInsideViewportAndHit(page, dialog);
});
