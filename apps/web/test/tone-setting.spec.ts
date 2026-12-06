import { expect, test, type Page } from '@playwright/test';
import { installRuntime, mockApi } from './support/layoutHarness';
import { openRightDrawer } from './support/header';

const SETTINGS = {
  speaking_speed: 1,
  captions_visible: true,
  approved_voice_id: null,
  response_preference: 'automatic',
  memory_mode: 'auto',
  tone: null,
  revision: 0,
};

const OFFER = {
  enabled: true,
  groups: [
    { sector: 'neutral', tones: ['serious'] },
    { sector: 'happy', tones: ['joyful', 'interested', 'peaceful', 'intimate'] },
    { sector: 'surprise', tones: ['amazed', 'excited'] },
    { sector: 'anger', tones: ['critical'] },
  ],
};

async function mockData(page: Page, offer: unknown) {
  const writes: unknown[] = [];
  // The shared app mocks and fake voice runtime; the routes below are registered later, so they take precedence.
  await installRuntime(page);
  await mockApi(page);
  await page.route('**/api/v1/settings', (route) => route.fulfill({ json: SETTINGS }));
  await page.route('**/api/v1/tones', (route) => route.fulfill({ json: offer }));
  await page.route('**/api/v1/settings/actions', async (route) => {
    const body = route.request().postDataJSON() as { action: { kind: string; tone: string | null } };
    writes.push(body);
    await route.fulfill({
      json: { kind: body.action.kind, settings: { ...SETTINGS, tone: body.action.tone, revision: 1 }, changed: true },
    });
  });
  return writes;
}

async function openSettings(page: Page) {
  await page.goto('/');
  // Hydrated once the orb has chosen its animated renderer (as layoutHarness.boot waits).
  await expect(page.locator('.orb-button')).not.toHaveAttribute('data-renderer', 'static', { timeout: 30_000 });
  await page.getByRole('button', { name: 'Show settings and transcript', exact: true }).click();
  await page.locator('#shell-right').getByRole('tab', { name: 'Settings' }).click();
}

test('the tone control offers the server list grouped by wheel sector and saves a choice', async ({ page }) => {
  const writes = await mockData(page, OFFER);
  await openSettings(page);

  const select = page.getByLabel('How Sarjy talks');
  await expect(select).toHaveValue('');
  await expect(select.locator('optgroup')).toHaveCount(4);
  await expect(select.locator('optgroup[label="Anger"] option')).toHaveText(['Critical (honest critique)']);
  await expect(select.locator('option', { hasText: 'Intimate (warm)' })).toHaveCount(1);

  await select.selectOption('critical');
  await expect.poll(() => writes.length).toBe(1);
  expect(writes[0]).toMatchObject({
    request_id: 'tone:0:critical',
    expected_revision: 0,
    action: { kind: 'SetTone', tone: 'critical' },
  });
  await expect(select).toHaveValue('critical');

  await select.selectOption('');
  await expect.poll(() => writes.length).toBe(2);
  expect(writes[1]).toMatchObject({ action: { kind: 'SetTone', tone: null } });
});

test('with tones off the control is not shown', async ({ page }) => {
  await mockData(page, { enabled: false, groups: [] });
  await openSettings(page);
  await expect(page.getByRole('checkbox', { name: 'Show captions' })).toBeVisible();
  await expect(page.getByLabel('How Sarjy talks')).toHaveCount(0);
});

for (const viewport of [
  { width: 390, height: 844 },
  { width: 1280, height: 800 },
]) {
  test(`at ${viewport.width}px Tone follows the voice settings without a blank gap`, async ({ page }) => {
    await mockData(page, OFFER);
    await page.setViewportSize(viewport);
    await page.goto('/');
    await expect(page.locator('.orb-button[data-renderer]:not([data-renderer="static"])')).toBeVisible({
      timeout: 30_000,
    });
    await openRightDrawer(page);
    const drawer = page.locator('#shell-right');
    const tone = drawer.locator('.tone-setting');
    await tone.scrollIntoViewIfNeeded();
    const gap = await drawer.evaluate((el) => {
      const blocks = [...el.querySelectorAll('.sidebar-inner > .panel-block')];
      const lastVoiceBlock = blocks.at(-1)!.getBoundingClientRect();
      return el.querySelector('.tone-setting')!.getBoundingClientRect().top - lastVoiceBlock.bottom;
    });
    // The sections' own spacing (padding and the 14px gap), not hundreds of pixels of nothing.
    expect(gap).toBeLessThanOrEqual(48);
  });
}
