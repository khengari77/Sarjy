import { expect, test, type Page } from '@playwright/test';
import { FACTS, mockApi, openMemoryPopup, waitForShell } from './memory-harness';
import { openStoredChat } from './support/openStoredChat';

// UI polish U3: "What Sarjy remembers" reads in plain words and in a fixed order, deleted facts never show, and a
// reply that failed before saying anything is one plain line, not an empty "Sarjy · Failed" card.

const block = (id: string, text: string, state: string, reason: string | null = null) => ({
  id,
  kind: 'memory',
  role: 'system',
  text,
  truncated: false,
  estimated_tokens: 8,
  state,
  reason,
});

async function mockBlocks(page: Page) {
  await page.route('**/api/v1/conversations/*/context/blocks*', (route) =>
    route.fulfill({
      json: {
        blocks: [
          block('mem-tea', 'Prefers tea over coffee', 'included'),
          block('mem-gone', 'Old address on Main Street', 'blocked', 'deleted'),
        ],
        budget: { used_chars: 120, limit_chars: 4000 },
      },
    }),
  );
}

async function open(page: Page, width: number) {
  await page.setViewportSize({ width, height: 900 });
  await page.goto('/');
  await waitForShell(page);
  await openStoredChat(page, 'Trip to Paris');
  return openMemoryPopup(page);
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

for (const width of [1280, 390]) {
  test(`at ${width}px the Memory popup keeps its order and plain words, and never shows a deleted fact`, async ({
    page,
  }) => {
    await mockApi(page, [
      ...FACTS,
      { ...FACTS[1], id: 'mem-old', content: 'Lived in Jeddah', status: 'superseded', version: 1 },
    ]);
    await mockBlocks(page);
    const panel = await open(page, width);
    const dialog = page.getByRole('dialog', { name: 'What Sarjy remembers', exact: true });
    await expect(dialog.getByRole('heading', { name: 'What Sarjy remembers' })).toBeVisible();
    await expect(panel.getByTestId('mind-strip').locator('.mind-chip')).toHaveCount(1);

    // 1 mode, 2 search, 3 active facts, 4 Hidden (folded), then earlier versions, 6 used in this chat, 7 About.
    const order = await panel.evaluate((root) => {
      const top = (selector: string) => root.querySelector(selector)!.getBoundingClientRect().top;
      return [
        top('[data-testid="chat-memory-mode"]'),
        top('form[role="search"]'),
        top('.memory-rows .memory-row'),
        top('[data-testid="memory-hidden-group"]'),
        top('[data-testid="memory-earlier-group"]'),
        top('[data-testid="mind-strip"]'),
        top('[data-testid="memory-about"]'),
      ];
    });
    expect(order).toEqual([...order].sort((a, b) => a - b));

    // Hidden facts and earlier versions are folded away; each row's details wait behind "Details".
    await expect(panel.getByTestId('memory-hidden-group')).not.toHaveAttribute('open', '');
    await expect(panel.locator('li.memory-row', { hasText: 'Hotel in Paris' })).toBeHidden();
    await expect(panel.locator('li.memory-row', { hasText: 'Lived in Jeddah' })).toBeHidden();
    const tea = panel.locator('li.memory-row', { hasText: 'Prefers tea over coffee' });
    await expect(tea).toContainText('Used in this chat');
    await expect(tea.locator('.memory-revision')).toBeHidden();
    await tea.locator('.memory-details summary').click();
    await expect(tea.locator('.memory-revision')).toHaveText(/^Version 1/);
    await expect(tea.locator('.memory-id')).toBeVisible();

    // A deleted fact is gone: no row and no "Deleted" chip.
    await expect(dialog).not.toContainText('Old address on Main Street');
    await expect(dialog).not.toContainText('Deleted');

    // Plain words everywhere you can see, with every fold opened.
    for (let pass = 0; pass < 3; pass += 1) {
      for (const summary of await dialog.locator('details:not([open]) > summary').all()) {
        if (await summary.isVisible()) await summary.click();
      }
    }
    const visible = (await dialog.innerText()).toLowerCase();
    for (const word of ['candidate', 'compiled', 'compiler', 'prompt', 'budget', 'block', 'revision']) {
      expect(visible, `"${word}" is visible`).not.toContain(word);
    }
    // "Used in this chat" is a sentence-case heading, not capitals.
    const strip = panel.getByTestId('mind-strip');
    await expect(strip.getByRole('heading', { name: 'Used in this chat' })).toBeVisible();
    await expect(strip.locator('.mind-chip-state')).toHaveCSS('text-transform', 'none');
  });
}

test('a reply that failed before saying anything shows one plain line, not an empty Failed card', async ({ page }) => {
  const calls = await mockApi(page);
  calls.setTurns([
    { id: 't1', role: 'user', text: 'What is the weather?', status: 'completed' },
    { id: 't2', role: 'assistant', text: '', status: 'failed' },
  ]);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto('/');
  await waitForShell(page);
  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  await page.getByRole('button', { name: 'Show settings and transcript' }).click();
  await page.locator('#shell-right').getByRole('tab', { name: 'Transcript' }).click();

  const turn = page.locator('#drawer-panel-transcript .turn').nth(1);
  await expect(turn.getByTestId('failed-reply')).toHaveText("Sarjy couldn't answer this one.");
  await expect(turn.locator('small')).toHaveText('Sarjy');
  await expect(turn.getByRole('button', { name: 'Why this answer' })).toHaveCount(0);
});

for (const width of [360, 390]) {
  test(`at ${width}px the per-chat memory choices fit on one row`, async ({ page }) => {
    await mockApi(page);
    await mockBlocks(page);
    await open(page, width);
    const control = page.getByTestId('chat-memory-mode');
    const buttons = control.getByRole('button');
    await expect(buttons).toHaveCount(4);
    // The short "Default" keeps the four on one row; its accessible name is still the full phrase.
    await expect(control.getByRole('button', { name: 'Follow my default' })).toHaveText('Default');
    const tops = await buttons.evaluateAll((els) => els.map((el) => Math.round(el.getBoundingClientRect().top)));
    expect(new Set(tops).size).toBe(1);
  });
}
