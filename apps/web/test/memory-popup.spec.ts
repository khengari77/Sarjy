import { expect, test, type Page } from '@playwright/test';
import { mockApi as mockMemoryApi, waitForShell } from './memory-harness';
import { boot as bootVoice, command, emit } from './support/voiceCommandHarness';
import { boot as bootLayout, installRuntime, startLive } from './support/layoutHarness';

// The Memory manager is a modal popup launched from the header. The right
// drawer keeps only Settings and Transcript; these tests cover the popup's
// modal behaviour, its opening paths and the header geometry that must not
// crowd the launcher at phone widths.

const popup = (page: Page) => page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });
const launcher = (page: Page) => page.getByRole('button', { name: 'Memory', exact: true });

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

async function boot(page: Page, width = 1280, height = 720) {
  await page.setViewportSize({ width, height });
  await page.goto('/');
  await waitForShell(page);
}

async function openWithConversation(page: Page) {
  await boot(page);
  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  await launcher(page).click();
  await expect(popup(page)).toBeVisible();
}

test('the launcher opens the dialog, traps Tab, and Escape or the scrim closes it back to the launcher', async ({
  page,
}) => {
  await mockMemoryApi(page);
  await boot(page);

  await launcher(page).click();
  const dialog = popup(page);
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Close memory' })).toBeFocused();
  await expect(launcher(page)).toHaveAttribute('aria-expanded', 'true');

  // Tab never walks out of the dialog.
  for (let press = 0; press < 30; press += 1) {
    await page.keyboard.press('Tab');
    expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }
  for (let press = 0; press < 5; press += 1) {
    await page.keyboard.press('Shift+Tab');
    expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  }

  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await expect(launcher(page)).toBeFocused();
  await expect(launcher(page)).toHaveAttribute('aria-expanded', 'false');

  // The scrim (outside the panel) also closes and restores focus.
  await launcher(page).click();
  await expect(dialog).toBeVisible();
  await page.locator('.memory-popup-scrim').click({ position: { x: 5, y: 5 } });
  await expect(dialog).toHaveCount(0);
  await expect(launcher(page)).toBeFocused();
});

test('the voice command opens the popup, not the right drawer', async ({ page }) => {
  await mockMemoryApi(page);
  await bootVoice(page);

  await emit(page, {
    type: 'command',
    command: command({
      action: 'OpenMemoryExplorer',
      settings: null,
      navigation: 'memory_explorer',
      spoken: 'Opening the memory explorer.',
    }),
  });

  await expect(popup(page)).toBeVisible();
  await expect(popup(page).getByRole('button', { name: 'Close memory' })).toBeFocused();
  await expect(page.locator('#shell-right')).toHaveAttribute('data-open', 'false');
  await expect(launcher(page)).toHaveAttribute('aria-expanded', 'true');

  await page.keyboard.press('Escape');
  await expect(popup(page)).toHaveCount(0);
  await expect(launcher(page)).toBeFocused();
});

test('opening from a voice command hands focus over from an overlay drawer and inerts the background', async ({
  page,
}) => {
  await mockMemoryApi(page);
  await bootVoice(page);
  await page.setViewportSize({ width: 900, height: 720 });

  await page.getByRole('button', { name: 'Show conversations' }).click();
  await expect(page.locator('#shell-left')).toHaveAttribute('data-open', 'true');

  await emit(page, {
    type: 'command',
    command: command({
      action: 'OpenMemoryExplorer',
      settings: null,
      navigation: 'memory_explorer',
      spoken: 'Opening the memory explorer.',
    }),
  });

  await expect(popup(page)).toBeVisible();
  // Only one modal layer: the overlay drawer closed first.
  await expect(page.locator('#shell-left')).toHaveAttribute('data-open', 'false');
  await expect(popup(page).getByRole('button', { name: 'Close memory' })).toBeFocused();

  // Header, stage, controls and both drawers leave the tab order/a11y tree.
  for (const selector of ['.topbar', '.stage-content', '.stage-controls', '#shell-left', '#shell-right']) {
    expect(await page.locator(selector).getAttribute('inert'), `${selector} must be inert`).not.toBeNull();
  }

  await page.keyboard.press('Escape');
  await expect(popup(page)).toHaveCount(0);
  await expect(page.locator('.topbar')).not.toHaveAttribute('inert', '');
  await expect(launcher(page)).toBeFocused();
});

