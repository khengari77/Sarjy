import { expect, test, type Locator, type Page } from '@playwright/test';
import { boot, boxOf, installRuntime, intersects, startLive } from './support/layoutHarness';

// Calm centre: the orb is the single focal point, the status is one quiet line,
// the caption is plain text above the composer, and the call controls are
// compact icons attached to that composer.

const VIEWPORTS = [
  { width: 360, height: 640 },
  { width: 768, height: 1024 },
  { width: 1280, height: 800 },
];

const TURNS = [
  { id: 't1', role: 'user', text: 'What is the weather in Riyadh?', status: 'completed' },
  { id: 't2', role: 'assistant', text: 'It is 31°C and sunny.', status: 'completed' },
];

type Box = { x: number; y: number; width: number; height: number };

function verticalGap(a: Box, b: Box) {
  return b.y - (a.y + a.height);
}

function expectNoOverlap(named: Array<[string, Box]>) {
  for (let first = 0; first < named.length; first += 1) {
    for (let second = first + 1; second < named.length; second += 1) {
      const [firstName, firstBox] = named[first]!;
      const [secondName, secondBox] = named[second]!;
      expect(intersects(firstBox, secondBox), `${firstName} must not overlap ${secondName}`).toBe(false);
    }
  }
}

async function expectTarget44(locator: Locator, name: string) {
  const box = await boxOf(locator);
  expect(box.width, `${name} width`).toBeGreaterThanOrEqual(44);
  expect(box.height, `${name} height`).toBeGreaterThanOrEqual(44);
}

async function expectLiveControlLayout(page: Page) {
  const mute = await boxOf(page.getByRole('button', { name: 'Mute', exact: true }));
  const interrupt = await boxOf(page.getByRole('button', { name: 'Interrupt', exact: true }));
  const end = await boxOf(page.getByRole('button', { name: 'End call', exact: true }));
  const composer = await boxOf(page.locator('.composer'));
  const controls = await boxOf(page.locator('.controls'));
  const viewport = page.viewportSize()!;

  // (a) One row, no wrap, in Mute → Interrupt → End order.
  const centres = [mute, interrupt, end].map((box) => box.y + box.height / 2);
  expect(Math.max(...centres) - Math.min(...centres), 'controls share one row').toBeLessThanOrEqual(2);
  expect(mute.x + mute.width, 'Mute before Interrupt').toBeLessThanOrEqual(interrupt.x);
  expect(interrupt.x + interrupt.width, 'Interrupt before End').toBeLessThanOrEqual(end.x);
  expect(controls.height, 'controls row holds a single button height').toBeLessThanOrEqual(mute.height + 1);

  // (b) Desktop puts the icons right of the composer, vertically aligned;
  // phones put them in one centred row below it.
  if (viewport.width >= 768) {
    expect(controls.x, 'controls right of the composer').toBeGreaterThanOrEqual(composer.x + composer.width);
    const composerCentre = composer.y + composer.height / 2;
    expect(Math.abs(centres[0]! - composerCentre), 'controls aligned with the composer').toBeLessThanOrEqual(2);
  } else {
    expect(controls.y, 'controls below the composer').toBeGreaterThanOrEqual(composer.y + composer.height);
    const controlsCentre = controls.x + controls.width / 2;
    expect(
      Math.abs(controlsCentre - (composer.x + composer.width / 2)),
      'controls centred under composer',
    ).toBeLessThanOrEqual(1);
  }

  // (c) The hang-up glyph sits fully inside its button and keeps its size.
  const glyph = await boxOf(page.locator('.icon-action.danger svg'));
  expect(glyph.width, 'hang-up glyph width').toBeGreaterThanOrEqual(16);
  expect(glyph.x, 'glyph left inside button').toBeGreaterThanOrEqual(end.x);
  expect(glyph.y, 'glyph top inside button').toBeGreaterThanOrEqual(end.y);
  expect(glyph.x + glyph.width, 'glyph right inside button').toBeLessThanOrEqual(end.x + end.width);
  expect(glyph.y + glyph.height, 'glyph bottom inside button').toBeLessThanOrEqual(end.y + end.height);
}

async function expectHiddenConversationHeading(page: Page) {
  // (d) Present for screen readers, visually clipped out of the stage.
  const heading = page.locator('h1.sr-only');
  await expect(heading).toHaveCount(1);
  await expect(heading).toHaveText('Your conversation');
  const box = await boxOf(heading);
  expect(box.width, 'heading is visually hidden').toBeLessThanOrEqual(1);
  expect(box.height, 'heading is visually hidden').toBeLessThanOrEqual(1);
  const style = await heading.evaluate((el) => {
    const computed = getComputedStyle(el);
    return { position: computed.position, overflow: computed.overflow, clip: computed.clip };
  });
  expect(style.position).toBe('absolute');
  expect(style.overflow).toBe('hidden');
  expect(style.clip).not.toBe('auto');
}

async function expectCalmCentre(page: Page, live: boolean) {
  const orb = await boxOf(page.locator('.orb-button'));
  const status = await boxOf(page.locator('.status-line').first());
  const composer = await boxOf(page.locator('.composer'));
  const controls = await boxOf(page.locator('.controls'));

  // The orb and its one quiet status line keep a real gap.
  expect(verticalGap(orb, status), 'orb to status line').toBeGreaterThanOrEqual(24);

  const named: Array<[string, Box]> = [
    ['orb', orb],
    ['status', status],
    ['composer', composer],
    ['controls', controls],
  ];

  if (live) {
    const caption = await boxOf(page.locator('.caption-bubble'));
    expect(verticalGap(status, caption), 'status line to caption').toBeGreaterThanOrEqual(24);
    expect(caption.y, 'caption above the composer').toBeLessThanOrEqual(composer.y);
    named.push(['caption', caption]);
  } else {
    // Idle has no caption, so the status line must clear the composer instead.
    expect(verticalGap(status, composer), 'status line to composer').toBeGreaterThanOrEqual(24);
  }

  expectNoOverlap(named);

  if (live) {
    const end = page.getByRole('button', { name: 'End call', exact: true });
    const mute = page.getByRole('button', { name: 'Mute', exact: true });
    const interrupt = page.getByRole('button', { name: 'Interrupt', exact: true });
    await expectTarget44(end, 'End call');
    await expectTarget44(mute, 'Mute');
    await expectTarget44(interrupt, 'Interrupt');
    await expect(mute).toHaveAttribute('aria-pressed', 'false');
    await expect(end).toHaveAttribute('aria-label', 'End call');
    await expect(mute).toHaveAttribute('aria-label', 'Mute');
    await expect(interrupt).toHaveAttribute('aria-label', 'Interrupt');

    await expectLiveControlLayout(page);
    await expectHiddenConversationHeading(page);
  }

  const signOut = page.getByRole('button', { name: 'Sign out' });
  if (await signOut.count()) await expectTarget44(signOut, 'Sign out');
}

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

  await page.evaluate(() =>
    (window as unknown as { __layoutRuntime: { simulate: (event: unknown) => void } }).__layoutRuntime.simulate({
      type: 'status',
      source: 'transport',
      text: 'disconnected',
    }),
  );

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

  const simulate = (event: Record<string, unknown>) =>
    page.evaluate(
      (payload) =>
        (window as unknown as { __layoutRuntime: { simulate: (value: unknown) => void } }).__layoutRuntime.simulate(
          payload,
        ),
      event,
    );

  await simulate({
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

  await simulate({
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

test('the caption stays quiet and caps at three lines', async ({ page }) => {
  const text = 'A long reply. '.repeat(80);
  await page.setViewportSize({ width: 360, height: 640 });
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
