import { expect, test, type Page } from '@playwright/test';
import { FACTS, mockApi, openMemoryPopup, waitForShell } from './memory-harness';

// Per-chat memory control: the mode segmented control (PUT), scope badges on
// saved facts, and the Ask-mode proposal card. The API is mocked at the proxy
// boundary so these cover the UI contracts only.

type Mode = 'off' | 'ask' | 'auto';

interface Proposal {
  confirmation_id: string;
  text: string;
  kind: 'save' | 'replace';
  created_at: string;
}

interface MemoryApiState {
  /** Per-chat override; null follows the account default. */
  mode: Mode | null;
  /** Account default used when there is no override. */
  accountMode: Mode;
  proposal: Proposal | null;
}

interface MemoryApiCalls {
  modePuts: unknown[];
  decisions: unknown[];
  proposalReads: number;
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(90_000);
  page.setDefaultTimeout(20_000);
  await page.addInitScript(() => localStorage.setItem('sarjy-language', 'en'));
});

/**
 * Layered over the memory harness: the conversation list now carries the
 * per-chat mode, and the mode/proposal routes answer from mutable state.
 */
async function mockMemoryControl(page: Page, state: MemoryApiState): Promise<MemoryApiCalls> {
  const calls: MemoryApiCalls = { modePuts: [], decisions: [], proposalReads: 0 };
  const effective = () => state.mode ?? state.accountMode;

  // Registered after the harness, so this handler wins (last route first).
  await page.route('**/api/v1/conversations', (route) => {
    if (route.request().method() !== 'GET') {
      return route.fulfill({ json: { id: 'c-new', title: 'New conversation', revision: 0 } });
    }
    return route.fulfill({
      json: [
        {
          id: 'c1',
          title: 'Trip to Paris',
          revision: 0,
          memory_mode: state.mode,
          effective_memory_mode: effective(),
        },
      ],
    });
  });

  await page.route('**/api/v1/conversations/*/memory-mode', (route) => {
    const body = route.request().postDataJSON() as { mode: Mode | null };
    calls.modePuts.push(body);
    if (route.request().method() === 'PUT') state.mode = body.mode;
    return route.fulfill({
      json: {
        id: 'c1',
        title: 'Trip to Paris',
        revision: 1,
        memory_mode: state.mode,
        effective_memory_mode: effective(),
      },
    });
  });

  await page.route('**/api/v1/conversations/*/memory/proposal/decision', (route) => {
    const body = route.request().postDataJSON() as { confirmation_id: string; decision: string };
    calls.decisions.push(body);
    if (body.decision === 'confirm' || body.decision === 'decline') state.proposal = null;
    return route.fulfill({ json: { proposal: null } });
  });

  await page.route('**/api/v1/conversations/*/memory/proposal', (route) => {
    calls.proposalReads += 1;
    return route.fulfill({ json: { proposal: state.proposal } });
  });

  return calls;
}

async function open(page: Page, state: MemoryApiState, facts = FACTS) {
  const base = await mockApi(page, facts);
  const calls = await mockMemoryControl(page, state);
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto('/');
  await waitForShell(page);
  await page.locator('#shell-left').getByRole('button', { name: 'Trip to Paris', exact: true }).click();
  const panel = await openMemoryPopup(page);
  return { panel, calls, base };
}

const emptyState = (): MemoryApiState => ({ mode: null, accountMode: 'auto', proposal: null });

test('the mode control shows the effective mode and PUTs a per-chat override, then clears it', async ({ page }) => {
  const state = emptyState();
  const { panel, calls } = await open(page, state);
  const control = panel.getByTestId('chat-memory-mode');
  const effective = control.getByTestId('chat-memory-effective');

  await expect(control).toBeVisible();
  await expect(control).toContainText('This setting applies to this chat only');
  await expect(effective).toContainText('Automatic — account default (all chats)');
  await expect(control.getByRole('button', { name: 'Follow my default' })).toHaveAttribute('aria-pressed', 'true');

  await control.getByRole('button', { name: 'Off', exact: true }).click();
  await expect(effective).toContainText('Off — this chat only');
  await expect(control.getByRole('button', { name: 'Off', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(control.getByRole('button', { name: 'Follow my default' })).toHaveAttribute('aria-pressed', 'false');
  expect(calls.modePuts).toEqual([{ mode: 'off' }]);

  await control.getByRole('button', { name: 'Follow my default' }).click();
  await expect(effective).toContainText('Automatic — account default (all chats)');
  expect(calls.modePuts).toEqual([{ mode: 'off' }, { mode: null }]);
});

test('each saved fact carries a scope badge for its lifetime', async ({ page }) => {
  const facts = [FACTS[0], { ...FACTS[1], scope: 'conversation' }];
  const { panel } = await open(page, emptyState(), facts);

  const globalRow = panel.locator('li.memory-row', { hasText: 'Prefers tea over coffee' });
  await expect(globalRow.getByTestId('memory-scope-badge')).toHaveText('Kept across chats');
  await expect(globalRow.getByTestId('memory-scope-badge')).toHaveAttribute('data-scope', 'global');

  const chatRow = panel.locator('li.memory-row', { hasText: 'Lives in Riyadh' });
  await expect(chatRow.getByTestId('memory-scope-badge')).toHaveText('This chat only');
  await expect(chatRow.getByTestId('memory-scope-badge')).toHaveAttribute('data-scope', 'conversation');
});

test('a pending proposal appears in a live region and Save confirms it', async ({ page }) => {
  const state = emptyState();
  state.proposal = {
    confirmation_id: 'conf-1',
    text: 'Lives in Riyadh',
    kind: 'save',
    created_at: '2026-11-20T10:00:00Z',
  };
  const { panel, calls } = await open(page, state);

  const card = panel.getByTestId('memory-proposal');
  await expect(card).toBeVisible();
  await expect(card).toContainText('Sarjy would like to remember this');
  await expect(card).toContainText('Lives in Riyadh');
  await expect(panel.getByTestId('memory-proposal-region')).toHaveAttribute('aria-live', 'polite');

  for (const name of ['Save', 'Not now']) {
    const box = (await card.getByRole('button', { name, exact: true }).boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(44);
    expect(box.height).toBeGreaterThanOrEqual(44);
  }

  await card.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(card).toHaveCount(0);
  expect(calls.decisions).toEqual([{ confirmation_id: 'conf-1', decision: 'confirm' }]);
  expect(state.proposal).toBeNull();
});

test('Not now declines the proposal without saving and the card hides', async ({ page }) => {
  const state = emptyState();
  state.proposal = {
    confirmation_id: 'conf-2',
    text: 'Prefers tea over coffee',
    kind: 'replace',
    created_at: '2026-11-20T10:00:00Z',
  };
  const { panel, calls } = await open(page, state);

  const card = panel.getByTestId('memory-proposal');
  await expect(card).toContainText('Sarjy would like to update a saved fact');
  await card.getByRole('button', { name: 'Not now', exact: true }).click();
  await expect(card).toHaveCount(0);
  expect(calls.decisions).toEqual([{ confirmation_id: 'conf-2', decision: 'decline' }]);
  expect(state.proposal).toBeNull();
});

test('the proposal card stays hidden when nothing is pending', async ({ page }) => {
  const { panel } = await open(page, emptyState());
  await expect(panel.getByTestId('memory-proposal')).toHaveCount(0);
});
