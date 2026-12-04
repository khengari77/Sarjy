import { expect, test, type Page } from '@playwright/test';
import { allowMicrophone, gotoHistory, installFakeRuntime, mockHistory } from './support/historyHarness';

const LESSON = {
  id: 'l1',
  topic: 'how espresso works',
  goal: 'Understand how espresso is made',
  steps: [
    { title: 'Fine grounds', done: true },
    { title: 'Pressure', done: false },
    { title: 'Crema', done: false },
    { title: 'Balance', done: false },
  ],
  steps_done: 1,
  total: 4,
};

async function mockLessons(page: Page) {
  let ended = false;
  let reads = 0;
  const ends: string[] = [];
  await page.route('**/api/v1/conversations/*/lesson', async (route) => {
    const id = new URL(route.request().url()).pathname.split('/').at(-2);
    reads += 1;
    // The tracker has moved the lesson by the time the card looks again.
    const progress =
      reads > 1
        ? { ...LESSON, steps: LESSON.steps.map((step, index) => ({ ...step, done: index < 2 })), steps_done: 2 }
        : LESSON;
    await route.fulfill({ json: { lesson: id === 'c1' && !ended ? progress : null } });
  });
  await page.route('**/api/v1/conversations/*/lesson/end', async (route) => {
    ends.push(new URL(route.request().url()).pathname.split('/').at(-3)!);
    ended = true;
    await route.fulfill({ json: { ended: true } });
  });
  return { ends, reads: () => reads };
}

type Box = { x: number; y: number; width: number; height: number } | null;

function hit(a: Box, b: Box) {
  if (!a || !b || !a.width || !b.width) return false;
  return !(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);
}

async function showOnboarding(page: Page) {
  await page.route('**/api/v1/onboarding', (route) =>
    route.fulfill({ json: { steps: [], done: false, skipped: false, show: true } }),
  );
}

async function openChat(page: Page, title: string) {
  const row = page
    .getByRole('navigation', { name: 'Conversation list' })
    .getByRole('button', { name: title, exact: true });
  // Narrow screens keep the list in a closed drawer, which renders no rows until it opens.
  const toggle = page.getByRole('button', { name: 'Show conversations', exact: true });
  if (await toggle.isVisible()) await toggle.click();
  await row.click();
  // A drawer opened on a narrow screen is closed so the stage is measured as the user sees it.
  if (await page.locator('.scrim').isVisible()) await page.keyboard.press('Escape');
}

/** The card is clear of the orb, the call controls and the onboarding checklist. Other overlays may lie over the orb by
 *  their own design (the onboarding checklist on a phone); the card never does. */
async function expectClear(page: Page) {
  const card = await page.getByTestId('lesson-card').boundingBox();
  const orb = await page.locator('.orb-button').boundingBox();
  expect(hit(card, orb), 'card over the orb').toBe(false);
  expect(hit(card, await page.locator('.stage-controls').boundingBox()), 'card over the controls').toBe(false);
  for (const box of await page.locator('.get-started, .get-started-chip').all()) {
    expect(hit(card, await box.boundingBox()), 'card under the checklist').toBe(false);
  }
  const target = await page.evaluate(({ x, y }) => !document.elementFromPoint(x, y)?.closest('.lesson-card'), {
    x: orb!.x + orb!.width * 0.8,
    y: orb!.y + orb!.height * 0.3,
  });
  expect(target, 'the card is not over the orb').toBe(true);
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
  await mockHistory(page);
  await installFakeRuntime(page);
  await allowMicrophone(page);
});

test('a chat with a lesson shows the full card beside the orb on a wide stage, and End hides it', async ({ page }) => {
  const lessons = await mockLessons(page);
  await page.setViewportSize({ width: 1600, height: 900 });
  await gotoHistory(page);
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);

  await openChat(page, 'Trip to Paris');
  const card = page.getByTestId('lesson-card');
  await expect(card).toHaveAttribute('data-layout', 'beside');
  await expect(card.getByRole('heading', { name: 'how espresso works' })).toBeVisible();
  await expect(card).toContainText('Step 2 of 4');
  await expect(card.locator('li')).toHaveCount(4);
  await expect(card.locator('li.done')).toHaveText(/Fine grounds/);
  await expect(card.locator('li.current')).toHaveText(/Pressure/);
  await expectClear(page);
  // One more look a few seconds later picks up the tracker's move.
  await expect(card).toContainText('Step 3 of 4', { timeout: 10_000 });
  await expect(card.locator('li.done')).toHaveCount(2);

  await card.getByRole('button', { name: 'End lesson' }).click();
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);
  expect(lessons.ends).toEqual(['c1']);
});

test('a chat without a lesson shows no card', async ({ page }) => {
  await mockLessons(page);
  await gotoHistory(page);
  await openChat(page, 'Trip to Paris');
  await expect(page.getByTestId('lesson-card')).toBeVisible();
  await openChat(page, 'Work ideas');
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);
});

test('with lessons switched off the card never appears', async ({ page }) => {
  let reads = 0;
  await page.route('**/api/v1/conversations/*/lesson', async (route) => {
    reads += 1;
    await route.fulfill({ status: 404, json: { detail: { code: 'LESSONS_DISABLED' } } });
  });
  await gotoHistory(page);
  await openChat(page, 'Trip to Paris');
  await openChat(page, 'Work ideas');
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);
  // The first "switched off" answer stops further reads.
  expect(reads).toBe(1);
});

// Each size the review measured an overlap at, plus the wide and phone layouts. The right panel docks inline at
// 1200 px and wider, which narrows the stage; the onboarding checklist holds the top-right corner throughout.
for (const { width, height, panel, layout } of [
  { width: 1280, height: 800, panel: true, layout: 'strip' },
  { width: 1366, height: 768, panel: true, layout: 'strip' },
  { width: 1280, height: 800, panel: false, layout: 'strip' },
  { width: 1600, height: 900, panel: false, layout: 'beside' },
  { width: 1920, height: 1080, panel: true, layout: 'beside' },
  { width: 1024, height: 700, panel: false, layout: 'strip' },
  { width: 800, height: 1024, panel: false, layout: 'strip' },
  { width: 390, height: 844, panel: false, layout: 'strip' },
]) {
  test(`at ${width}x${height}${panel ? ' with the right panel open' : ''} the card covers nothing`, async ({
    page,
  }) => {
    await mockLessons(page);
    await showOnboarding(page);
    await page.setViewportSize({ width, height });
    await gotoHistory(page);
    await openChat(page, 'Trip to Paris');
    if (panel) await page.getByRole('button', { name: 'Show settings and transcript', exact: true }).click();
    const card = page.getByTestId('lesson-card');
    await expect(card).toHaveAttribute('data-layout', layout);
    await expect(card).toContainText('Step 2 of 4');
    await expect(card.getByRole('button', { name: 'End lesson' })).toBeVisible();
    if (layout === 'strip') await expect(card.locator('ol')).toBeHidden();
    await expect(page.locator('.get-started, .get-started-chip').first()).toBeVisible();
    await expectClear(page);
  });
}
