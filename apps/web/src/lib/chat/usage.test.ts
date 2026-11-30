import { afterEach, describe, expect, it, vi } from 'vitest';
import { limitReachedText, loadUsage, nearLimit, parseUsage, usageText } from './usage';

const at = '2026-11-30T18:40:00Z';

describe('parseUsage', () => {
  it('accepts the documented shape', () => {
    expect(parseUsage({ enabled: true, percent_used: 62, resets_at: at })).toEqual({
      enabled: true,
      percent_used: 62,
      resets_at: at,
    });
  });

  it.each([
    null,
    [],
    'x',
    { enabled: 'yes', percent_used: 1, resets_at: null },
    { enabled: true, percent_used: '62', resets_at: null },
    { enabled: true, percent_used: Number.NaN, resets_at: null },
    { enabled: true, percent_used: 1, resets_at: 5 },
    { enabled: true, percent_used: 1, resets_at: 'not a date' },
    { enabled: true, percent_used: 1 },
  ])('rejects %j', (value) => {
    expect(parseUsage(value)).toBeNull();
  });

  it('clamps the percentage to 0-100', () => {
    expect(parseUsage({ enabled: true, percent_used: 140, resets_at: null })?.percent_used).toBe(100);
  });
});

describe('usage text', () => {
  const time = new Date(at).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' });

  it('shows the reset time', () => {
    expect(usageText({ enabled: true, percent_used: 62, resets_at: at }, false, 'en-US')).toBe(
      `62% used, resets at ${time}`,
    );
  });

  it('omits the reset when there is none', () => {
    expect(usageText({ enabled: true, percent_used: 0, resets_at: null }, false)).toBe('0% used');
  });

  it('builds the limit message with and without a time', () => {
    expect(limitReachedText(at, false, 'en-US')).toBe(
      `You've reached your limit for now. You can talk again at ${time}.`,
    );
    expect(limitReachedText(null, false)).toBe("You've reached your limit for now.");
  });
});

describe('nearLimit', () => {
  it('warns from 80%', () => {
    expect(nearLimit({ enabled: true, percent_used: 79.9, resets_at: null })).toBe(false);
    expect(nearLimit({ enabled: true, percent_used: 80, resets_at: null })).toBe(true);
  });
});

describe('loadUsage', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('returns null on a failed request', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('down')));
    expect(await loadUsage()).toBeNull();
  });
});
