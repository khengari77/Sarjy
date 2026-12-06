import { expect, test } from '@playwright/test';
import { boot, boxOf, installRuntime, intersects, startLive } from './support/layoutHarness';
import {
  TURNS,
  VIEWPORTS,
  captionContrast,
  expectCalmCentre,
  expectLiveControlLayout,
  simulateRuntime,
} from './support/calmCentreHarness';

// Calm centre: the orb is the single focal point, the status is one quiet line,
// the caption is plain text above the composer, and the call controls are
// compact icons attached to that composer.

test.describe('calm centre geometry', () => {
  test.describe.configure({ timeout: 180_000 });

  for (const viewport of VIEWPORTS) {
    test(`${viewport.width}x${viewport.height} idle`, async ({ browser }) => {
      const context = await browser.newContext({ viewport });
      const page = await context.newPage();
      try {
        await installRuntime(page);
        await boot(page);
        await expect(page.locator('.status-line')).toHaveText('Ready');
        await expectCalmCentre(page, false);

        // The launcher belongs to the rail, never the stage corner.
        await expect(page.locator('.sidebar-left .wordle-entry')).toHaveCount(1);
        await expect(page.locator('.voice-stage .wordle-entry')).toHaveCount(0);
      } finally {
        await context.close();
      }
    });

    test(`${viewport.width}x${viewport.height} live`, async ({ browser }) => {
      const context = await browser.newContext({ viewport });
      const page = await context.newPage();
      try {
        await installRuntime(page);
        await boot(page, TURNS);
        await startLive(page);
        await expect(page.locator('.caption-bubble')).toContainText('31°C');
        await expectCalmCentre(page, true);
      } finally {
        await context.close();
      }
    });
  }
});

test('the live controls stay inside a 320px viewport', async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 320, height: 640 } });
  const page = await context.newPage();
  try {
    await installRuntime(page);
    await boot(page, TURNS);
    await startLive(page);
    await expectLiveControlLayout(page);
    const end = await boxOf(page.getByRole('button', { name: 'End call', exact: true }));
    expect(end.x).toBeGreaterThanOrEqual(0);
    expect(end.x + end.width).toBeLessThanOrEqual(320);
  } finally {
    await context.close();
  }
});

test('a connection notice and the caption stay visible together without overlap', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 720 });
  await installRuntime(page);
  await boot(page, TURNS);
  await startLive(page);

  await simulateRuntime(page, { type: 'status', source: 'transport', text: 'disconnected' });

  const notice = page.locator('.voice-stage [data-code="CONNECTION_LOST"]');
  await expect(notice).toContainText('Connection lost');
  const caption = page.locator('.caption-bubble');
  await expect(caption).toBeVisible();
  await expect(caption).toContainText('31°C');

  const noticeBox = await boxOf(notice);
  const captionBox = await boxOf(caption);
  const composer = await boxOf(page.locator('.composer'));
  expect(intersects(noticeBox, captionBox), 'notice must not cover the caption').toBe(false);
  expect(noticeBox.y + noticeBox.height, 'notice above caption').toBeLessThanOrEqual(captionBox.y);
  expect(intersects(noticeBox, composer), 'notice must clear the composer').toBe(false);
  expect(intersects(captionBox, composer), 'caption must clear the composer').toBe(false);
});

test('the caption shows the user partial quietly and keeps the assistant quote', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 720 });
  await installRuntime(page);
  await boot(page, TURNS);
  await startLive(page);

  const caption = page.locator('.caption-bubble');
  await expect(caption).toContainText('31°C');

  await simulateRuntime(page, {
    type: 'transcript',
    text: 'what is the weather in',
    final: false,
    segmentId: 'user-1',
    speaker: 'user',
  });
  await expect(caption).toContainText('what is the weather in');
  await expect(caption.locator('.caption-speaker')).toHaveText('You:');
  await expect(caption).toHaveClass(/provisional/);
  await expect(caption).toHaveClass(/from-user/);

  await simulateRuntime(page, {
    type: 'transcript',
    text: 'It is thirty',
    final: false,
    segmentId: 'assistant-1',
    speaker: 'assistant',
  });
  await expect(caption).toContainText('It is thirty');
  await expect(caption.locator('.caption-speaker')).toHaveCount(0);
  await expect(caption).toHaveClass(/provisional/);
  await expect(caption).not.toHaveClass(/from-user/);
});

test('notice actions keep a 44px target on coarse pointers at 800px', async ({ browser }) => {
  const context = await browser.newContext({
    viewport: { width: 800, height: 1000 },
    hasTouch: true,
    isMobile: true,
  });
  const page = await context.newPage();
  try {
    await installRuntime(page, true);
    await boot(page);
    expect(await page.evaluate(() => matchMedia('(pointer: coarse)').matches)).toBe(true);

    await page.locator('.orb-button').click();
    const notice = page.locator('.voice-stage [data-code^="MICROPHONE_"]');
    await expect(notice).toBeVisible();
    const actions = notice.locator('button');
    expect(await actions.count()).toBeGreaterThan(0);
    for (let index = 0; index < (await actions.count()); index += 1) {
      const box = await boxOf(actions.nth(index));
      expect(box.height, `notice action ${index} height`).toBeGreaterThanOrEqual(44);
    }
  } finally {
    await context.close();
  }
});

