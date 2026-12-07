import { expect, test } from '@playwright/test';
import { FACTS, mockApi, openMemoryPopup, waitForShell } from './memory-harness';

// Freshness and result-honesty regressions for the memory explorer. Kept apart
// from the main flow spec so each file stays within the lint budget.

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});
test('a fact saved while the popup was closed appears when it is reopened', async ({ page }) => {
  // P1-2: the popup mounts the panel when it opens, so a list loaded before a
  // voice save must not keep claiming "No saved facts yet" on the next open.
  const calls = await mockApi(page, []);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await waitForShell(page);

  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  const panel = await openMemoryPopup(page);
  await expect(panel).toContainText('No saved facts yet.');

  // Close the popup, then let a save land server-side (a voice turn finalising).
  await page
    .getByRole('dialog', { name: 'What Sarjy remembers', exact: true })
    .getByRole('button', { name: 'Close memory' })
    .click();
  calls.setFacts([FACTS[0]]);

  // Reopening refreshes the stale list without a conversation switch.
  const reopened = await openMemoryPopup(page);
  await expect(reopened).toContainText('Prefers tea over coffee');
  await expect(reopened).not.toContainText('No saved facts yet.');
  const fetched = calls.memories.slice(-1)[0];
  expect(new URL(fetched).searchParams.get('conversation_id')).toBe('c1');
});
