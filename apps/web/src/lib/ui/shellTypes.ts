import type { Snippet } from 'svelte';
import type { ResolvedTheme } from './theme';
import type { ThemeControl } from './themeSession.svelte';

export interface ShellProps {
  leftLabel?: string;
  rightLabel?: string;
  /** The open chat's title for the desktop header ("New chat" when none is open or it has no title yet). */
  title?: string;
  left?: Snippet;
  stage?: Snippet;
  /** Always-reachable control surface (call controls, composer). */
  controls?: Snippet;
  right?: Snippet;
  /** Memory manager content, mounted in the popup only while it is open. */
  memory?: Snippet;
  /** A dialog inside the stage has taken over modal ownership. */
  stageDialogOpen?: boolean;
  /** Panel state is shared with the command store so voice can open panels. */
  leftOpen?: boolean;
  rightOpen?: boolean;
  /**
   * The Memory manager popup. Independent of the call and of both drawers; the
   * shell owns focus restore and the modal-layer/inert rules.
   */
  memoryOpen?: boolean;
  /**
   * Control outside the shell that opened the right panel (for example the
   * caption bubble). Closing the panel returns focus there instead of to the
   * header toggle; opening through the header toggle clears it.
   */
  rightOpener?: HTMLElement | null;
  /**
   * Reports the resolved (not preferred) theme. The shell owns storage and
   * OS-preference resolution, so consumers such as the orb must not
   * re-derive it from `data-theme` or `prefers-color-scheme` themselves.
   */
  onthemechange?: (theme: ResolvedTheme) => void;
  /**
   * Hands the shell-owned theme setter to the parent once, so a voice theme
   * command applies through the same session that persists and resolves it.
   */
  onthemeready?: (control: ThemeControl) => void;
  /** The phone header's More menu opened the right drawer for Settings: show that tab. */
  onopensettings?: () => void;
}
