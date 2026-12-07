import { expect, type Locator, type Page } from '@playwright/test';
import { boxOf, intersects } from './layoutHarness';

export const VIEWPORTS = [
  { width: 360, height: 640 },
  { width: 768, height: 1024 },
  { width: 1280, height: 800 },
];

export const TURNS = [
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

/** Drive the layout harness's fake voice runtime. */
export function simulateRuntime(page: Page, event: Record<string, unknown>) {
  return page.evaluate(
    (payload) =>
      (window as unknown as { __layoutRuntime: { simulate: (value: unknown) => void } }).__layoutRuntime.simulate(
        payload,
      ),
    event,
  );
}

/** WCAG contrast of the caption text, compositing its opacity over its backdrop. */
export async function captionContrast(page: Page) {
  return page.locator('.caption-bubble .caption-text').evaluate((el) => {
    const parse = (value: string): [number, number, number, number] => {
      const match = value.match(/rgba?\(([\d.]+),\s*([\d.]+),\s*([\d.]+)(?:,\s*([\d.]+))?\)/);
      if (!match) throw new Error(`unparsed colour: ${value}`);
      return [Number(match[1]), Number(match[2]), Number(match[3]), match[4] === undefined ? 1 : Number(match[4])];
    };
    const linear = (channel: number) => {
      const c = channel / 255;
      return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
    };
    const luminance = (colour: [number, number, number]) =>
      0.2126 * linear(colour[0]) + 0.7152 * linear(colour[1]) + 0.0722 * linear(colour[2]);

    const [fr, fg, fb, fa] = parse(getComputedStyle(el).color);
    const opacity = Number(getComputedStyle(el).opacity);
    let backdrop: [number, number, number, number] = [0, 0, 0, 1];
    let node: Element | null = el;
    while (node) {
      const colour = parse(getComputedStyle(node).backgroundColor);
      if (colour[3] > 0) {
        backdrop = colour;
        break;
      }
      node = node.parentElement;
    }

    const alpha = fa * opacity;
    const composited: [number, number, number] = [
      fr * alpha + backdrop[0] * (1 - alpha),
      fg * alpha + backdrop[1] * (1 - alpha),
      fb * alpha + backdrop[2] * (1 - alpha),
    ];
    const foregroundLum = luminance(composited);
    const backgroundLum = luminance([backdrop[0], backdrop[1], backdrop[2]]);
    return (Math.max(foregroundLum, backgroundLum) + 0.05) / (Math.min(foregroundLum, backgroundLum) + 0.05);
  });
}

export async function expectLiveControlLayout(page: Page) {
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

export async function expectHiddenConversationHeading(page: Page) {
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

export async function expectCalmCentre(page: Page, live: boolean) {
  const orb = await boxOf(page.locator('.orb-button'));
  const status = await boxOf(page.locator('.status-line').first());
  const composer = await boxOf(page.locator('.composer'));
  const controls = await boxOf(page.locator('.controls'));

  // The phone chat screen (≤655px with messages) docks a compact orb under the message list: its status line sits
  // close under it, and the list takes the caption's place above the orb.
  const messages = page.getByTestId('stage-messages');
  const chatScreen = await messages.isVisible();

  // The orb and its one quiet status line keep a real gap.
  expect(verticalGap(orb, status), 'orb to status line').toBeGreaterThanOrEqual(chatScreen ? 8 : 24);

  const named: Array<[string, Box]> = [
    ['orb', orb],
    ['status', status],
    ['composer', composer],
    ['controls', controls],
  ];

  if (chatScreen) {
    const list = await boxOf(messages);
    expect(list.y + list.height, 'message list above the orb').toBeLessThanOrEqual(orb.y);
    named.push(['messages', list]);
  } else if (live) {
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
    await expect(mute).not.toHaveAttribute('aria-pressed');
    await expect(end).toHaveAttribute('aria-label', 'End call');
    await expect(mute).toHaveAttribute('aria-label', 'Mute');
    await expect(interrupt).toHaveAttribute('aria-label', 'Interrupt');

    await expectLiveControlLayout(page);
    await expectHiddenConversationHeading(page);
  }

  const signOut = page.getByRole('button', { name: 'Sign out' });
  if (await signOut.count()) await expectTarget44(signOut, 'Sign out');
}
