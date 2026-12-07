import { expect, type Page } from '@playwright/test';

/**
 * Opening Sarjy always starts a new conversation (owner, 2 Dec), so a test that needs a stored chat's turns on
 * screen opens it from the history list first, through the drawer when the list is collapsed.
 */
export async function openStoredChat(page: Page, title: string) {
  // A click before hydration does nothing, so wait until the live page has taken over.
  await expect(page.locator('.orb-button[data-renderer]:not([data-renderer="static"])')).toBeVisible({
    timeout: 30_000,
  });
  const list = page.getByRole('navigation', { name: 'Conversation list' });
  const item = list.getByRole('button', { name: title, exact: true });
  const toggle = page.getByRole('button', { name: 'Show conversations' });
  // The docked list (wide screens) has the item and no toggle; the collapsed one has the toggle. Wait for either, since
  // the list fills in only after the conversations load.
  await expect(item.or(toggle).first()).toBeVisible();
  if (!(await item.isVisible())) {
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
  }
  await item.click();
  // An overlay drawer closes itself after the choice (its rows leave the accessibility tree then), so the selection is
  // read from the DOM rather than by role.
  await expect(page.locator('#shell-left [aria-current="page"]').filter({ hasText: title })).toHaveCount(1);
  // A drawer still open makes the stage inert; close it so the stage is what the test sees.
  if ((await toggle.count()) && (await toggle.getAttribute('aria-expanded')) === 'true') {
    await page.keyboard.press('Escape');
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
  }
}
