<script lang="ts">
  import More from './icons/More.svelte';
  import { tick } from 'svelte';
  import { focusMenuItem, moveMenuFocus } from '../history/menuNav';
  import { setHelpOpen } from '../help/helpOpen.svelte';
  import type { ThemeSession } from './themeSession.svelte';

  /**
   * The phone top bar's "More" menu (≤559px, where the full header no longer fits): the theme, Settings, "What you
   * can say" and Sign out move here, so the bar keeps only the conversations button, the name, Memory and this
   * button. A WAI-ARIA menu button like the chat row menu: it opens on click or ArrowDown/ArrowUp, moves with the
   * arrow keys, and closes on a choice, Escape, Tab or a tap outside.
   */
  let {
    theme,
    signOut = false,
    onsettings,
    element = $bindable<HTMLButtonElement | null>(null),
  }: {
    theme: ThemeSession;
    /** The protected deployment's Sign out belongs here on phones. */
    signOut?: boolean;
    /** Open the settings drawer; the menu button gets focus back when it closes. */
    onsettings: (trigger: HTMLButtonElement | null) => void;
    element?: HTMLButtonElement | null;
  } = $props();

  let open = $state(false);
  let menu = $state<HTMLElement | null>(null);
  let root = $state<HTMLElement | null>(null);

  const nextTheme = $derived(theme.resolved === 'dark' ? 'light' : 'dark');

  function show(last = false) {
    open = true;
    void tick().then(() => focusMenuItem(menu, last));
  }

  function hide(restoreFocus = false) {
    open = false;
    if (restoreFocus) void tick().then(() => element?.focus());
  }

  /** Run a choice. The theme keeps focus on the menu button; Settings and help move it into what they open. */
  function choose(action: () => void, restoreFocus = false) {
    hide(restoreFocus);
    action();
  }

  function onTriggerKeydown(event: KeyboardEvent) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    if (!open) show(event.key === 'ArrowUp');
  }

  function onMenuKeydown(event: KeyboardEvent) {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      hide(true);
      return;
    }
    if (event.key === 'Tab') {
      // Close first and let Tab continue from the trigger, so focus never falls to <body>.
      element?.focus();
      hide();
      return;
    }
    if (moveMenuFocus(menu, event.key)) event.preventDefault();
  }

  $effect(() => {
    if (!open) return;
    const onPointer = (event: PointerEvent) => {
      if (root && !root.contains(event.target as Node)) hide();
    };
    window.addEventListener('pointerdown', onPointer, true);
    return () => window.removeEventListener('pointerdown', onPointer, true);
  });
</script>

<div class="header-menu" bind:this={root}>
  <button
    bind:this={element}
    type="button"
    class="icon-button header-menu-button"
    aria-label="More"
    aria-haspopup="menu"
    aria-expanded={open}
    aria-controls={open ? 'header-menu-list' : undefined}
    onclick={() => (open ? hide() : show())}
    onkeydown={onTriggerKeydown}
  >
    <More />
  </button>
  {#if open}
    <div
      bind:this={menu}
      id="header-menu-list"
      class="header-menu-list popover-menu"
      role="menu"
      aria-label="More"
      tabindex="-1"
      onkeydown={onMenuKeydown}
    >
      <button type="button" role="menuitem" onclick={() => choose(() => theme.set(nextTheme), true)}>
        {nextTheme === 'dark' ? 'Dark theme' : 'Light theme'}
      </button>
      <button type="button" role="menuitem" onclick={() => choose(() => onsettings(element))}>Settings</button>
      <!-- Help returns focus to whatever held it when it opened: the menu button, not an item about to unmount. -->
      <button
        type="button"
        role="menuitem"
        onclick={() =>
          choose(() => {
            element?.focus({ preventScroll: true });
            setHelpOpen(true);
          })}>What you can say</button
      >
      {#if signOut}
        <form method="POST" action="/logout" class="header-menu-form">
          <button type="submit" role="menuitem">Sign out</button>
        </form>
      {/if}
    </div>
  {/if}
</div>
