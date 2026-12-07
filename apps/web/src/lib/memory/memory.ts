import type { components } from '../../../../../packages/contracts/api';
import { request } from '../api';
import { errorCode } from '../voice/errors';

export type MemoryList = components['schemas']['MemoryList'];
export type MemoryListItem = components['schemas']['MemoryListItem'];
export type MemorySearchResult = components['schemas']['MemoryResult'];

export interface MemorySearchHit extends MemorySearchResult {
  distance: number | null;
}

export interface MemoryLabels {
  stored: true;
  retrieved: boolean;
  /** In the compiler's bounded candidate set for the next turn. */
  candidate: boolean;
  /** Active and not excluded, but not necessarily inside the candidate window. */
  eligible: boolean;
  excluded: boolean;
  summary: string;
}

export interface MemoryRow {
  item: MemoryListItem;
  labels: MemoryLabels;
}

const STATUS_LABELS: Record<string, string> = {
  active: 'Current version',
  superseded: 'Earlier version (corrected)',
  hidden: 'Hidden',
  inactive: 'Inactive',
  excluded: 'Excluded',
};

export function shortId(value: string | null): string {
  if (!value) return '';
  return value.length > 12 ? `${value.slice(0, 8)}…` : value;
}

export function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? 'Stored fact';
}

/**
 * The explorer must never conflate persistence, retrieval, candidate
 * eligibility and conversation exclusions. Every dimension is returned
 * separately; the summary only names the strongest true state.
 *
 * "Candidate" is deliberately not "included": the compiler builds its prompt
 * from this candidate set and can still trim it with the character budget, so
 * the UI must not promise the fact reached the model.
 */
export function labelsFor(item: MemoryListItem, retrieved: boolean): MemoryLabels {
  const excluded = item.excluded_in_conversation === true;
  const active = item.status === 'active';
  const candidate = !excluded && active && item.included_in_conversation === true;
  const eligible = !excluded && active && item.candidate_eligible === true;
  let summary: string;
  // Plain words for people: "Used in this chat" still means "may be used", never a promise.
  if (!active) {
    summary = statusLabel(item.status);
  } else if (excluded) {
    summary = 'Forgotten in this chat';
  } else if (candidate) {
    summary = 'Used in this chat';
  } else if (eligible) {
    summary = 'Not used in this chat right now';
  } else {
    summary = 'Saved';
  }
  return { stored: true, retrieved, candidate, eligible, excluded, summary };
}

export function retrievedIds(results: readonly MemorySearchResult[]): Set<string> {
  return new Set(results.map((result) => result.id));
}

export function formatTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('en', {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function provenance(item: MemoryListItem): string {
  const parts = ['From chat ' + shortId(item.source_conversation_id)];
  if (item.source_turn_id) parts.push('message ' + shortId(item.source_turn_id));
  if (item.supersedes_id) parts.push('corrects ' + shortId(item.supersedes_id));
  return parts.join(' · ');
}

/**
 * Read-side failure copy. A list refresh that fails must never borrow a
 * mutation's "Nothing was changed" line: a confirmed exclusion is still in
 * effect even when the refresh does not come back.
 */
export function friendlyListError(code: string): string {
  if (code === 'WEB_AUTH_REQUIRED') {
    return 'Saved facts could not be reloaded: the session expired. Sign in again; any confirmed change still stands.';
  }
  return 'Saved facts could not be reloaded. Any confirmed change still stands; retry to refresh the list.';
}

export function friendlyMemoryError(code: string): string {
  switch (code) {
    case 'EMBEDDINGS_NOT_CONFIGURED':
    case 'EMBEDDINGS_UNAVAILABLE':
      return 'Search is unavailable in this deployment. Your saved facts are still listed.';
    case 'REVISION_CONFLICT':
      return 'This conversation changed while you were deciding. Nothing was excluded; review the latest context and try again.';
    case 'OPERATION_ALREADY_RESTORED':
      return 'That exclusion was already undone.';
    case 'MEMORY_NOT_FOUND':
      return 'That saved fact no longer exists.';
    case 'CONTEXT_PROPOSALS_NOT_CONFIGURED':
      return 'Context changes are unavailable in this deployment. Nothing was changed.';
    case 'DAILY_BUDGET_EXHAUSTED':
      return 'The daily search allowance is exhausted. Nothing was changed.';
    default:
      return 'The memory service did not confirm the change. Nothing was changed.';
  }
}

export async function loadMemories(conversationId: string | null, offset = 0, limit = 50): Promise<MemoryList> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  if (conversationId) params.set('conversation_id', conversationId);
  return request<MemoryList>(`memories?${params.toString()}`);
}

/** Cosine distance under which a hit with no shared word still counts as about the same thing. */
export const SEARCH_MAX_DISTANCE = 0.5;

const wordsOf = (text: string) =>
  (text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter((word) => word.length >= 3);

/** Same word, or one is the start of the other ("live" and "lives"). */
const sameWord = (a: string, b: string) => a.startsWith(b) || b.startsWith(a);

/**
 * The semantic search returns the nearest few facts however far away they are, so with a short list every
 * fact "matches" every query. Keep a hit only if it shares a word with the query or is clearly near.
 */
export function relevantHits<T extends { content: string; distance?: number | null }>(
  query: string,
  hits: readonly T[],
): T[] {
  const wanted = wordsOf(query);
  return hits.filter((hit) => {
    if (typeof hit.distance === 'number' && hit.distance <= SEARCH_MAX_DISTANCE) return true;
    const have = wordsOf(hit.content);
    return wanted.some((word) => have.some((other) => sameWord(word, other)));
  });
}

export async function searchMemories(conversationId: string, query: string, limit = 10): Promise<MemorySearchHit[]> {
  return request<MemorySearchHit[]>('memories/search', {
    conversation_id: conversationId,
    query,
    limit,
  });
}

export type MemoryVisibility = components['schemas']['MemoryVisibility'];
export type VisibilityAction = 'hide' | 'unhide' | 'delete';

/** Hide and restore apply to the memory everywhere; delete is permanent. All three are idempotent. */
export function changeVisibility(memoryId: string, action: VisibilityAction): Promise<MemoryVisibility> {
  const path = `memories/${encodeURIComponent(memoryId)}`;
  if (action === 'delete') return request<MemoryVisibility>(path, undefined, 'DELETE');
  return request<MemoryVisibility>(`${path}/${action}`, {});
}

const ACTION_COPY: Record<VisibilityAction, string> = {
  hide: 'hide',
  unhide: 'restore',
  delete: 'delete',
};

/** Short, non-alarming per-row copy. The row is left exactly as it was. */
export function visibilityFailureText(action: VisibilityAction, error: unknown): string {
  if (errorCode(error) === 'WEB_AUTH_REQUIRED') return 'Your session expired. Sign in again, then retry.';
  return `Couldn't ${ACTION_COPY[action]} this memory. Nothing changed; try again.`;
}

/** Search matches that sit in neither loaded list (hidden rows are shown separately). */
export function matchesOutsideLoaded(results: readonly MemorySearchResult[], ...loaded: readonly MemoryListItem[][]) {
  const known = new Set(loaded.flat().map((item) => item.id));
  return results.filter((result) => !known.has(result.id)).length;
}