for (const theme of ['light', 'dark'] as const) {
  test(`caption text meets AA contrast in the ${theme} theme`, async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 900, height: 720 } });
    const page = await context.newPage();
    try {
      await installRuntime(page, false, { theme });
      await boot(page, TURNS);
      await startLive(page);
      const caption = page.locator('.caption-bubble');
      await expect(caption).toContainText('31°C');
      expect(await captionContrast(page), `${theme} final caption`).toBeGreaterThanOrEqual(4.5);

      await simulateRuntime(page, {
        type: 'transcript',
        text: 'It is thirty',
        final: false,
        segmentId: 'assistant-contrast',
        speaker: 'assistant',
      });
      await expect(caption).toHaveClass(/provisional/);
      await expect(caption).toContainText('It is thirty');
      expect(await captionContrast(page), `${theme} provisional caption`).toBeGreaterThanOrEqual(4.5);
    } finally {
      await context.close();
    }
  });
}

test('tab order follows the visual composer-then-controls order', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 720 });
  await installRuntime(page);
  await boot(page, TURNS);
  await startLive(page);

  const field = page.locator('.composer textarea');
  await field.fill('hello');
  await field.focus();
  await simulateRuntime(page, { type: 'status', source: 'agent', text: 'speaking' });
  await expect(page.getByRole('button', { name: 'Interrupt', exact: true })).toBeEnabled();
  const micLabel = await page.locator('.composer .mic').getAttribute('aria-label');
  expect(await page.getByRole('button', { name: 'Send', exact: true }).isEnabled()).toBe(true);

  const visited: Array<string | null | undefined> = [];
  for (let index = 0; index < 5; index += 1) {
    await page.keyboard.press('Tab');
    visited.push(await page.evaluate(() => document.activeElement?.getAttribute('aria-label')));
  }
  expect(visited).toEqual([micLabel, 'Send', 'Mute', 'Interrupt', 'End call']);
});

test('the mute action keeps its action name without aria-pressed', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 720 });
  await installRuntime(page);
  await boot(page, TURNS);
  await startLive(page);

  const mute = page.getByRole('button', { name: 'Mute', exact: true });
  await expect(mute).not.toHaveAttribute('aria-pressed');
  await mute.click();

  const unmute = page.getByRole('button', { name: 'Unmute microphone', exact: true });
  await expect(unmute).toBeVisible();
  await expect(unmute).not.toHaveAttribute('aria-pressed');
  await unmute.click();
  await expect(page.getByRole('button', { name: 'Mute', exact: true })).toBeVisible();
});

test('icon controls show one tooltip from the accessible name', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 720 });
  await installRuntime(page);
  await boot(page, TURNS);
  await startLive(page);

  const mute = page.getByRole('button', { name: 'Mute', exact: true });
  for (const name of ['Mute', 'Interrupt', 'End call']) {
    await expect(page.getByRole('button', { name, exact: true })).not.toHaveAttribute('title');
  }
  const idle = await mute.evaluate((el) => {
    const style = getComputedStyle(el, '::after');
    return { content: style.content, opacity: style.opacity };
  });
  expect(idle.opacity).toBe('0');
  expect(idle.content).toContain('Mute');

  await page.locator('.composer textarea').fill('hello');
  await page.locator('.composer textarea').focus();
  await simulateRuntime(page, { type: 'status', source: 'agent', text: 'speaking' });
  await page.keyboard.press('Tab'); // mic
  await page.keyboard.press('Tab'); // send
  await page.keyboard.press('Tab'); // mute
  await expect(mute).toBeFocused();
  await expect.poll(() => mute.evaluate((el) => getComputedStyle(el, '::after').opacity)).toBe('1');

  const signOut = page.getByRole('button', { name: 'Sign out' });
  if (await signOut.count()) await expect(signOut).not.toHaveAttribute('title');
});

test('the caption stays quiet and caps at three lines', async ({ page }) => {
  const text = 'A long reply. '.repeat(80);
  // Above 655px: narrower phones list a chat's messages instead of the one-line caption (stage-messages.spec.ts).
  await page.setViewportSize({ width: 700, height: 640 });
  await installRuntime(page);
  await boot(page, [{ id: 't1', role: 'assistant', text, status: 'completed' }]);

  const bubble = page.locator('.caption-bubble');
  const values = await bubble.evaluate((el) => {
    const style = getComputedStyle(el);
    return {
      height: el.getBoundingClientRect().height,
      scrollHeight: el.scrollHeight,
      clientHeight: el.clientHeight,
      border: style.borderTopWidth,
      background: style.backgroundColor,
      overflowY: style.overflowY,
    };
  });
  expect(values.height).toBeLessThanOrEqual(66.5);
  expect(values.scrollHeight).toBeGreaterThan(values.clientHeight);
  expect(values.overflowY).toBe('auto');
  expect(values.border).toBe('0px');
  expect(values.background).toBe('rgba(0, 0, 0, 0)');
});
