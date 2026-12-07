import { expect, test, type Page } from '@playwright/test';
import { openStoredChat } from './support/openStoredChat';

// The phone chat screen (≤655px, measured: below 656px the 328px drawer covers more than half the screen): a chat's
// messages on the stage above a compact orb; wider screens keep the orb-centred stage and its one-line caption.

const CHAT = { id: 'c1', title: 'Riyadh weather', revision: 0 };
const TURNS = [
  { id: 't1', role: 'user', text: 'What is the weather in Riyadh?', status: 'completed' },
  { id: 't2', role: 'assistant', text: 'It is 31°C and sunny.', status: 'completed' },
];

function manyTurns(count: number) {
  return Array.from({ length: count }, (_, index) => ({
    id: `m${index}`,
    role: index % 2 ? 'assistant' : 'user',
    text: `Message number ${index} with enough words to take a line or two on a phone screen.`,
    status: 'completed',
  }));
}

async function mockData(page: Page, turns: object[] = TURNS) {
  await page.route('**/api/v1/demo-session', (route) => route.fulfill({ json: { id: 'owner' } }));
  await page.route('**/api/v1/conversations', (route) =>
    route.fulfill({
      json: route.request().method() === 'GET' ? [CHAT] : { id: 'c-new', title: 'New conversation', revision: 0 },
    }),
  );
  await page.route('**/api/v1/conversations/*/turns', (route) =>
    route.fulfill({ json: new URL(route.request().url()).pathname.includes('/c1/') ? turns : [] }),
  );
  await page.route('**/api/v1/conversations/*/tool-calls', (route) => route.fulfill({ json: [] }));
}

async function installFakeRuntime(page: Page) {
  await page.addInitScript(() => {
    const stream = { getTracks: () => [] } as unknown as MediaStream;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: async () => stream },
    });
    class FakeRuntime {
      __epoch = 0;
      handlers = new Set<(event: unknown) => void>();
      get epoch() {
        return this.__epoch;
      }
      subscribe(handler: (event: unknown) => void) {
        this.handlers.add(handler);
        return () => this.handlers.delete(handler);
      }
      simulate(event: Record<string, unknown>) {
        for (const handler of [...this.handlers]) handler({ ...event, epoch: this.__epoch });
      }
      async connect() {
        this.__epoch += 1;
        this.simulate({ type: 'status', source: 'transport', text: 'connected' });
        this.simulate({ type: 'status', source: 'agent', text: 'listening' });
      }
      async disconnect() {}
      async cancelConnect() {}
      async startMicrophone() {}
      async stopMicrophone() {}
      async sendText() {}
      async resumeAudio() {}
      async interrupt() {}
      microphoneStream() {
        return null;
      }
    }
    window.__SARJY_VOICE_RUNTIME_FACTORY__ = () => new FakeRuntime();
  });
  await page.route('**/api/v1/voice/sessions', (route) =>
    route.fulfill({
      json: { id: 'sess-1', url: 'ws://fake.invalid', token: 'fake', expires_at: new Date(Date.now() + 600_000) },
    }),
  );
  await page.route('**/api/v1/voice/sessions/*/end', (route) => route.fulfill({ json: {} }));
}

async function open(page: Page, width: number, turns: object[] = TURNS, height = 800) {
  await page.setViewportSize({ width, height });
  await mockData(page, turns);
  await page.goto('/');
  await openStoredChat(page, CHAT.title);
}

const orbWidth = async (page: Page) => (await page.locator('.orb-wrap').boundingBox())?.width ?? 0;

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

test('at 655px a chat lists its messages above a compact orb; at 656px the stage is unchanged', async ({ page }) => {
  await open(page, 655);
  const list = page.getByTestId('stage-messages');
  await expect(list).toBeVisible();
  const messages = list.getByRole('region', { name: 'Messages' });
  await expect(messages.getByText('What is the weather in Riyadh?')).toBeVisible();
  await expect(messages.getByText('It is 31°C and sunny.')).toBeVisible();
  await expect(messages.getByRole('button', { name: /Why this answer/ })).toBeVisible();
  // Yours on the inline end, Sarjy's on the start.
  const mine = await messages.locator('.turn').first().boundingBox();
  const sarjy = await messages.locator('.turn.assistant').boundingBox();
  expect((mine?.x ?? 0) + (mine?.width ?? 0)).toBeGreaterThan((sarjy?.x ?? 0) + (sarjy?.width ?? 0));
  expect(sarjy?.x ?? 999).toBeLessThan(mine?.x ?? 0);
  expect(Math.round(await orbWidth(page))).toBe(72);
  await expect(page.locator('.caption-bubble')).toBeHidden();
  // The orb sits below the list, above the composer.
  const listBox = await list.boundingBox();
  const orbBox = await page.locator('.orb-wrap').boundingBox();
  expect((listBox?.y ?? 0) + (listBox?.height ?? 0)).toBeLessThanOrEqual((orbBox?.y ?? 0) + 1);

  await page.setViewportSize({ width: 656, height: 800 });
  await expect(list).toBeHidden();
  await expect(page.locator('.caption-bubble')).toBeVisible();
  expect(await orbWidth(page)).toBeGreaterThan(140);
});

