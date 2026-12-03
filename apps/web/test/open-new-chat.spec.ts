import { expect, test } from '@playwright/test';
import { allowMicrophone, gotoHistory, installFakeRuntime, mockHistory, mockSessions } from './support/historyHarness';

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test('opening Sarjy starts a new conversation: no stored chat is reopened and none is created until a call', async ({
  page,
}) => {
  const mocked = await mockHistory(page);
  await mockSessions(page);
  await installFakeRuntime(page);
  await allowMicrophone(page);
  await gotoHistory(page);

  const list = page.getByRole('navigation', { name: 'Conversation list' });
  await expect(list.getByRole('button', { name: 'Trip to Paris', exact: true })).toBeVisible();
  // Nothing is selected or loaded, and no empty chat is created just by opening the page (owner, 2 Dec).
  await expect(list.locator('[aria-current="page"]')).toHaveCount(0);
  expect(mocked.turns).toEqual([]);
  expect(mocked.created()).toBe(0);

  // The first call creates the conversation.
  await page.locator('.orb-button').click();
  await expect(page.getByRole('button', { name: 'End call', exact: true })).toBeVisible();
  expect(mocked.created()).toBe(1);
});
