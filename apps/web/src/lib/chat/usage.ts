import { request } from '../api';

export type Usage = { enabled: boolean; percent_used: number; resets_at: string | null };

export const USAGE_WARN_PERCENT = 80;

/** The API response is untrusted: accept only the documented shape. */
export function parseUsage(value: unknown): Usage | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
  const v = value as Record<string, unknown>;
  if (typeof v.enabled !== 'boolean') return null;
  if (typeof v.percent_used !== 'number' || !Number.isFinite(v.percent_used)) return null;
  if (v.resets_at !== null && (typeof v.resets_at !== 'string' || Number.isNaN(Date.parse(v.resets_at)))) return null;
  return {
    enabled: v.enabled,
    percent_used: Math.min(100, Math.max(0, v.percent_used)),
    resets_at: v.resets_at,
  };
}

export async function loadUsage(): Promise<Usage | null> {
  try {
    return parseUsage(await request<unknown>('usage'));
  } catch {
    return null;
  }
}

export function nearLimit(usage: Usage): boolean {
  return usage.percent_used >= USAGE_WARN_PERCENT;
}

export function resetTime(resetsAt: string, locale?: string): string {
  return new Date(resetsAt).toLocaleTimeString(locale, { hour: 'numeric', minute: '2-digit' });
}

export function usageText(usage: Usage, arabic: boolean, locale?: string): string {
  const percent = Math.round(usage.percent_used);
  if (!usage.resets_at) return arabic ? `استُخدم ${percent}%` : `${percent}% used`;
  const time = resetTime(usage.resets_at, locale);
  return arabic ? `استُخدم ${percent}%، يُعاد الضبط عند ${time}` : `${percent}% used, resets at ${time}`;
}

export function limitReachedText(resetsAt: string | null, arabic: boolean, locale?: string): string {
  if (!resetsAt) return arabic ? 'بلغت حدّك حاليًا.' : "You've reached your limit for now.";
  const time = resetTime(resetsAt, locale);
  return arabic
    ? `بلغت حدّك حاليًا. يمكنك التحدث مجددًا عند ${time}.`
    : `You've reached your limit for now. You can talk again at ${time}.`;
}