test('a long chat opens on its newest message, and only the list scrolls', async ({ page }) => {
  await open(page, 390, manyTurns(30), 844);
  const list = page.getByTestId('stage-messages');
  await expect(list.getByText('Message number 29', { exact: false })).toBeInViewport();
  const scroll = await list.evaluate((el) => ({ top: el.scrollTop, room: el.scrollHeight - el.clientHeight }));
  expect(scroll.room).toBeGreaterThan(0);
  expect(scroll.room - scroll.top).toBeLessThanOrEqual(48);
  // The page itself does not scroll, so the orb and composer stay put.
  const stage = await page.locator('.voice-stage').evaluate((el) => el.scrollHeight - el.clientHeight);
  expect(stage).toBeLessThanOrEqual(1);
  await expect(page.locator('.orb-wrap')).toBeInViewport();
  await expect(page.getByPlaceholder('Write a message…')).toBeInViewport();
});

test('turning a phone to portrait shows the newest message, not the oldest', async ({ page }) => {
  // Wider than 655px first (a phone held sideways), so the list is hidden while the chat opens.
  await open(page, 700, manyTurns(30), 844);
  await page.setViewportSize({ width: 390, height: 844 });
  const list = page.getByTestId('stage-messages');
  await expect(list).toBeVisible();
  await expect(list.getByText('Message number 29', { exact: false })).toBeInViewport();
});

test('the newest message ends fully inside the list, even when the content grows after it opened', async ({ page }) => {
  await open(page, 390, manyTurns(30), 664);
  const list = page.getByTestId('stage-messages');
  const fullyInside = () =>
    list.evaluate((el) => {
      const last = [...el.querySelectorAll('.turn')].at(-1)!.getBoundingClientRect();
      return last.bottom <= el.getBoundingClientRect().bottom + 0.5;
    });
  await expect.poll(fullyInside).toBe(true);
  // Late growth (a reply arriving, fonts or receipt buttons loading): the list follows it down.
  await list.evaluate((el) => {
    const last = [...el.querySelectorAll('.turn p')].at(-1) as HTMLElement;
    last.textContent += ' And a much longer ending that wraps onto several more lines on a phone screen.'.repeat(3);
  });
  await expect.poll(fullyInside).toBe(true);
});

test('Why this answer opens a full-screen sheet on a phone, and closing it returns to the chat', async ({ page }) => {
  await page.route('**/api/v1/conversations/*/turns/*/context', (route) =>
    route.fulfill({
      json: {
        turn_id: 't2',
        revision: 1,
        prompt_sha256: 'abcdef123456',
        history_count: 1,
        included: [],
        excluded: [],
        budget: { used_chars: 20, limit_chars: 100 },
        previous_turn_id: null,
        diff: { added: [], removed: [] },
      },
    }),
  );
  await open(page, 390, TURNS, 664);
  const why = page.getByTestId('stage-messages').getByRole('button', { name: /Why this answer/ });
  await why.click();
  const sheet = page.getByRole('dialog');
  await expect(sheet).toBeVisible();
  // Full screen, outside the message list, with its close button in view.
  // It slides in; measured once settled.
  await expect.poll(async () => (await sheet.boundingBox())!.y).toBeLessThanOrEqual(2);
  const box = await sheet.boundingBox();
  expect(box!.width).toBeGreaterThanOrEqual(380);
  expect(box!.height).toBeGreaterThanOrEqual(650);
  const close = sheet.getByRole('button', { name: /close/i });
  await expect(close).toBeInViewport();
  await close.click();
  await expect(sheet).toHaveCount(0);
  await expect(why).toBeFocused();
});

test('the compact orb starts a call and grows while it is live', async ({ page }) => {
  await installFakeRuntime(page);
  await open(page, 390, TURNS, 844);
  expect(Math.round(await orbWidth(page))).toBe(72);
  await page.locator('.orb-button').click();
  await expect(page.getByRole('button', { name: 'End call', exact: true })).toBeVisible();
  await expect.poll(async () => Math.round(await orbWidth(page))).toBe(140);
  await expect(page.getByTestId('stage-messages').getByText('It is 31°C and sunny.')).toBeVisible();
});

test('a new empty chat keeps the big orb and its welcome', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await mockData(page);
  await page.goto('/');
  await expect(page.locator('.orb-button[data-renderer]:not([data-renderer="static"])')).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByTestId('stage-messages')).toHaveCount(0);
  await expect(page.locator('.hero-title')).toBeVisible();
  expect(await orbWidth(page)).toBeGreaterThan(150);
});

test('at 320px the chat screen has no horizontal overflow', async ({ page }) => {
  await open(page, 320, manyTurns(6), 640);
  await expect(page.getByTestId('stage-messages')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});