test('the delete confirmation stays inside the popup: its Escape wins, and an in-flight delete swallows the key', async ({
  page,
}) => {
  const calls = await mockMemoryApi(page);
  await openWithConversation(page);

  const row = popup(page).locator('li.memory-row', { hasText: 'Lives in Riyadh' });
  await row.getByRole('button', { name: 'Delete memory' }).click();
  const confirm = page.getByRole('dialog', { name: 'Delete this memory?' });
  await expect(confirm).toBeVisible();
  await expect(confirm.getByRole('button', { name: 'Cancel' })).toBeFocused();

  // Escape closes only the confirmation; the popup stays and keeps focus.
  await page.keyboard.press('Escape');
  await expect(confirm).toHaveCount(0);
  await expect(popup(page)).toBeVisible();
  await expect.poll(() => popup(page).evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // While deleting, Escape closes nothing.
  const hold = calls.holdVisibility();
  await row.getByRole('button', { name: 'Delete memory' }).click();
  await confirm.getByRole('button', { name: 'Delete', exact: true }).click();
  await expect(confirm.getByText('Deleting…')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(confirm).toBeVisible();
  await expect(popup(page)).toBeVisible();
  await page.keyboard.press('Tab');
  await expect(confirm).toBeVisible();
  await expect.poll(() => confirm.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  hold.release();
  await expect(confirm).toHaveCount(0);
  await expect(row).toHaveCount(0);
  await expect(popup(page)).toBeVisible();
  expect(calls.visibility.at(-1)).toEqual({ id: 'mem-riyadh', method: 'DELETE', action: 'delete' });
});

test('at 360x640 the popup is a full-screen sheet with no horizontal overflow and a reachable Close', async ({
  page,
}) => {
  await mockMemoryApi(page);
  await boot(page, 360, 640);

  await launcher(page).click();
  const dialog = popup(page);
  await expect(dialog).toBeVisible();
  // Measure the settled box, not a frame of the 160 ms entrance animation.
  await dialog.evaluate((el) => Promise.all(el.getAnimations().map((animation) => animation.finished)));

  const geometry = await dialog.evaluate((el) => {
    const box = el.getBoundingClientRect();
    const body = el.querySelector('.memory-popup-body') as HTMLElement | null;
    return {
      x: box.x,
      y: box.y,
      width: box.width,
      height: box.height,
      radius: getComputedStyle(el).borderTopLeftRadius,
      bodyOverflow: body ? body.scrollWidth - body.clientWidth : 0,
      documentOverflow: document.documentElement.scrollWidth - window.innerWidth,
    };
  });
  expect(geometry).toMatchObject({ x: 0, y: 0, width: 360, height: 640, radius: '0px' });
  expect(geometry.bodyOverflow).toBeLessThanOrEqual(0);
  expect(geometry.documentOverflow).toBeLessThanOrEqual(0);

  const close = dialog.getByRole('button', { name: 'Close memory' });
  await expect(close).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(dialog).toHaveCount(0);
});

test('at 1280x800 the popup is centred and the list, search, hide and restore work inside it', async ({ page }) => {
  await mockMemoryApi(page);
  await boot(page, 1280, 800);
  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  await launcher(page).click();
  const dialog = popup(page);
  await expect(dialog).toBeVisible();
  const box = (await dialog.boundingBox())!;
  expect(box.width).toBeLessThanOrEqual(960);
  expect(box.height).toBeLessThanOrEqual(800 * 0.85 + 1);
  // Centred, not flush against an edge like the phone sheet.
  expect(box.x).toBeGreaterThan(0);
  expect(box.y).toBeGreaterThan(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);

  const tea = dialog.locator('li.memory-row', { hasText: 'Prefers tea over coffee' });
  await expect(tea).toBeVisible();
  await dialog.getByLabel('Search saved facts').fill('Riyadh');
  await dialog.getByRole('button', { name: 'Search', exact: true }).click();
  await expect(dialog.locator('li.memory-row', { hasText: 'Lives in Riyadh' })).toContainText('Matched search');
  await tea.getByRole('button', { name: 'Hide memory' }).click();
  await expect(tea).toHaveAttribute('data-hidden', 'true');
  await tea.getByRole('button', { name: 'Restore memory' }).click();
  await expect(tea).toHaveAttribute('data-hidden', 'false');
});

test('the call stays live while the popup is open', async ({ page }) => {
  await installRuntime(page);
  await mockMemoryApi(page);
  await bootLayout(page);
  await startLive(page);
  await expect(page.locator('.voice-stage')).toHaveAttribute('data-live', 'true');

  await launcher(page).click();
  await expect(popup(page)).toBeVisible();
  // The call UI is inert but still mounted; the session is not torn down.
  await expect(page.locator('.voice-stage')).toHaveAttribute('data-live', 'true');
  await expect(page.getByRole('button', { name: 'End call', exact: true })).toBeVisible();

  await page.keyboard.press('Escape');
  await expect(popup(page)).toHaveCount(0);
  await expect(page.locator('.voice-stage')).toHaveAttribute('data-live', 'true');
});

test('the right drawer exposes only Settings and Transcript', async ({ page }) => {
  await mockMemoryApi(page);
  await boot(page);

  await page.getByRole('button', { name: 'Show settings and transcript' }).click();
  const drawer = page.locator('#shell-right');
  await expect(drawer.getByRole('tab')).toHaveText(['Settings', 'Transcript']);
  await expect(drawer.getByRole('tab', { name: 'Settings' })).toHaveAttribute('aria-selected', 'true');
  await expect(page.locator('#drawer-tab-memories')).toHaveCount(0);
  await expect(page.locator('#drawer-panel-memories')).toHaveCount(0);
});

test('header controls never overlap or clip at 320, 360 and 390', async ({ page }) => {
  await mockMemoryApi(page);
  for (const width of [320, 360, 390]) {
    await boot(page, width, 720);
    const violations = await page.evaluate((viewport) => {
      const topbar = document.querySelector('.topbar')!.getBoundingClientRect();
      const buttons = [...document.querySelectorAll('.topbar button')]
        .map((el) => ({
          name: el.getAttribute('aria-label') ?? el.textContent?.trim() ?? '',
          box: el.getBoundingClientRect(),
        }))
        .filter(({ box }) => box.width > 0 && box.height > 0);
      const out: string[] = [];
      for (const { name, box } of buttons) {
        if (box.left < topbar.left - 0.5 || box.right > topbar.right + 0.5 || box.right > viewport + 0.5) {
          out.push(`${name} clipped`);
        }
      }
      for (let i = 0; i < buttons.length; i += 1) {
        for (let j = i + 1; j < buttons.length; j += 1) {
          const a = buttons[i].box;
          const b = buttons[j].box;
          const overlap =
            Math.min(a.right, b.right) - Math.max(a.left, b.left) > 0.5 &&
            Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 0.5;
          if (overlap) out.push(`${buttons[i].name} overlaps ${buttons[j].name}`);
        }
      }
      if (getComputedStyle(document.querySelector('.memory-button-label')!).display !== 'none') {
        out.push('the Memory label is not collapsed');
      }
      if (document.querySelector('.memory-button')!.getBoundingClientRect().width > 44) {
        out.push('the Memory button is wider than 44px');
      }
      if (document.documentElement.scrollWidth - innerWidth > 0) out.push('the header overflows');
      return out;
    }, width);
    expect(violations, `${width}px`).toEqual([]);
  }

  // The label appears once the header has room.
  await boot(page, 1280, 720);
  await expect(page.locator('.memory-button-label')).toBeVisible();
  await expect(launcher(page)).toContainText('Memory');
});
