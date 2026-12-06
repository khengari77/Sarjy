import { expect, test, type Page } from '@playwright/test';
import { allowMicrophone, installFakeRuntime, mockSessions } from './support/callStateHarness';
import { gotoHistory } from './support/historyHarness';

// Adaptive greeting timing (ADAPTIVE_GREETING_ENABLED): on a slow network the short greeting waits so it ends near
// Sarjy being ready, and if Sarjy is slower still the stage says "Almost ready…" instead of sitting silent.

declare global {
  interface Window {
    __releaseConnect?: () => void;
    __greetingStartedAt?: number;
    __endGreeting?: () => void;
  }
}

async function slowRuntime(page: Page) {
  await installFakeRuntime(page);
  await page.addInitScript(() => {
    HTMLAudioElement.prototype.play = function () {
      // The press first plays a silent clip to unlock audio (iOS); only a greeting clip counts.
      if (this.src.includes('/greetings/')) {
        window.__greetingStartedAt = performance.now();
        window.__endGreeting = () => this.dispatchEvent(new Event('ended'));
      }
      return Promise.resolve();
    };
    // The shared fake runtime, but Sarjy becomes ready only when the test says so: a network slower than the greeting.
    const factory = window.__SARJY_VOICE_RUNTIME_FACTORY__!;
    window.__SARJY_VOICE_RUNTIME_FACTORY__ = () => {
      const runtime = factory() as unknown as { connect: (...args: unknown[]) => Promise<void> };
      const connect = runtime.connect.bind(runtime);
      runtime.connect = async (...args: unknown[]) => {
        await new Promise<void>((resolve) => (window.__releaseConnect = resolve));
        return connect(...args);
      };
      return runtime as never;
    };
  });
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  await page.addInitScript(() => {
    localStorage.setItem('sarjy-language', 'en');
    // Three recent slow starts on this network: about 9 s from the hold to Sarjy being ready.
    const now = Date.now();
    localStorage.setItem('sarjy-connect-history', JSON.stringify([9000, 9000, 9000].map((ms) => ({ ms, at: now }))));
  });
});

test('on a slow network the greeting waits, then the stage says Almost ready until Sarjy connects', async ({
  page,
}) => {
  await page.route('**/api/v1/voice/connect-hint', (route) =>
    route.fulfill({ json: { enabled: true, livekit_url: 'wss://edge.invalid' } }),
  );
  await page.route('https://edge.invalid/**', (route) => route.abort());
  await mockSessions(page, {
    intro: { kind: 'short', text: 'Hi again, what can I help with?', asset: 'aura-2-thalia-en/short.mp3' },
  });
  await allowMicrophone(page);
  await slowRuntime(page);
  await gotoHistory(page);
  // The probe runs once the settings load; give it a moment to learn adaptive timing is on.
  await page.waitForTimeout(500);

  const pressedAt = await page.evaluate(() => performance.now());
  await page.locator('.orb-button').click();
  // The fixed rule would start the clip at 1.5 s; with ~9 s expected it waits (capped at 6 s).
  await page.waitForTimeout(2500);
  expect(await page.evaluate(() => window.__greetingStartedAt ?? null)).toBeNull();
  await expect.poll(() => page.evaluate(() => window.__greetingStartedAt ?? null), { timeout: 8000 }).not.toBeNull();
  const startedAfter = (await page.evaluate(() => window.__greetingStartedAt!)) - pressedAt;
  expect(startedAfter).toBeGreaterThan(5000);

  await page.evaluate(() => window.__endGreeting?.());
  await expect(page.locator('.status-line')).toHaveText('Almost ready…');

  await page.evaluate(() => window.__releaseConnect?.());
  await expect(page.locator('.status-line')).not.toHaveText('Almost ready…');
  await expect(page.getByRole('button', { name: 'Mute', exact: true })).toBeVisible();
  const history = await page.evaluate(() => JSON.parse(localStorage.getItem('sarjy-connect-history') ?? '[]'));
  expect(history).toHaveLength(4);
});

test('switched off, the greeting keeps the fixed 1.5 s rule', async ({ page }) => {
  await page.route('**/api/v1/voice/connect-hint', (route) => route.fulfill({ json: { enabled: false } }));
  await mockSessions(page, {
    intro: { kind: 'short', text: 'Hi again, what can I help with?', asset: 'aura-2-thalia-en/short.mp3' },
  });
  await allowMicrophone(page);
  await slowRuntime(page);
  await gotoHistory(page);
  await page.waitForTimeout(500);

  const pressedAt = await page.evaluate(() => performance.now());
  await page.locator('.orb-button').click();
  await expect.poll(() => page.evaluate(() => window.__greetingStartedAt ?? null), { timeout: 6000 }).not.toBeNull();
  const startedAfter = (await page.evaluate(() => window.__greetingStartedAt!)) - pressedAt;
  // The fixed 1.5 s rule plus a loaded CI browser, well clear of the 6 s adaptive hold this history would give.
  expect(startedAfter).toBeLessThan(4500);
  await page.evaluate(() => window.__endGreeting?.());
  await expect(page.locator('.status-line')).not.toHaveText('Almost ready…');
  await page.evaluate(() => window.__releaseConnect?.());
  await expect(page.getByRole('button', { name: 'Mute', exact: true })).toBeVisible();
});
