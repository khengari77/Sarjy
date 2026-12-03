import { helpOpen } from '../help';
import { createUiStateSync, uiPanel, type UiState } from './uiStateSync';
import type { VoiceRuntime } from './voice-runtime';

/** The page's open panels, as the page keeps them. */
export interface OpenPanels {
  history: boolean;
  memory_explorer: boolean;
}

/**
 * Report what the model is told about the visible app (its app-state block) to the worker whenever it changes.
 * Call during component initialisation: the effects live and die with the component.
 */
export function bindUiStateSync(
  read: () => {
    runtime: VoiceRuntime | undefined;
    theme: UiState['theme'];
    microphone_muted: boolean;
    panels: OpenPanels;
  },
): void {
  // Only a new runtime re-subscribes: the derived notifies when the runtime itself changes, not the rest of read().
  const runtime = $derived(read().runtime);
  const sync = createUiStateSync((event) => runtime?.sendControl(event) ?? Promise.resolve());
  $effect(() => {
    const { theme, microphone_muted, panels } = read();
    sync.update({
      theme,
      microphone_muted,
      panel: uiPanel({ help: helpOpen(), memories: panels.memory_explorer, history: panels.history }),
    });
  });
  $effect(() => {
    const active = runtime;
    if (!active) return;
    return active.subscribe((event) => sync.handleEvent(event));
  });
  $effect(() => () => sync.dispose());
}
