import { expect, test, type Page } from '@playwright/test';
import { mockApi, waitForShell } from './memory-harness';

// Phone layout PR 3. Get started (≤897px, measured: the open card overlaps the orb from 897px down) sits in the stage's
// flow under the orb and starts folded; the Memory popup (≤640px, where it is full-screen) leads with the facts.

type Box = { x: number; y: number; width: number; height: number };

function overlaps(a: Box | null, b: Box | null) {
  if (!a || !b) return false;
  return !(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);
}

async function showOnboarding(page: Page) {
  await page.route('**/api/v1/onboarding', (route) =>
    route.fulfill({ json: { steps: ['weather'], done: false, skipped: false, show: true } }),
  );
}

async function boot(page: Page, width: number, height = 844) {
  await mockApi(page);
  await showOnboarding(page);
  await page.setViewportSize({ width, height });
  await page.goto('/');
  await waitForShell(page);
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test('at 897px Get started starts as a chip under the orb and opens there without covering it', async ({ page }) => {
  await boot(page, 897);
  const chip = page.getByRole('button', { name: /Get started · 1\/4/ });
  await expect(chip).toBeVisible();
  const orb = await page.locator('.orb-wrap').boundingBox();
  const chipBox = await chip.boundingBox();
  expect(chipBox!.y).toBeGreaterThanOrEqual(orb!.y + orb!.height);
  await chip.click();
  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  expect(overlaps(await card.boundingBox(), await page.locator('.orb-wrap').boundingBox())).toBe(false);
  // The main action takes the full row; Later and Skip are plain text beside each other below it.
  const showMe = await card.getByRole('button', { name: 'Show me what to say' }).boundingBox();
  const later = await card.getByRole('button', { name: 'Later' }).boundingBox();
  const skip = await card.getByRole('button', { name: 'Skip' }).boundingBox();
  expect(later!.y).toBeGreaterThan(showMe!.y);
  expect(Math.abs(later!.y - skip!.y)).toBeLessThanOrEqual(1);
  for (const box of [showMe, later, skip]) expect(box!.height).toBeLessThanOrEqual(60);
  await card.getByRole('button', { name: 'Later' }).click();
  await expect(chip).toBeVisible();
});

test('at 898px Get started opens in the top-right corner as before', async ({ page }) => {
  await boot(page, 898);
  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  expect(await card.evaluate((el) => getComputedStyle(el).position)).toBe('absolute');
});

test('at 390px the open card never covers the orb', async ({ page }) => {
  await boot(page, 390);
  await page.getByRole('button', { name: /Get started/ }).click();
  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  expect(overlaps(await card.boundingBox(), await page.locator('.orb-wrap').boundingBox())).toBe(false);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

async function openMemory(page: Page) {
  await page.getByRole('button', { name: 'Memory', exact: true }).click();
  const dialog = page.getByRole('dialog', { name: 'Memory', exact: true });
  await expect(dialog).toBeVisible();
  return dialog;
}

test('at 640px the Memory popup leads with the facts and folds the explanations', async ({ page }) => {
  await boot(page, 640, 800);
  const dialog = await openMemory(page);
  const about = dialog.locator('details.memory-about');
  await expect(about.locator('summary')).toBeVisible();
  await expect(about).not.toHaveAttribute('open', '');
  await expect(dialog.getByText('“Candidate” means', { exact: false })).toBeHidden();
  // The facts come before the explanations and the context box.
  const firstFact = await dialog.locator('.memory-row').first().boundingBox();
  expect(firstFact!.y).toBeLessThan((await about.boundingBox())!.y);
  expect(firstFact!.y).toBeLessThan((await dialog.getByTestId('mind-strip').boundingBox())!.y);
  // Rows keep the date and status, not the revision number or raw ids.
  await expect(dialog.locator('.memory-revision').first()).toBeHidden();
  await expect(dialog.locator('.memory-id').first()).toBeHidden();
  // The search button sits on the field's row.
  const field = await dialog.getByLabel('Search saved facts').boundingBox();
  const search = await dialog.getByRole('button', { name: 'Search', exact: true }).boundingBox();
  expect(Math.abs(field!.y + field!.height / 2 - (search!.y + search!.height / 2))).toBeLessThanOrEqual(2);
  await about.locator('summary').click();
  await expect(dialog.getByText('“Candidate” means', { exact: false })).toBeVisible();
});

test('at 641px the Memory popup is unchanged', async ({ page }) => {
  await boot(page, 641, 800);
  const dialog = await openMemory(page);
  await expect(dialog.locator('details.memory-about summary')).toBeHidden();
  await expect(dialog.getByText('“Candidate” means', { exact: false })).toBeVisible();
  await expect(dialog.locator('.memory-revision').first()).toBeVisible();
  const intro = await dialog.getByText('“Candidate” means', { exact: false }).boundingBox();
  expect(intro!.y).toBeLessThan((await dialog.locator('.memory-row').first().boundingBox())!.y);
});
