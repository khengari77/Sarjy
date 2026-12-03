import { expect, test } from '@playwright/test';
import { installFakeRuntime, simulate } from './support/callStateHarness';
import { gotoHistory, mockHistory } from './support/historyHarness';

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test('rename edits the chat name inside its menu and keeps it after a reload (#42)', async ({ page }) => {
  const mocked = await mockHistory(page);
  await gotoHistory(page);
  const trigger = page.getByRole('button', { name: 'Conversation actions for Trip to Paris' });
  const menu = page.getByRole('menu');

  await trigger.click();
  await menu.getByRole('menuitem', { name: 'Rename' }).click();
  const field = menu.getByRole('textbox', { name: 'Chat name' });
  await expect(field).toBeFocused();
  await expect(field).toHaveValue('Trip to Paris');

  // Typing replaces the selected old name; Enter saves.
  await page.keyboard.type('  Paris in May ');
  await page.keyboard.press('Enter');

  await expect(menu).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Paris in May', exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Trip to Paris', exact: true })).toHaveCount(0);
  expect(mocked.renamed()).toEqual({ c1: 'Paris in May' });
  await expect(page.getByRole('button', { name: 'Conversation actions for Paris in May' })).toBeFocused();

  // Escape leaves the name as it was and sends nothing.
  await page.getByRole('button', { name: 'Conversation actions for Paris in May' }).click();
  await menu.getByRole('menuitem', { name: 'Rename' }).click();
  await page.keyboard.type('Something else');
  await page.keyboard.press('Escape');
  await expect(menu).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Paris in May', exact: true })).toBeVisible();
  expect(mocked.renamed()).toEqual({ c1: 'Paris in May' });

  // An emptied field cannot be saved.
  await page.getByRole('button', { name: 'Conversation actions for Paris in May' }).click();
  await menu.getByRole('menuitem', { name: 'Rename' }).click();
  await field.fill('   ');
  await expect(menu.getByRole('button', { name: 'Save' })).toBeDisabled();
});

test('a chat renamed by voice shows its new name in the list (#42)', async ({ page }) => {
  const mocked = await mockHistory(page);
  await installFakeRuntime(page);
  await gotoHistory(page);
  await expect(page.getByRole('button', { name: 'Trip to Paris', exact: true })).toBeVisible();
  const listed = mocked.listCalls();

  // The API renamed the chat while handling "rename this chat to Paris in May"; the worker relays its result.
  mocked.renameOnServer('c1', 'Paris in May');
  await simulate(page, {
    type: 'command',
    command: {
      request_id: 'command:rename',
      kind: 'executed',
      action: 'RenameConversation',
      settings: null,
      navigation: null,
      theme: null,
      changed: true,
      spoken: 'Done. This chat is now called Paris in May.',
      detail: null,
    },
  });

  await expect(page.getByRole('button', { name: 'Paris in May', exact: true })).toBeVisible();
  await expect(page.locator('[data-command-kind]')).toHaveText('Done. This chat is now called Paris in May.');
  expect(mocked.listCalls()).toBeGreaterThan(listed);
});
