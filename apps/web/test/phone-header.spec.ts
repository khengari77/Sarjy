import { expect, test, type Page } from '@playwright/test';
import { mockApi, waitForShell } from './memory-harness';

// The phone header (≤559px; measured: the full header needs 540.4px with touch sizing and Sign out, plus 20px of margin) shows
// ☰, the name, Memory and a More menu; the chat drawer closes after a choice while it is an overlay.

const more = (page: Page) => page.getByRole('button', { name: 'More', exact: true });
const settingsToggle = (page: Page) => page.getByRole('button', { name: 'Show settings and transcript', exact: true });

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

async function boot(page: Page, width: number, height = 800) {
  await mockApi(page);
  await page.setViewportSize({ width, height });
  await page.goto('/');
  await waitForShell(page);
}

test('at 559px the header is ☰, the name, Memory and More; at 560px it is unchanged', async ({ page }) => {
  await boot(page, 559);
  await expect(page.locator('.topbar-brand')).toBeVisible();
  await expect(more(page)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Memory', exact: true })).toBeVisible();
  for (const name of ['Show settings and transcript', 'Help: what you can say', 'Theme: Light', 'Theme: Dark']) {
    await expect(page.getByRole('button', { name, exact: true })).toBeHidden();
  }
  await expect(page.locator('.topbar .context-label')).toBeHidden();

  await page.setViewportSize({ width: 560, height: 800 });
  await expect(page.locator('.topbar-brand')).toBeHidden();
  await expect(more(page)).toBeHidden();
  await expect(settingsToggle(page)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Help: what you can say', exact: true })).toBeVisible();
  await expect(page.locator('.topbar .context-label')).toBeVisible();
  // The full label fits from 560px up.
  const label = await page
    .locator('.topbar .context-label')
    .evaluate((el) => ({ shown: el.clientWidth, full: el.scrollWidth }));
  expect(label.shown).toBeGreaterThanOrEqual(label.full);
});

for (const width of [320, 360, 390]) {
  test(`at ${width}px nothing in the header overlaps, clips or overflows`, async ({ page }) => {
    await boot(page, width);
    const boxes = await page.locator('.topbar button:visible, .topbar .topbar-brand').evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return { x: r.x, y: r.y, w: r.width, h: r.height };
      }),
    );
    expect(boxes.length).toBe(4);
    for (const box of boxes) {
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.w).toBeLessThanOrEqual(width);
    }
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        const [a, b] = [boxes[i], boxes[j]];
        expect(a.x + a.w <= b.x || b.x + b.w <= a.x || a.y + a.h <= b.y || b.y + b.h <= a.y).toBe(true);
      }
    }
    // The conversations button is a circle again, not squeezed into an oval.
    const menu = await page.getByRole('button', { name: 'Show conversations', exact: true }).boundingBox();
    expect(Math.abs((menu?.width ?? 0) - (menu?.height ?? 1))).toBeLessThanOrEqual(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

test('More works by keyboard: opens on ArrowDown, moves, and Escape returns focus', async ({ page }) => {
  await boot(page, 390);
  await more(page).focus();
  await page.keyboard.press('ArrowDown');
  const items = page.getByRole('menu', { name: 'More' }).getByRole('menuitem');
  await expect(items).toHaveText([/theme$/, 'Settings', 'What you can say']);
  await expect(items.first()).toBeFocused();
  await page.keyboard.press('ArrowDown');
  await expect(items.nth(1)).toBeFocused();
  await page.keyboard.press('ArrowUp');
  await page.keyboard.press('ArrowUp');
  await expect(items.nth(2)).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('menu', { name: 'More' })).toHaveCount(0);
  await expect(more(page)).toBeFocused();
});

test('the theme item switches the theme and the menu closes', async ({ page }) => {
  await boot(page, 390);
  const before = await page.evaluate(() => document.documentElement.dataset.theme);
  await more(page).click();
  await page.getByRole('menuitem', { name: before === 'dark' ? 'Light theme' : 'Dark theme', exact: true }).click();
  await expect(page.getByRole('menu', { name: 'More' })).toHaveCount(0);
  await expect
    .poll(() => page.evaluate(() => document.documentElement.dataset.theme))
    .toBe(before === 'dark' ? 'light' : 'dark');
});

