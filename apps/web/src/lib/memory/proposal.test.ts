import { afterEach, expect, it, vi } from 'vitest';
import {
  decideProposal,
  loadProposal,
  normalizeProposal,
  proposalCopy,
  proposalFailureText,
  proposalHeading,
} from './proposal';

afterEach(() => vi.unstubAllGlobals());

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

const PROPOSAL = {
  confirmation_id: 'conf-1',
  text: 'Lives in Riyadh',
  kind: 'save',
  created_at: '2026-11-20T10:00:00Z',
};

it('normalizes a pending proposal and treats unknown shapes as none', () => {
  expect(normalizeProposal(PROPOSAL)).toEqual(PROPOSAL);
  expect(normalizeProposal({ ...PROPOSAL, kind: 'merge' })).toMatchObject({ kind: 'save' });
  expect(normalizeProposal(null)).toBeNull();
  expect(normalizeProposal({ text: 'no id' })).toBeNull();
  expect(normalizeProposal({ confirmation_id: 'conf-1', text: '' })).toBeNull();
});

it('reads the pending proposal for the chat', async () => {
  const fetch = vi.fn().mockResolvedValue(json({ proposal: PROPOSAL }));
  vi.stubGlobal('fetch', fetch);
  await expect(loadProposal('c1')).resolves.toEqual(PROPOSAL);
  expect(fetch).toHaveBeenCalledWith(
    '/api/v1/conversations/c1/memory/proposal',
    expect.objectContaining({ method: 'GET' }),
  );

  fetch.mockResolvedValueOnce(json({ proposal: null }));
  await expect(loadProposal('c1')).resolves.toBeNull();
});

it('confirms through the decision route with the confirmation id', async () => {
  const fetch = vi.fn().mockResolvedValue(json({ proposal: null }));
  vi.stubGlobal('fetch', fetch);
  await decideProposal('c1', 'conf-1', 'confirm');
  const [url, init] = fetch.mock.calls[0] as [string, RequestInit];
  expect(url).toBe('/api/v1/conversations/c1/memory/proposal/decision');
  expect(init.method).toBe('POST');
  expect(JSON.parse(String(init.body))).toEqual({ confirmation_id: 'conf-1', decision: 'confirm' });
});

it('accepts an empty body after a decline', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
  await expect(decideProposal('c1', 'conf-1', 'decline')).resolves.toBeUndefined();
});

it('keeps a calm line when the proposal has expired', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: { code: 'PROPOSAL_EXPIRED' } }, 409)));
  let failure: unknown;
  try {
    await decideProposal('c1', 'conf-1', 'confirm');
  } catch (error) {
    failure = error;
  }
  expect(proposalFailureText(failure)).toBe('That suggestion is no longer pending. Nothing was saved.');
});

it('reports an unknown failure without claiming the save happened', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('', { status: 503 })));
  let failure: unknown;
  try {
    await decideProposal('c1', 'conf-1', 'confirm');
  } catch (error) {
    failure = error;
  }
  expect(proposalFailureText(failure)).toBe("Couldn't finish that. Nothing changed; try again.");
  expect(proposalFailureText(failure)).not.toContain('saved');
});

it('has the actions and headings', () => {
  expect(proposalCopy()).toMatchObject({ save: 'Save', decline: 'Not now' });
  expect(proposalHeading('replace')).toBe('Sarjy would like to update a saved fact');
  expect(proposalHeading('save')).toBe('Sarjy would like to remember this');
});
