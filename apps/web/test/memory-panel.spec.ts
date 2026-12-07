import { expect, test, type Page } from '@playwright/test';
import { FACTS, mockApi, openMemoryPopup, waitForShell } from './memory-harness';

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test.use({ colorScheme: 'light' });

async function open(page: Page, width = 1280, height = 720) {
  await page.setViewportSize({ width, height });
  await page.goto('/');
  await waitForShell(page);
  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  return openMemoryPopup(page);
}

const row = (panel: ReturnType<Page['locator']>, text: string) => panel.locator('li.memory-row', { hasText: text });

test('lists every non-deleted memory, hidden ones marked, each with named icon buttons', async ({ page }) => {
  const calls = await mockApi(page);
  const panel = await open(page);

  await expect(row(panel, 'Prefers tea over coffee')).toBeVisible();
  const paris = row(panel, 'Hotel in Paris');
  await expect(paris).toHaveAttribute('data-hidden', 'true');
  await expect(paris).toContainText('Hidden');
  await expect(panel).not.toContainText('Exclude…');
  // Hidden facts sit in their own folded group below the active list.
  await expect(paris).toBeHidden();
  await panel.getByTestId('memory-hidden-group').locator(':scope > summary').click();
  await expect(paris).toBeVisible();
  // The list never drops hidden rows and never asks for deleted ones.
  expect(calls.memories.every((url) => !new URL(url).searchParams.has('status'))).toBe(true);

  const tea = row(panel, 'Prefers tea over coffee');
  for (const name of ['Hide memory', 'Delete memory']) {
    const button = tea.getByRole('button', { name, exact: true });
    await expect(button).toHaveAttribute('title', name);
    const box = (await button.boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(44);
    expect(box.height).toBeGreaterThanOrEqual(44);
    await expect(button).toHaveText('');
  }
  await expect(paris.getByRole('button', { name: 'Restore memory' })).toHaveAttribute('title', 'Restore memory');
  // Delete stays available on a hidden row.
  await expect(paris.getByRole('button', { name: 'Delete memory' })).toBeEnabled();
});

test('hide moves the row into the open Hidden group without a prompt, and restore brings it back', async ({ page }) => {
  const calls = await mockApi(page);
  const panel = await open(page);
  const tea = row(panel, 'Prefers tea over coffee');
  const hiddenGroup = panel.getByTestId('memory-hidden-group');
  await expect(hiddenGroup).not.toHaveAttribute('open', '');

  await tea.getByRole('button', { name: 'Hide memory' }).click();
  await expect(page.getByRole('dialog', { name: 'Delete this memory?' })).toHaveCount(0);
  await expect(tea).toHaveAttribute('data-hidden', 'true');
  await expect(tea).toContainText('Hidden');
  // Same button, flipped.
  const restore = tea.getByRole('button', { name: 'Restore memory' });
  await expect(restore).toHaveAttribute('title', 'Restore memory');
  await expect(tea.getByRole('button', { name: 'Hide memory' })).toHaveCount(0);
  expect(calls.visibility).toEqual([{ id: 'mem-tea', method: 'POST', action: 'hide' }]);
  // The row moved into the Hidden group, which opened so its Restore button is in view and keeps focus.
  await expect(hiddenGroup).toHaveAttribute('open', '');
  await expect(hiddenGroup.locator('li.memory-row', { hasText: 'Prefers tea over coffee' })).toBeVisible();
  await expect(restore).toBeFocused();

  await restore.click();
  await expect(tea).toHaveAttribute('data-hidden', 'false');
  await expect(hiddenGroup.locator('li.memory-row', { hasText: 'Prefers tea over coffee' })).toHaveCount(0);
  await expect(tea.getByRole('button', { name: 'Hide memory' })).toBeFocused();
  expect(calls.visibility.at(-1)).toEqual({ id: 'mem-tea', method: 'POST', action: 'unhide' });
});

test('delete asks first: Escape cancels and returns focus, Delete removes the row', async ({ page }) => {
  const calls = await mockApi(page);
  const panel = await open(page);
  const trigger = row(panel, 'Lives in Riyadh').getByRole('button', { name: 'Delete memory' });

  await trigger.click();
  const dialog = page.getByRole('dialog', { name: 'Delete this memory?' });
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('cannot be undone');
  await expect(dialog).toContainText('never by voice');
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused();

  // Focus is trapped: Tab cycles within the dialog.
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: 'Delete', exact: true })).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused();

  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  expect(calls.visibility).toHaveLength(0);
  await expect(row(panel, 'Lives in Riyadh')).toBeVisible();
  // The drawer itself stayed open.
  await expect(panel).toBeVisible();

  await trigger.click();
  await dialog.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(row(panel, 'Lives in Riyadh')).toHaveCount(0);
  await expect(dialog).toHaveCount(0);
  expect(calls.visibility).toEqual([{ id: 'mem-riyadh', method: 'DELETE', action: 'delete' }]);
});

