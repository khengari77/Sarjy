import { describe, expect, it } from 'vitest';
import type { BrowserStorage } from '../storage';
import {
  CONNECT_HISTORY_KEY,
  MAX_SAMPLES,
  MAX_SAMPLE_AGE_MS,
  historyEstimateMs,
  readConnectHistory,
  recordConnect,
} from './connectHistory';

function memory(initial: Record<string, string> = {}): BrowserStorage {
  const map = new Map(Object.entries(initial));
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => void map.set(key, value),
    removeItem: (key) => void map.delete(key),
  };
}

const NOW = 1_800_000_000_000;

describe('connect history', () => {
  it('needs three recent samples before it estimates', () => {
    const storage = memory();
    recordConnect(3000, NOW, storage);
    recordConnect(5000, NOW, storage);
    expect(historyEstimateMs(NOW, storage)).toBeNull();
    recordConnect(4000, NOW, storage);
    expect(historyEstimateMs(NOW, storage)).toBe(5000);
  });

  it('estimates the 75th percentile', () => {
    const storage = memory();
    for (const ms of [1000, 2000, 3000, 4000, 5000, 6000, 7000, 8000]) recordConnect(ms, NOW, storage);
    expect(historyEstimateMs(NOW, storage)).toBe(6000);
  });

  it('keeps only the newest samples and forgets old ones', () => {
    const storage = memory();
    recordConnect(9000, NOW - MAX_SAMPLE_AGE_MS - 1, storage);
    for (let index = 0; index < MAX_SAMPLES + 2; index += 1) recordConnect(1000 + index, NOW, storage);
    const samples = readConnectHistory(NOW, storage);
    expect(samples).toHaveLength(MAX_SAMPLES);
    expect(samples.some((sample) => sample.ms === 9000)).toBe(false);
    expect(samples.at(-1)?.ms).toBe(1000 + MAX_SAMPLES + 1);
  });

  it('ignores malformed storage and absurd samples', () => {
    expect(readConnectHistory(NOW, memory({ [CONNECT_HISTORY_KEY]: 'not json' }))).toEqual([]);
    expect(readConnectHistory(NOW, memory({ [CONNECT_HISTORY_KEY]: '{"ms":1}' }))).toEqual([]);
    const storage = memory();
    recordConnect(-5, NOW, storage);
    recordConnect(120_000, NOW, storage);
    recordConnect(Number.NaN, NOW, storage);
    expect(readConnectHistory(NOW, storage)).toEqual([]);
  });
});
