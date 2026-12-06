/** One close implementation, owned by the shell and used by both drawer UIs. */
export const DRAWER_CLOSE_CONTEXT = 'shell-close-panel';

export type ClosePanel = (panel: 'left' | 'right') => Promise<void>;

/** Close a drawer only while it is an overlay (below the dock breakpoint), e.g. after choosing a chat in it. */
export const DRAWER_DISMISS_CONTEXT = 'shell-dismiss-overlay';

export type DismissOverlay = (panel: 'left' | 'right') => Promise<void>;
