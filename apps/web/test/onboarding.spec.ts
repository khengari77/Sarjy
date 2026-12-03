import { expect, test, type Page } from '@playwright/test';
import { openStoredChat } from './support/openStoredChat';

// The server-side checklist survives a reload; this mock keeps it across navigations.
async function mockFirstRun(page: Page) {
  const onboarding = { steps: [] as string[], done: false, skipped: false, show: true };
  const puts: string[] = [];
  await page.route('**/api/v1/demo-session', (route) => route.fulfill({ json: { id: 'owner' } }));
  await page.route('**/api/v1/conversations', (route) =>
    route.fulfill({
      json:
        route.request().method() === 'GET'
          ? [{ id: 'c1', title: 'First chat', revision: 0 }]
          : { id: 'c-new', title: 'New conversation', revision: 0 },
    }),
  );
  await page.route('**/api/v1/conversations/*/turns', (route) =>
    route.fulfill({
      json: [
        { id: 't1', role: 'user', text: 'Hi', status: 'completed' },
        { id: 't2', role: 'assistant', text: 'Hello.', status: 'completed' },
      ],
    }),
  );
  await page.route('**/api/v1/conversations/*/tool-calls', (route) => route.fulfill({ json: [] }));
  await page.route('**/api/v1/conversations/*/turns/*/context', (route) =>
    route.fulfill({ status: 404, json: { detail: { code: 'CONTEXT_NOT_FOUND' } } }),
  );
  await page.route('**/api/v1/settings', (route) =>
    route.fulfill({
      json: {
        speaking_speed: 1,
        captions_visible: true,
        approved_voice_id: null,
        response_preference: 'automatic',
        revision: 0,
      },
    }),
  );
  await page.route('**/api/v1/onboarding', (route) => route.fulfill({ json: onboarding }));
  await page.route('**/api/v1/onboarding/steps/*', (route) => {
    const step = route.request().url().split('/').pop()!;
    puts.push(`${route.request().method()} ${step}`);
    if (!onboarding.steps.includes(step)) onboarding.steps.push(step);
    return route.fulfill({ json: onboarding });
  });
  return { onboarding, puts };
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

// Persistence across a reload is covered by the API tests (server state) and the store's load test; a page reload is
// left out here because the dev server's cold module compile makes reloads flaky in this suite.
test('first run: the checklist shows and a tick is recorded on the server', async ({ page }) => {
  const mock = await mockFirstRun(page);
  await page.goto('/');
  await openStoredChat(page, 'First chat');
  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  const inspector = card.locator('li[data-step="inspector"]');
  await expect(inspector).not.toHaveClass(/done/);

  await page.locator('.caption-bubble').click();
  await page.locator('#drawer-panel-transcript').getByRole('button', { name: 'Why this answer' }).click();
  await expect(inspector).toHaveClass(/done/);
  await expect(inspector).toContainText('done');
  await expect.poll(() => mock.puts).toEqual(['PUT inspector']);
  expect(mock.onboarding.steps).toEqual(['inspector']);
});
