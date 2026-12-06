<script lang="ts">
  import { onMount, setContext, tick } from 'svelte';
  import { page } from '$app/state';
  import type { ShellProps } from './shellTypes';
  import ThemeSwitch from './ThemeSwitch.svelte';
  import { Menu, Sliders } from './icons';
  import HeaderMenu from './HeaderMenu.svelte';
  import SignOut from '../auth/SignOut.svelte';
  import { wordleDialogOpen } from '../wordle/wordleOpen.svelte';
  import { createDrawerSession } from './drawerSession.svelte';
  import { createThemeSession } from './themeSession.svelte';
  import { wrapTab } from './drawerFocus';
  import { observeDockGeometry } from './dockGeometry';
  import { DRAWER_CLOSE_CONTEXT, DRAWER_DISMISS_CONTEXT } from './drawerCloseContext';
  import type { ClosePanel, DismissOverlay } from './drawerCloseContext';
  import MemoryDialog from '../memory/MemoryDialog.svelte';
  import MemoryLauncher from '../memory/MemoryLauncher.svelte';
  import { HelpButton, helpOpen } from '../help';
  import './shell.css';

  let {
    leftLabel = 'Conversations',
    rightLabel = 'Settings and transcript',
    title = 'New chat',
    left,
    stage,
    controls,
    right,
    memory,
    stageDialogOpen = false,
    leftOpen = $bindable(false),
    rightOpen = $bindable(false),
    memoryOpen = $bindable(false),
    rightOpener = $bindable(null),
    onthemechange,
    onthemeready,
    onopensettings,
  }: ShellProps = $props();

  // SSR renders both panels closed. The saved theme was already stamped on
  // <html> by the inline boot script, so hydration never reads storage.
  // ≥1200px docks the panels side by side; below that they share the overlay
  // layer, so only one can be open at a time.
  let docked = $state(false);
  // Desktop renders the left dock open before hydration so the first paint
  // matches the post-mount state (no layout shift); narrow viewports keep the
  // SSR-closed drawer off-canvas.
  let hydrated = $state(false);
  let leftButton = $state<HTMLButtonElement | null>(null);
  let rightButton = $state<HTMLButtonElement | null>(null);
  let memoryButton = $state<HTMLButtonElement | null>(null);
  let leftPanel = $state<HTMLElement | null>(null);
  let rightPanel = $state<HTMLElement | null>(null);
  let controlsRegion = $state<HTMLElement | null>(null);
  let dialogRegion = $state<HTMLElement | null>(null);
  let mainColumn = $state<HTMLElement | null>(null);
  let topbar = $state<HTMLElement | null>(null);

  // Floating overlays (the change toast) use the dock's measured top and the
  // main column's centre, so they clear the controls/composer and stay over the
  // stage when the rail is docked. The toast stays hidden until the first valid
  // measurement, so it never appears at the stale 96px fallback.
  $effect(() => {
    const dock = controlsRegion;
    const column = mainColumn;
    if (!dock || !column) return;
    return observeDockGeometry(document.documentElement, dock, column, topbar);
  });

  // The stage dialog (end-call confirmation) is rendered by VoiceStage but
  // belongs to the shell's modal layer: it is portalled into this sibling
  // region so it is never inside the inert stage. Modal focus belongs to it.
  setContext<() => HTMLElement | null>('shell-dialog-region', () => dialogRegion);
  // Both drawer close controls call this one implementation, so focus restore
  // and the pending-close token behave identically for Escape and the button.
  setContext<ClosePanel>(DRAWER_CLOSE_CONTEXT, closePanel);
  setContext<DismissOverlay>(DRAWER_DISMISS_CONTEXT, dismissOverlay);

  // A panel below the dock breakpoint is a modal drawer: the rest of the shell
  // leaves the accessibility tree and the tab order (see `inert` below), and
  // focus lives inside the drawer until it closes. Docked panels are ordinary
  // complementary regions and never trap focus.
  const overlayPanel = $derived(leftOpen && !docked ? 'left' : rightOpen && !docked ? 'right' : null);
  // A stage dialog (e.g. the end-call confirmation) owns the modal layer: the
  // header, the stage body and the control strip go inert, and only the dialog
  // region stays interactive. The drawer has already handed off (see below).
  // The Memory popup is a modal layer of the same kind: everything behind it
  // (header, stage, controls, both drawers) leaves the tab order and the
  // accessibility tree, so the live call keeps running but cannot be operated.
  const backgroundInert = $derived(overlayPanel !== null || stageDialogOpen || memoryOpen || helpOpen());

  // Theme is cosmetic and owned by the shell; the orb subscribes to `resolved`.
  const theme = createThemeSession((value) => onthemechange?.(value));
  // A voice theme command is presentation-only: it enters through this one
  // setter, which owns persistence and OS resolution. Never a server write.
  onthemeready?.({ set: theme.set });

  const session = createDrawerSession({
    overlay: () => overlayPanel,
    panel: (panel) => (panel === 'left' ? leftPanel : rightPanel),
    trigger: (panel) => (panel === 'left' ? leftButton : (rightOpener ?? rightButton)),
    toggle: (panel) => (panel === 'left' ? leftButton : rightButton),
    controls: () => controlsRegion,
    openState: (panel) => (panel === 'left' ? leftOpen : rightOpen),
    setOpen: (panel, open) => {
      if (panel === 'left') leftOpen = open;
      else rightOpen = open;
    },
    dialogOpen: () => stageDialogOpen,
    closeOverlays: () => ([leftOpen, rightOpen] = [false, false]),
  });

  // Invalidates a pending closePanel() focus restore when the panel is
  // reopened inside the same tick (open → close → open must not steal focus).
  let focusRestoreToken = 0;

  function opening(panel: 'left' | 'right', opener: HTMLElement | null = null) {
    focusRestoreToken += 1;
    if (panel === 'left') leftOpen = true;
    else [rightOpen, rightOpener] = [true, opener]; // the header toggle (no opener) or the More menu opens it now
    // Below the dock breakpoint only one overlay drawer can be open at a time.
    if (!docked) [leftOpen, rightOpen] = panel === 'left' ? [true, false] : [false, true];
  }

  // The phone header's More menu: Settings opens the right drawer on that tab; closing returns focus to More.
  const openSettings = (trigger: HTMLElement | null) => (onopensettings?.(), opening('right', trigger));

  function toggle(panel: 'left' | 'right') {
    if (panel === 'left' ? leftOpen : rightOpen) void closePanel(panel);
    else opening(panel);
  }

  /**
   * Closes one panel and returns focus to the control that opened it. The
   * drawer's background stops being `inert` in the same Svelte flush, so the
   * focus call waits for `tick()`; otherwise the trigger is still inert and
   * `.focus()` is a no-op, dropping focus to <body>.
   */
  async function closePanel(panel: 'left' | 'right') {
    const token = ++focusRestoreToken;
    const opener = panel === 'left' ? leftButton : rightOpener;
    const fallback = panel === 'left' ? leftButton : rightButton;
    if (panel === 'left') leftOpen = false;
    else rightOpen = false;
    await tick();
    if (token !== focusRestoreToken) return;
    // The opener can unmount while the panel is open (e.g. the caption bubble
    // after the call ends); focus must land on a live element, never <body>.
    const target = opener?.isConnected ? opener : fallback;
    target?.focus({ preventScroll: true });
  }

  /**
   * After a choice inside an overlay drawer (a chat picked on a phone), close it so the choice is visible. A docked
   * rail stays open, and a stage dialog that took over (the live-call switch confirmation) already closed it.
   */
  async function dismissOverlay(panel: 'left' | 'right') {
    await tick();
    if (overlayPanel === panel && !stageDialogOpen) await closePanel(panel);
  }

  const onViewportChange = (event: MediaQueryListEvent) => {
    docked = event.matches;
    session.onBreakpoint(event.matches);
  };

  // Opening the Memory popup is a modal-layer change: an overlay drawer
  // (<1200px) closes first and its pending focus restore is cancelled, because
  // the dialog owns focus from this flush on. Docked drawers stay where they
  // are and simply go inert behind the popup.
  $effect(() => {
    if (!memoryOpen) return;
    focusRestoreToken += 1;
    if (overlayPanel) [leftOpen, rightOpen] = [false, false];
  });
  const memoryReturn = $derived(memoryButton?.isConnected ? memoryButton : rightButton);

  onMount(() => {
    const wide = window.matchMedia('(min-width: 1200px)');
    const stopTheme = theme.start();
    docked = wide.matches;
    leftOpen = wide.matches;
    hydrated = true;

    const onKeydown = (event: KeyboardEvent) => {
      // The Memory dialog traps Tab and owns Escape from its own root, and the
      // portalled delete confirmation gets the key first. The shell ignores
      // keys entirely while that modal layer is up.
      if (memoryOpen || helpOpen()) return;
      if (event.key === 'Tab') {
        // One trap at a time: the stage dialog wins over the drawer.
        if (stageDialogOpen && dialogRegion) wrapTab(event, [dialogRegion]);
        else session.onTab(event);
        return;
      }
      // The dialog owns Escape while it is open, wherever focus currently is;
      // VoiceStage dismisses it on the same key event. The Wordle dialog does
      // the same, so the shell must leave the rail behind it untouched.
      if (event.key !== 'Escape' || stageDialogOpen || wordleDialogOpen()) return;
      const panel = session.escapeTarget();
      if (panel) void closePanel(panel);
    };

    wide.addEventListener('change', onViewportChange);
    window.addEventListener('keydown', onKeydown);
    return () => {
      wide.removeEventListener('change', onViewportChange);
      window.removeEventListener('keydown', onKeydown);
      stopTheme();
    };
  });
