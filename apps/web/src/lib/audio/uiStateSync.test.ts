import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createUiStateSync, uiPanel, UI_STATE_DEBOUNCE_MS, type UiState } from './uiStateSync';

const status = (text: string, source: 'transport' | 'agent' = 'transport') =>
  ({ type: 'status', source, text, epoch: 1 }) as const;

const base: UiState = { theme: 'dark', microphone_muted: false, panel: 'none' };

function harness() {
  const sent: Record<string, unknown>[] = [];
  const sync = createUiStateSync(async (event) => {
    sent.push(event);
  });
  return { sent, sync };
}

describe('ui.state sync', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('sends the state once a change settles, as one message of enums and booleans', () => {
    const { sent, sync } = harness();
    sync.update(base);
    sync.update({ ...base, theme: 'light' });
    expect(sent).toEqual([]);
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    expect(sent).toEqual([{ type: 'ui.state', theme: 'light', microphone_muted: false, panel: 'none' }]);
  });

  it('sends again on each change, and not for an unchanged state', () => {
    const { sent, sync } = harness();
    sync.update(base);
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    sync.update({ ...base });
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    expect(sent).toHaveLength(1);
    sync.update({ ...base, microphone_muted: true });
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    sync.update({ ...base, microphone_muted: true, panel: 'memories' });
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    expect(sent.slice(1)).toEqual([
      { type: 'ui.state', theme: 'dark', microphone_muted: true, panel: 'none' },
      { type: 'ui.state', theme: 'dark', microphone_muted: true, panel: 'memories' },
    ]);
  });

  it('re-sends the newest state when the room or the agent reports a status, never on disconnect', () => {
    const { sent, sync } = harness();
    sync.update(base);
    vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS);
    sync.handleEvent(status('disconnected'));
    sync.handleEvent(status('reconnecting'));
    expect(sent).toHaveLength(1);
    sync.handleEvent(status('connected'));
    sync.handleEvent(status('listening', 'agent'));
    expect(sent).toHaveLength(3);
    sync.handleEvent({ type: 'transcript', text: 'hi', final: true, segmentId: 's', speaker: 'user', epoch: 1 });
    expect(sent).toHaveLength(3);
  });

  it('sends nothing before the first state and survives a runtime that throws', () => {
    const { sent, sync } = harness();
    sync.handleEvent(status('connected'));
    expect(sent).toEqual([]);
    const broken = createUiStateSync(() => {
      throw new TypeError('no sendControl');
    });
    broken.update(base);
    expect(() => vi.advanceTimersByTime(UI_STATE_DEBOUNCE_MS)).not.toThrow();
  });

  it('names the panel in front, help first', () => {
    expect(uiPanel({ help: true, memories: true, history: true })).toBe('help');
    expect(uiPanel({ help: false, memories: true, history: true })).toBe('memories');
    expect(uiPanel({ help: false, memories: false, history: true })).toBe('history');
    expect(uiPanel({ help: false, memories: false, history: false })).toBe('none');
  });
});
