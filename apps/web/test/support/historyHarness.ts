import { expect, type Locator, type Page } from '@playwright/test';

export const CHATS = [
  { id: 'c1', title: 'Trip to Paris', revision: 0 },
  { id: 'c2', title: 'ميزانية Tripoli', revision: 0 },
  { id: 'c3', title: 'Work ideas', revision: 0 },
];

export async function mockHistory(page: Page, chats = CHATS) {
  let listCalls = 0;
  let created = 0;
  const turns: string[] = [];
  const deleted = new Set<string>();
  const renamed = new Map<string, string>();
  await page.route('**/api/v1/conversations', async (route) => {
    if (route.request().method() === 'GET') {
      listCalls += 1;
      await route.fulfill({
        json: chats
          .filter((chat) => !deleted.has(chat.id))
          .map((chat) => ({ ...chat, title: renamed.get(chat.id) ?? chat.title })),
      });
    } else {
      created += 1;
      await route.fulfill({ json: { id: 'c-new', title: 'New conversation', revision: 0 } });
    }
  });
  await page.route(/\/api\/v1\/conversations\/[^/?]+(\?.*)?$/, async (route) => {
    if (route.request().method() !== 'DELETE') {
      await route.fallback();
      return;
    }
    const id = new URL(route.request().url()).pathname.split('/').pop()!;
    deleted.add(id);
    await route.fulfill({ status: 204 });
  });
  await page.route('**/api/v1/conversations/*/title', async (route) => {
    const id = new URL(route.request().url()).pathname.split('/').at(-2)!;
    const title = String((route.request().postDataJSON() as { title: string }).title).trim();
    renamed.set(id, title);
    await route.fulfill({ json: { id, title, revision: 0 } });
  });
  await page.route('**/api/v1/conversations/*/turns', async (route) => {
    turns.push(route.request().url());
    await route.fulfill({ json: [] });
  });
  await page.route('**/api/v1/conversations/*/tool-calls', async (route) => {
    await route.fulfill({ json: [] });
  });
  await page.route('**/api/v1/demo-session', async (route) => {
    await route.fulfill({ json: { id: 'owner' } });
  });
  return {
    listCalls: () => listCalls,
    created: () => created,
    deleted: () => [...deleted],
    renamed: () => Object.fromEntries(renamed),
    /** A rename the server made on its own (a voice command), seen by the next list request. */
    renameOnServer: (id: string, title: string) => void renamed.set(id, title),
    turns,
  };
}

export async function allowMicrophone(page: Page) {
  await page.addInitScript(() => {
    const stream = { getTracks: () => [] } as unknown as MediaStream;
    Object.defineProperty(navigator, 'mediaDevices', {
      configurable: true,
      value: { getUserMedia: async () => stream },
    });
  });
}

export async function installFakeRuntime(page: Page) {
  await page.addInitScript(() => {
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
      emit(event: Record<string, unknown>) {
        for (const handler of [...this.handlers]) handler({ ...event, epoch: this.__epoch });
      }
      async connect() {
        this.__epoch += 1;
        this.emit({ type: 'status', source: 'transport', text: 'connected' });
        this.emit({ type: 'status', source: 'agent', text: 'listening' });
      }
      async disconnect() {
        this.__epoch += 1;
      }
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
}

export async function mockSessions(page: Page) {
  const ends: string[] = [];
  await page.route('**/api/v1/voice/sessions', async (route) => {
    await route.fulfill({
      json: {
        id: 'sess-1',
        url: 'ws://fake.invalid',
        token: 'fake',
        expires_at: new Date(Date.now() + 600_000).toISOString(),
      },
    });
  });
  await page.route('**/api/v1/voice/sessions/*/end', async (route) => {
    ends.push(route.request().url());
    await route.fulfill({ json: {} });
  });
  return ends;
}

/** The shared machine can drop hydration or return a 500 during a cold vite
 *  compile. Wait for the hydrated shell, reloading if the module graph never
 *  took over, before asserting on real history rows. */
export async function gotoHistory(page: Page) {
  for (let attempt = 0; attempt < 4; attempt += 1) {
    await page.goto('/', { waitUntil: 'domcontentloaded' });
    const ready = await page
      .locator('.orb-button[data-renderer]:not([data-renderer="static"])')
      .waitFor({ timeout: 15_000 })
      .then(
        () => true,
        () => false,
      );
    if (ready) return;
  }
}

/** The selected row paints through a background transition, so assert the colour
 *  the transition ends on, not the first frame it passes through. The pointer is
 *  moved off the row first because hover outranks the selection background. */
export async function expectSelectionBackground(page: Page, item: Locator) {
  await page.mouse.move(0, 0);
  const resolve = () =>
    item.evaluate((element) => {
      const parent = element.parentElement;
      if (!parent) throw new Error('selected row has no parent to probe');
      const probe = document.createElement('span');
      probe.style.background = getComputedStyle(element).getPropertyValue('--surface-raised');
      parent.append(probe);
      const expected = getComputedStyle(probe).backgroundColor;
      probe.remove();
      return { expected, background: getComputedStyle(element).backgroundColor };
    });

  const { expected } = await resolve();
  // A missing token would leave both sides transparent and pass with no selection.
  expect(expected).not.toBe('rgba(0, 0, 0, 0)');
  await expect.poll(async () => (await resolve()).background).toBe(expected);
}
