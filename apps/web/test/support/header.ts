import { expect, type Page } from '@playwright/test';

/**
 * Open the right drawer the way a user can at the current width: the header's settings button where it is shown, or
 * More → Settings in the phone header (≤539px), where that button lives in the menu.
 */
export async function openRightDrawer(page: Page) {
  const toggle = page.getByRole('button', { name: 'Show settings and transcript', exact: true });
  if (await toggle.isVisible()) {
    await toggle.click();
  } else {
    await page.getByRole('button', { name: 'More', exact: true }).click();
    await page.getByRole('menuitem', { name: 'Settings', exact: true }).click();
  }
  await expect(page.locator('#shell-right')).toHaveAttribute('data-open', 'true');
}
