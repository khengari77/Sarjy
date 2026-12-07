import { expect, test, type Locator, type Page } from '@playwright/test';
import { mockApi, waitForShell } from './memory-harness';

// UI polish U2: one icon set, one close button, and Get started placed by the stage's width (container query), not
// the viewport's.

type Box = { x: number; y: number; width: number; height: number };

function overlaps(a: Box | null, b: Box | null) {
  if (!a || !b) return false;
  return !(a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y);
}

async function boot(page: Page, width: number, height = 800, onboarding = false) {
  await mockApi(page);
  if (onboarding) {
    await page.route('**/api/v1/onboarding', (route) =>
      route.fulfill({ json: { steps: ['weather'], done: false, skipped: false, show: true } }),
    );
  }
  await page.setViewportSize({ width, height });
  await page.goto('/');
  await waitForShell(page);
}

async function geometry(button: Locator) {
  await expect(button).toBeVisible();
  return button.evaluate((el) => {
    const style = getComputedStyle(el);
    // Layout size, not the painted box: the Memory popup scales in from 0.985 while it opens.
    const box = el as HTMLElement;
    return {
      width: box.offsetWidth,
      height: box.offsetHeight,
      radius: style.borderRadius,
      border: style.borderTopWidth,
      svg: el.querySelector('svg') !== null,
    };
  });
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test('header buttons draw SVG icons, never unicode glyphs', async ({ page }) => {
  for (const width of [1280, 900, 390]) {
    await boot(page, width);
    const found = await page.locator('.topbar button:visible').evaluateAll((buttons) =>
      buttons.map((button) => ({
        name: button.getAttribute('aria-label') ?? button.textContent?.trim() ?? '',
        // Visible text other than a real word label (the Memory launcher shows "Memory" when there is room).
        glyphs: (button.textContent ?? '').replace(/[A-Za-z\s]/g, ''),
        svg: button.querySelector('svg') !== null,
      })),
    );
    expect(found.length, `${width}px`).toBeGreaterThan(0);
    for (const button of found) {
      expect(button.glyphs, `${width}px ${button.name}`).toBe('');
      expect(button.svg, `${width}px ${button.name}`).toBe(true);
    }
  }
});

test('every close button has the same geometry', async ({ page }) => {
  await boot(page, 900);
  const shapes = [];

  await page.getByRole('button', { name: 'Show conversations' }).click();
  shapes.push(await geometry(page.locator('#shell-left').getByRole('button', { name: 'Close', exact: true })));
  await page.locator('#shell-left').getByRole('button', { name: 'Close', exact: true }).click();

  await page.getByRole('button', { name: 'Memory', exact: true }).click();
  shapes.push(await geometry(page.getByRole('button', { name: 'Close memory' })));
  await page.getByRole('button', { name: 'Close memory' }).click();

  await page.getByRole('button', { name: 'Help: what you can say' }).click();
  shapes.push(await geometry(page.getByRole('button', { name: 'Close help' })));
  await page.getByRole('button', { name: 'Close help' }).click();

  for (const shape of shapes) {
    expect(shape).toEqual({ width: 44, height: 44, radius: '50%', border: '0px', svg: true });
  }
});

test('at 1280px with both drawers docked Get started never covers the orb', async ({ page }) => {
  await boot(page, 1280, 800, true);
  await page.getByRole('button', { name: 'Show settings and transcript' }).click();
  await expect(page.locator('#shell-right')).toBeVisible();
  await expect(page.locator('#shell-left')).toBeVisible();

  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  expect(await card.evaluate((el) => getComputedStyle(el).position)).toBe('static');
  expect(overlaps(await card.boundingBox(), await page.locator('.orb-wrap').boundingBox())).toBe(false);
  // The buttons wrap instead of squeezing: none grows taller than a two-line button.
  for (const name of ['Show me what to say', 'Later', 'Skip']) {
    const box = await card.getByRole('button', { name }).boundingBox();
    expect(box!.height, name).toBeLessThanOrEqual(60);
  }
});

test('at 1280px with only the left rail docked the floating Get started card keeps one full-width action', async ({
  page,
}) => {
  await boot(page, 1280, 800, true);
  await expect(page.locator('#shell-left')).toBeVisible();

  const card = page.getByRole('region', { name: 'Get started' });
  await expect(card).toBeVisible();
  // The stage is wider than 897px here, so the card floats in the corner.
  expect(await card.evaluate((el) => getComputedStyle(el).position)).not.toBe('static');
  const showMe = await card.getByRole('button', { name: 'Show me what to say' }).boundingBox();
  const inner = await card.locator('.actions').boundingBox();
  expect(showMe!.height).toBeLessThanOrEqual(48);
  expect(showMe!.width).toBeGreaterThan(inner!.width - 2);
  for (const name of ['Later', 'Skip']) {
    const box = await card.getByRole('button', { name }).boundingBox();
    expect(box!.height, name).toBeLessThanOrEqual(48);
  }
});
