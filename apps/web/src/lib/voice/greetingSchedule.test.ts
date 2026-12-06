import { describe, expect, it } from 'vitest';
import {
  LEAD_MS,
  MAX_HOLD_MS,
  MIN_HOLD_MS,
  PROBE_BASE_MS,
  PROBE_ROUND_TRIPS,
  SHORT_CLIP_MS,
  expectedReadyMs,
  holdDelayMs,
} from './greetingSchedule';

describe('expectedReadyMs', () => {
  it('prefers the history, then the probe, else unknown', () => {
    expect(expectedReadyMs(4200, 300)).toBe(4200);
    expect(expectedReadyMs(null, 300)).toBe(PROBE_BASE_MS + PROBE_ROUND_TRIPS * 300);
    expect(expectedReadyMs(null, null)).toBeNull();
  });
});

describe('holdDelayMs', () => {
  it('keeps the fixed hold when nothing is known or the clip is the full introduction', () => {
    expect(holdDelayMs(null, 'short')).toBe(MIN_HOLD_MS);
    expect(holdDelayMs(9000, 'full')).toBe(MIN_HOLD_MS);
  });

  it('starts a short clip so it ends a moment before Sarjy is expected ready', () => {
    expect(holdDelayMs(6000, 'short')).toBe(6000 - SHORT_CLIP_MS - LEAD_MS);
    expect(holdDelayMs(6000, null)).toBe(6000 - SHORT_CLIP_MS - LEAD_MS);
  });

  it('never holds less than the fixed rule nor longer than the cap', () => {
    expect(holdDelayMs(2500, 'short')).toBe(MIN_HOLD_MS);
    expect(holdDelayMs(30_000, 'short')).toBe(MAX_HOLD_MS);
  });
});