test('Settings opens the drawer on its Settings tab and closing returns focus to More', async ({ page }) => {
  await boot(page, 390);
  await more(page).click();
  await page.getByRole('menuitem', { name: 'Settings', exact: true }).click();
  const drawer = page.locator('#shell-right');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await expect(drawer.getByRole('tab', { name: 'Settings' })).toHaveAttribute('aria-selected', 'true');
  await page.keyboard.press('Escape');
  await expect(drawer).toHaveAttribute('data-open', 'false');
  await expect(more(page)).toBeFocused();
});

test('What you can say opens help, and closing it returns focus to More', async ({ page }) => {
  await boot(page, 390);
  await more(page).click();
  await page.getByRole('menuitem', { name: 'What you can say', exact: true }).click();
  const help = page.getByRole('dialog', { name: 'What you can say' });
  await expect(help).toBeVisible();
  await help.getByRole('button', { name: 'Close help' }).click();
  await expect(help).toHaveCount(0);
  await expect(more(page)).toBeFocused();
});

test('a tap outside closes the menu', async ({ page }) => {
  await boot(page, 390);
  await more(page).click();
  await expect(page.getByRole('menu', { name: 'More' })).toBeVisible();
  await page.mouse.click(195, 500);
  await expect(page.getByRole('menu', { name: 'More' })).toHaveCount(0);
});

test('on a phone, choosing a chat or a new conversation closes the drawer', async ({ page }) => {
  await boot(page, 390, 844);
  const drawer = page.locator('#shell-left');
  await page.getByRole('button', { name: 'Show conversations', exact: true }).click();
  await expect(drawer).toHaveAttribute('data-open', 'true');
  // The close button sits in the brand row, not on its own row under it.
  const close = await drawer.getByRole('button', { name: 'Close', exact: true }).boundingBox();
  expect((close?.y ?? 999) + (close?.height ?? 0)).toBeLessThanOrEqual(68);
  await drawer.getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  await expect(drawer).toHaveAttribute('data-open', 'false');
  await expect(page.getByRole('button', { name: 'Show conversations', exact: true })).toBeFocused();

  await page.getByRole('button', { name: 'Show conversations', exact: true }).click();
  await drawer.getByRole('button', { name: 'New conversation' }).click();
  await expect(drawer).toHaveAttribute('data-open', 'false');
});

test('docked on a wide screen, choosing a chat keeps the rail open', async ({ page }) => {
  await boot(page, 1280);
  const drawer = page.locator('#shell-left');
  await expect(drawer).toHaveAttribute('data-open', 'true');
  await drawer.getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  await expect(drawer).toHaveAttribute('data-open', 'true');
});

test.describe('touch screens', () => {
  test.use({ hasTouch: true, isMobile: true });

  test('at 560px with touch sizing the label fits, with room for Sign out', async ({ page }) => {
    await boot(page, 560);
    const fit = await page.locator('.topbar .context-label').evaluate((label) => {
      // The text's real width, not the rounded scrollWidth: a fraction of a pixel short still shows "…".
      const probe = label.cloneNode(true) as HTMLElement;
      probe.style.cssText = 'position:absolute;visibility:hidden;width:auto;max-width:none;overflow:visible';
      label.parentElement!.appendChild(probe);
      const need = probe.getBoundingClientRect().width;
      probe.remove();
      const start = label.getBoundingClientRect().left;
      const actions = document.querySelector('.topbar .header-actions')!.getBoundingClientRect().left;
      const signOut = document.querySelector('.topbar .signout-form') !== null;
      // Free room after the whole label, beyond the bar's 12px gap before the buttons.
      return { spare: actions - (start + need) - 12, signOut };
    });
    // Sign out (protected deployments only) takes a 44px button and an 8px gap.
    expect(fit.spare).toBeGreaterThanOrEqual(fit.signOut ? 0 : 52);
  });

  test('the row ⋯ never covers the chat title, and the stage says Tap', async ({ page }) => {
    await boot(page, 390, 844);
    await expect(page.getByText('Tap the orb to start talking.')).toBeVisible();
    await expect(page.getByText('Click the orb to start talking.')).toBeHidden();
    await page.getByRole('button', { name: 'Show conversations', exact: true }).click();
    const row = page.locator('#shell-left .chat-row').first();
    const title = await row.locator('.title').boundingBox();
    const toggle = await row.locator('.menu-toggle').boundingBox();
    expect((title?.x ?? 0) + (title?.width ?? 0)).toBeLessThanOrEqual(toggle?.x ?? 0);
    for (const name of ['Show conversations', 'Memory', 'More']) {
      const box = await page.getByRole('button', { name, exact: true }).boundingBox();
      expect(box?.width ?? 0).toBeGreaterThanOrEqual(44);
      expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);
    }
  });
});
