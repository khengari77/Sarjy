import { expect, test, type Page } from '@playwright/test';
import { CHANGE_COMMAND, boot, installRuntime, mockApi, startLive } from './support/layoutHarness';

function changeCommand(id: string, kind: 'memory_saved' | 'memory_updated') {
  return {
    ...CHANGE_COMMAND,
    request_id: `change:${id}`,
    change: { ...CHANGE_COMMAND.change, id, kind },
  };
}

async function emit(page: Page, id: string, kind: 'memory_saved' | 'memory_updated' = 'memory_saved') {
  await page.evaluate(
    (command) =>
      (window as unknown as { __layoutRuntime: { simulate: (event: unknown) => void } }).__layoutRuntime.simulate({
        type: 'command',
        command,
      }),
    changeCommand(id, kind),
  );
  // The toast is the app's own proof that the change was applied.
  await expect(page.locator('.change-toast')).toBeVisible();
}

const learned = (page: Page) => page.locator('.orb-wrap .orb-learned');

test('the orb glows once when Sarjy saves a memory, and again for the next save', async ({ page }) => {
  await installRuntime(page);
  await boot(page);
  await startLive(page);
  await expect(learned(page)).toHaveCount(0);

  await emit(page, 'chg-1');
  await expect(learned(page)).toHaveCount(1);
  await expect(learned(page)).toHaveAttribute('aria-hidden', 'true');
  const names = await learned(page).evaluate((el) =>
    el.getAnimations().map((animation) => (animation as CSSAnimation).animationName),
  );
  expect(names).toEqual(['orb-learned']);

  // A new save remounts the element, so its animation starts again rather than staying finished.
  await learned(page).evaluate((el) => el.setAttribute('data-first', ''));
  await emit(page, 'chg-2');
  await expect(page.locator('.orb-wrap .orb-learned:not([data-first])')).toHaveCount(1);
});

test('an update to an existing memory does not make the orb glow', async ({ page }) => {
  await installRuntime(page);
  await boot(page);
  await startLive(page);
  await emit(page, 'chg-3', 'memory_updated');
  // One immediate count, not a retrying assertion: the toast clears the change after 8 s, which would also remove
  // a wrongly mounted glow. The toast still showing afterwards proves the change was live when we looked.
  expect(await learned(page).count()).toBe(0);
  await expect(page.locator('.change-toast')).toBeVisible();
});

test('with reduced motion the glow is mounted but not shown', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await installRuntime(page);
  // boot() waits for an animated orb renderer; with reduced motion the orb is static by design.
  await mockApi(page);
  await page.goto('/');
  // "static" is also the orb's value before hydration, so wait for the app to subscribe to the runtime instead.
  await page.waitForFunction(
    () => (window as unknown as { __layoutRuntime?: { handlers: Set<unknown> } }).__layoutRuntime?.handlers.size,
    undefined,
    { timeout: 30_000 },
  );
  await startLive(page);
  await emit(page, 'chg-4');
  await expect(learned(page)).toHaveCount(1);
  // toHaveCSS needs the element, so it cannot pass after the toast's 8 s dismissal removes it (toBeHidden would).
  await expect(learned(page)).toHaveCSS('display', 'none');
});
