import { expect, test, type Page } from '@playwright/test';
import { mockApi as mockMemoryApi, waitForShell } from './memory-harness';

// The memory popup's "Learned" list (teach-me review): the points kept from lessons, each deletable.

const popup = (page: Page) => page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });
const launcher = (page: Page) => page.getByRole('button', { name: 'Memory', exact: true });

const POINTS = [
  {
    id: 'p1',
    topic: 'how espresso works',
    point: 'Espresso uses finely ground coffee.',
    question: 'Why so fine?',
    box: 1,
    due_at: '2000-01-01T00:00:00+00:00',
    created_at: '2026-12-06T12:00:00+00:00',
  },
  {
    id: 'p2',
    topic: 'how espresso works',
    point: 'Pressure pushes water through fast.',
    question: 'What does pressure do?',
    box: 2,
    due_at: '2999-01-01T00:00:00+00:00',
    created_at: '2026-12-06T12:00:00+00:00',
  },
];

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

async function open(page: Page) {
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await waitForShell(page);
  await launcher(page).click();
  await expect(popup(page)).toBeVisible();
}

test('the popup lists what was learned and deletes a point', async ({ page }) => {
  await mockMemoryApi(page);
  let points = [...POINTS];
  const deleted: string[] = [];
  await page.route('**/api/v1/lesson-points', (route) => route.fulfill({ json: { points } }));
  await page.route('**/api/v1/lesson-points/*', async (route) => {
    const id = new URL(route.request().url()).pathname.split('/').at(-1)!;
    expect(route.request().method()).toBe('DELETE');
    deleted.push(id);
    points = points.filter((item) => item.id !== id);
    await route.fulfill({ status: 204, body: '' });
  });
  await open(page);

  const list = popup(page).getByTestId('learned-points');
  await expect(list.getByRole('heading', { name: 'Learned' })).toBeVisible();
  await expect(list.getByText('Espresso uses finely ground coffee.')).toBeVisible();
  await expect(list.getByText('Review due')).toBeVisible();
  await expect(list.getByText('Pressure pushes water through fast.')).toBeVisible();

  await list.getByRole('button', { name: 'Delete "Espresso uses finely ground coffee."' }).click();
  await expect(list.getByText('Espresso uses finely ground coffee.')).toHaveCount(0);
  await expect(list.getByText('Pressure pushes water through fast.')).toBeVisible();
  expect(deleted).toEqual(['p1']);
});

test('with lessons switched off the list never shows', async ({ page }) => {
  await mockMemoryApi(page);
  let reads = 0;
  await page.route('**/api/v1/lesson-points', (route) => {
    reads += 1;
    return route.fulfill({ status: 404, json: { detail: { code: 'LESSONS_DISABLED' } } });
  });
  await open(page);
  await expect(popup(page).getByTestId('memory-panel')).toBeVisible();
  await expect(popup(page).getByTestId('learned-points')).toHaveCount(0);
  expect(reads).toBe(1);
});
