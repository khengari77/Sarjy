import { expect, test } from '@playwright/test';
import { FACTS, mockApi, waitForShell } from './memory-harness';

// A long memory list must scroll inside the popup: wheel, keyboard straight after opening (focus is on
// Close, outside the list) and a visible scrollbar, because the app hides scrollbars everywhere else.

const MANY = Array.from({ length: 60 }, (_, index) => ({
  ...FACTS[0],
  id: `mem-${index}`,
  content: `Remembered fact number ${index}`,
}));

for (const [width, height] of [
  [1280, 720],
  [360, 640],
]) {
  test(`the memory list scrolls by wheel, keyboard and a visible bar at ${width}x${height}`, async ({ page }) => {
    test.setTimeout(90_000);
    await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
    await mockApi(page, MANY);
    await page.setViewportSize({ width, height });
    await page.goto('/');
    await waitForShell(page);
    await page.getByRole('button', { name: 'Memory', exact: true }).click();
    const dialog = page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });
    await expect(dialog.locator('li.memory-row').first()).toBeVisible();
    await dialog.evaluate((el) => Promise.all(el.getAnimations().map((animation) => animation.finished)));
    const body = dialog.locator('.memory-popup-body');
    const scrollTop = () => body.evaluate((el) => el.scrollTop);

    const metrics = await body.evaluate((el: HTMLElement) => ({
      overflow: el.scrollHeight - el.clientHeight,
      // Headless Chromium never draws scrollbars, so assert the style that asks for one.
      scrollbar: getComputedStyle(el).scrollbarWidth,
    }));
    expect(metrics.overflow).toBeGreaterThan(100);
    expect(metrics.scrollbar, 'the app-wide hidden scrollbar is overridden').toBe('thin');

    // Keyboard without clicking into the list: focus starts on Close.
    await expect(dialog.getByRole('button', { name: 'Close memory' })).toBeFocused();
    await page.keyboard.press('PageDown');
    await expect.poll(scrollTop).toBeGreaterThan(100);
    await page.keyboard.press('End');
    await expect.poll(() => body.evaluate((el) => el.scrollHeight - el.clientHeight - el.scrollTop)).toBeLessThan(2);
    await page.keyboard.press('Home');
    await expect.poll(scrollTop).toBe(0);

    await body.hover();
    await page.mouse.wheel(0, 600);
    await expect.poll(scrollTop).toBeGreaterThan(200);
  });
}