</script>

<div class="shell">
  <div class="body">
    {#if left}
      <aside
        bind:this={leftPanel}
        class="sidebar sidebar-left"
        id="shell-left"
        data-open={leftOpen}
        data-hydrated={hydrated}
        role={overlayPanel === 'left' ? 'dialog' : undefined}
        aria-modal={overlayPanel === 'left' ? 'true' : undefined}
        aria-label={leftLabel}
        inert={!leftOpen || memoryOpen || helpOpen() ? true : undefined}
      >
        <div class="sidebar-brand">
          <span class="brand-orb" aria-hidden="true"></span>
          <span class="brand">SARJY</span>
        </div>
        {@render left()}
      </aside>
    {/if}

    <div class="main-column" bind:this={mainColumn}>
      <!-- While a modal drawer is open the header and stage are inert: no
           pointer targets, no tab stops and nothing exposed to assistive
           technology. -->
      <header class="topbar" bind:this={topbar} inert={backgroundInert ? true : undefined}>
        <div class="header-left">
          {#if left}
            <button
              bind:this={leftButton}
              class="icon-button menu-button"
              aria-label="Show conversations"
              aria-expanded={leftOpen}
              aria-controls="shell-left"
              onclick={() => toggle('left')}
            >
              <Menu />
            </button>
          {/if}
          <span class="context-label" dir="auto" {title}>{title}</span>
          <span class="topbar-brand" aria-hidden="true">SARJY</span>
        </div>
        <div class="header-actions">
          <!-- The protected deployment's session control belongs to the header
               cluster, not to a floating overlay over these buttons. -->
          {#if page.data.protectedMode}
            <SignOut />
          {/if}
          <ThemeSwitch {theme} />
          {#if memory}
            <MemoryLauncher bind:open={memoryOpen} bind:element={memoryButton} />
          {/if}
          <HelpButton />
          {#if right}
            <button
              bind:this={rightButton}
              class="icon-button settings-button"
              aria-label="Show settings and transcript"
              aria-expanded={rightOpen}
              aria-controls="shell-right"
              onclick={() => toggle('right')}
            >
              <Sliders />
            </button>
            <HeaderMenu {theme} signOut={Boolean(page.data.protectedMode)} onsettings={openSettings} />
          {/if}
        </div>
      </header>

      <main class="stage" id="voice-stage" tabindex="-1">
        <div class="stage-content" inert={backgroundInert ? true : undefined}>
          {#if stage}{@render stage()}{/if}
        </div>
        {#if controls}
          <div
            class="stage-controls"
            bind:this={controlsRegion}
            inert={stageDialogOpen || memoryOpen || helpOpen() ? true : undefined}
          >
            {@render controls()}
          </div>
        {/if}
        <!-- Portal target for stage dialogs (VoiceStage moves the confirmation
             here). Never inert, so aria-modal="true" is true. -->
        <div class="stage-dialog" bind:this={dialogRegion}></div>
      </main>
    </div>

    {#if right}
      <aside
        bind:this={rightPanel}
        class="sidebar sidebar-right"
        id="shell-right"
        data-open={rightOpen}
        role={overlayPanel === 'right' ? 'dialog' : undefined}
        aria-modal={overlayPanel === 'right' ? 'true' : undefined}
        aria-label={rightLabel}
        inert={!rightOpen || memoryOpen || helpOpen() ? true : undefined}
      >
        {@render right()}
      </aside>
    {/if}
  </div>

  <MemoryDialog open={memoryOpen} returnFocus={memoryReturn} onclose={() => (memoryOpen = false)}>
    {@render memory?.()}
  </MemoryDialog>

  {#if overlayPanel}
    <button
      class="scrim"
      aria-label="Close panels"
      tabindex="-1"
      onclick={() => void closePanel(overlayPanel === 'left' ? 'left' : 'right')}
    ></button>
  {/if}
</div>
