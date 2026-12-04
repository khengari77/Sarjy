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

async function open(page: Page, title: string) {
  await page
    .getByRole('navigation', { name: 'Conversation list' })
    .getByRole('button', { name: title, exact: true })
    .click();
}

async function overlaps(page: Page) {
  const card = await page.getByTestId('lesson-card').boundingBox();
  const orb = await page.locator('.orb-button').boundingBox();
  if (!card || !orb) throw new Error('missing box');
  return !(
    card.x + card.width <= orb.x ||
    orb.x + orb.width <= card.x ||
    card.y + card.height <= orb.y ||
    orb.y + orb.height <= card.y
  );
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
  await mockHistory(page);
  await installFakeRuntime(page);
  await allowMicrophone(page);
});

test('a chat with a lesson shows its card beside the orb, and End hides it', async ({ page }) => {
  const lessons = await mockLessons(page);
  await page.setViewportSize({ width: 1280, height: 800 });
  await gotoHistory(page);
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);

  await open(page, 'Trip to Paris');
  const card = page.getByTestId('lesson-card');
  await expect(card.getByRole('heading', { name: 'how espresso works' })).toBeVisible();
  await expect(card).toContainText('Step 2 of 4');
  await expect(card.locator('li')).toHaveCount(4);
  await expect(card.locator('li.done')).toHaveText(/Fine grounds/);
  await expect(card.locator('li.current')).toHaveText(/Pressure/);
  expect(await overlaps(page)).toBe(false);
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
  await open(page, 'Trip to Paris');
  await expect(page.getByTestId('lesson-card')).toBeVisible();
  await open(page, 'Work ideas');
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);
});

test('with lessons switched off the card never appears', async ({ page }) => {
  let reads = 0;
  await page.route('**/api/v1/conversations/*/lesson', async (route) => {
    reads += 1;
    await route.fulfill({ status: 404, json: { detail: { code: 'LESSONS_DISABLED' } } });
  });
  await gotoHistory(page);
  await open(page, 'Trip to Paris');
  await open(page, 'Work ideas');
  await expect(page.getByTestId('lesson-card')).toHaveCount(0);
  // The first "switched off" answer stops further reads.
  expect(reads).toBe(1);
});

test('on a phone the card is one compact line above the orb', async ({ page }) => {
  await mockLessons(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await gotoHistory(page);
  await page
    .getByRole('button', { name: /conversations/i })
    .first()
    .click();
  await open(page, 'Trip to Paris');
  const card = page.getByTestId('lesson-card');
  await expect(card).toContainText('Step 2 of 4');
  await expect(card.locator('ol')).toBeHidden();
  await expect(card.getByRole('button', { name: 'End lesson' })).toBeVisible();
  expect(await overlaps(page)).toBe(false);
});
