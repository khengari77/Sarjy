import type { VoiceEvent } from './voice-runtime';

/** Which panel is in front; the help pop-up covers the others. */
export type UiPanel = 'help' | 'memories' | 'history' | 'none';

/**
 * The browser's part of the model's app-state block: only enums and booleans, never free text. The worker keeps the
 * newest report and relays it with each turn; the API validates every field and drops anything it does not know.
 */
export interface UiState {
  theme: 'light' | 'dark';
  microphone_muted: boolean;
  panel: UiPanel;
}

export type UiStateMessage = UiState & { type: 'ui.state' };

/** Changes inside this window are sent as one message. */
export const UI_STATE_DEBOUNCE_MS = 150;

export function uiPanel(open: { help: boolean; memories: boolean; history: boolean }): UiPanel {
  if (open.help) return 'help';
  if (open.memories) return 'memories';
  if (open.history) return 'history';
  return 'none';
}

/**
 * Sends `ui.state` on `sarjy.control` when the reported state changes (debounced), and re-sends it whenever the
 * transport or the agent reports a status, because a message published before the room connected is dropped.
 */
export function createUiStateSync(
  send: (event: Record<string, unknown>) => Promise<void>,
  delayMs: number = UI_STATE_DEBOUNCE_MS,
) {
  let latest: UiStateMessage | null = null;
  let sent: string | null = null;
  let timer: ReturnType<typeof setTimeout> | undefined;

  function flush(): void {
    timer = undefined;
    if (latest === null) return;
    const body = JSON.stringify(latest);
    if (body === sent) return;
    sent = body;
    try {
      void send({ ...latest }).catch(() => {
        sent = null;
      });
    } catch {
      // A runtime without control support (or a torn-down one) must never break the page.
      sent = null;
    }
  }

  return {
    update(state: UiState): void {
      latest = { type: 'ui.state', theme: state.theme, microphone_muted: state.microphone_muted, panel: state.panel };
      if (timer !== undefined) clearTimeout(timer);
      timer = setTimeout(flush, delayMs);
    },
    handleEvent(event: VoiceEvent): void {
      if (event.type !== 'status' || event.text === 'disconnected' || event.text === 'reconnecting') return;
      sent = null;
      flush();
    },
    dispose(): void {
      if (timer !== undefined) clearTimeout(timer);
      timer = undefined;
    },
  };
}