test('at overlay width the delete dialog keeps focus and swallows Escape and Tab while deleting', async ({ page }) => {
  const calls = await mockApi(page);
  await page.setViewportSize({ width: 900, height: 720 });
  await page.goto('/');
  await waitForShell(page);
  const panel = await openMemoryPopup(page);
  const popup = page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });

  const hold = calls.holdVisibility();
  const riyadh = row(panel, 'Lives in Riyadh');
  await riyadh.getByRole('button', { name: 'Delete memory' }).click();
  const dialog = page.getByRole('dialog', { name: 'Delete this memory?' });
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toBeFocused();

  await dialog.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(dialog.getByText('Deleting…')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Deleting…' })).toBeDisabled();
  // Cancel stays focusable but inert while the delete runs; deleting the
  // focused button must not leave focus on <body>.
  await expect(dialog.getByRole('button', { name: 'Cancel' })).toHaveAttribute('aria-disabled', 'true');
  await expect.poll(() => dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // The Memory popup behind the portalled dialog must not react to either key.
  await page.keyboard.press('Escape');
  await expect(dialog).toBeVisible();
  await expect(popup).toBeVisible();
  await expect(page.getByRole('button', { name: 'Memory', exact: true })).toHaveAttribute('aria-expanded', 'true');
  await expect.poll(() => dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  await page.keyboard.press('Tab');
  await expect(dialog).toBeVisible();
  await expect.poll(() => dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // The window capture must swallow both keys even when the target is outside
  // the dialog, so neither the shell nor the popup behind can act on them.
  for (const key of ['Escape', 'Tab']) {
    const prevented = await page.evaluate((pressed) => {
      const event = new KeyboardEvent('keydown', { key: pressed, bubbles: true, cancelable: true });
      document.body.dispatchEvent(event);
      return event.defaultPrevented;
    }, key);
    expect(prevented, `${key} must be swallowed while deleting`).toBe(true);
  }

  hold.release();
  await expect(dialog).toHaveCount(0);
  await expect(riyadh).toHaveCount(0);
});

test('a failed call leaves the row unchanged with a short inline message', async ({ page }) => {
  const calls = await mockApi(page);
  const panel = await open(page);
  calls.failVisibility(1);

  const tea = row(panel, 'Prefers tea over coffee');
  await tea.getByRole('button', { name: 'Hide memory' }).click();
  await expect(tea.getByTestId('memory-row-error')).toContainText("Couldn't hide this memory");
  await expect(tea).toHaveAttribute('data-hidden', 'false');
  await expect(tea.getByRole('button', { name: 'Hide memory' })).toBeEnabled();

  // A retry succeeds and clears the message.
  await tea.getByRole('button', { name: 'Hide memory' }).click();
  await expect(tea).toHaveAttribute('data-hidden', 'true');
});

test('buttons disable while in flight and a double-click sends one request', async ({ page }) => {
  const calls = await mockApi(page);
  const panel = await open(page);
  const hold = calls.holdVisibility();

  const tea = row(panel, 'Prefers tea over coffee');
  const hide = tea.getByRole('button', { name: 'Hide memory' });
  await hide.dblclick();
  await expect(hide).toBeDisabled();
  await expect(tea.getByRole('button', { name: 'Delete memory' })).toBeDisabled();
  // The buttons disable on click, before the held request reaches the route handler.
  await expect.poll(() => calls.visibility.length).toBe(1);
  hold.release();
  await expect(tea).toHaveAttribute('data-hidden', 'true');
  expect(calls.visibility).toHaveLength(1);
});

test('a memory hidden or restored by voice updates on the next open without a reload', async ({ page }) => {
  // A server-side change (voice "forget my tea" / "undo") lands while the
  // Memory popup is closed; opening it again refreshes row state.
  const calls = await mockApi(page);
  const panel = await open(page);
  await expect(row(panel, 'Prefers tea over coffee')).toHaveAttribute('data-hidden', 'false');

  const popup = page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });
  await popup.getByRole('button', { name: 'Close memory' }).click();
  await expect(popup).toHaveCount(0);
  calls.setFacts(FACTS.map((fact) => (fact.id === 'mem-tea' ? { ...fact, status: 'hidden' } : fact)));
  const reopened = await openMemoryPopup(page);
  await expect(row(reopened, 'Prefers tea over coffee')).toHaveAttribute('data-hidden', 'true');
  await reopened.getByTestId('memory-hidden-group').locator(':scope > summary').click();
  await expect(row(reopened, 'Prefers tea over coffee').getByRole('button', { name: 'Restore memory' })).toBeVisible();

  await page
    .getByRole('dialog', { name: 'What Sarjy remembers', exact: true })
    .getByRole('button', { name: 'Close memory' })
    .click();
  calls.setFacts(FACTS);
  const again = await openMemoryPopup(page);
  await expect(row(again, 'Prefers tea over coffee')).toHaveAttribute('data-hidden', 'false');
});
