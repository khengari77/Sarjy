import { request } from '../api';
import { errorCode } from '../voice/errors';

export type ProposalKind = 'save' | 'replace';
export type ProposalDecision = 'confirm' | 'decline';

/**
 * A pending Ask-mode proposal for one chat. Mirrors `CurrentMemoryProposal` in the
 * generated `api.d.ts`, with `kind` narrowed and unknown shapes normalised below.
 */
export interface MemoryProposal {
  confirmation_id: string;
  text: string;
  kind: ProposalKind;
  created_at: string;
}

export interface ProposalEnvelope {
  proposal: MemoryProposal | null;
}

/** Unknown shapes are "no proposal": the card must never invent a pending fact. */
export function normalizeProposal(value: unknown): MemoryProposal | null {
  if (!value || typeof value !== 'object') return null;
  const record = value as Record<string, unknown>;
  if (typeof record.confirmation_id !== 'string' || !record.confirmation_id) return null;
  if (typeof record.text !== 'string' || !record.text) return null;
  return {
    confirmation_id: record.confirmation_id,
    text: record.text,
    kind: record.kind === 'replace' ? 'replace' : 'save',
    created_at: typeof record.created_at === 'string' ? record.created_at : '',
  };
}

export function proposalHeading(kind: ProposalKind): string {
  return kind === 'replace' ? 'Sarjy would like to update a saved fact' : 'Sarjy would like to remember this';
}

export function proposalCopy() {
  return {
    save: 'Save',
    decline: 'Not now',
    saving: 'Saving…',
    declining: 'Dismissing…',
    error: "Couldn't finish that. Nothing changed; try again.",
    expired: 'That suggestion is no longer pending. Nothing was saved.',
    sessionExpired: 'Your session expired. Sign in again, then retry.',
  };
}

const EXPIRED_CODES = new Set([
  'PROPOSAL_INVALID',
  'PROPOSAL_EXPIRED',
  'CONFIRMATION_NOT_FOUND',
  'CONFIRMATION_EXPIRED',
  'MEMORY_NOT_FOUND',
]);

export function proposalFailureText(error: unknown): string {
  const words = proposalCopy();
  const code = errorCode(error);
  if (code === 'WEB_AUTH_REQUIRED' || code === 'ACCOUNT_SESSION_REQUIRED' || code === 'HTTP_401') {
    return words.sessionExpired;
  }
  if (EXPIRED_CODES.has(code)) return words.expired;
  return words.error;
}

export async function loadProposal(conversationId: string): Promise<MemoryProposal | null> {
  const envelope = await request<ProposalEnvelope>(
    `conversations/${encodeURIComponent(conversationId)}/memory/proposal`,
  );
  return normalizeProposal(envelope?.proposal);
}

/** Confirm saves (or replaces) the fact; decline leaves memory untouched. */
export async function decideProposal(
  conversationId: string,
  confirmationId: string,
  decision: ProposalDecision,
): Promise<void> {
  await request<null>(
    `conversations/${encodeURIComponent(conversationId)}/memory/proposal/decision`,
    { confirmation_id: confirmationId, decision },
    undefined,
    { emptyBody: null },
  );
}
