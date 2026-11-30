# The application shell

`apps/web/src/lib/ui/` is the frame the studio page renders: a three-column
layout with a brand and history rail on the left, a main column with a 68 px
topbar, the voice stage, an always-reachable control strip and a portal region,
and a Settings/Transcript rail on the right. `AppShell.svelte` owns the
responsive dock/overlay decision, the `inert`/modal rules, focus restore, the
theme session and the measured geometry used by the floating change toast.
Smaller modules split out the drawer focus mechanics (`drawerSession.svelte.ts`,
`drawerFocus.ts`), the close context (`drawerCloseContext.ts`), the toast
geometry (`dockGeometry.ts`), the Transcript reveal (`revealTranscript.ts`) and
the prop contract (`shellTypes.ts`).

## Where it sits

The shell is rendered only by `routes/+page.svelte`, after the root layout has
decided the visitor may see the app. It is on the path to the first paint and
receives the voice, chat, history and memory surfaces as snippets; it is not on
the path to audio and does not import the voice connection. It owns no data: the
snippets are supplied by the page, the history list comes from
`lib/history/HistoryPanel.svelte`, the settings and transcript from
`lib/chat/`, and the memory popup from `lib/memory/MemoryDialog.svelte`. None of
these reads a database directly; they use the API through the proxy.

## AppShell.svelte

File: [`apps/web/src/lib/ui/AppShell.svelte`](../../../../apps/web/src/lib/ui/AppShell.svelte).
Props: [`ShellProps`](../../../../apps/web/src/lib/ui/shellTypes.ts). All are
optional except the snippets the page supplies.

State and effects:

- `document.documentElement.lang` follows `dir` (`rtl → ar`, else `en`).
- `docked` tracks `matchMedia('(min-width: 1200px)')`. At or above 1200 px the
  rails are docked complementary regions; below, they are overlay drawers and
  only one can be open.
- `hydrated` drives `data-hydrated`. SSR renders both rails closed; CSS shows
  the left dock before hydration so the first paint matches the post-mount
  desktop default. The comment: "Desktop renders the left dock open before
  hydration so the first paint matches the post-mount state (no layout shift)."
- `overlayPanel` is the open panel while `!docked`.
- `backgroundInert` is true for an overlay panel, a stage dialog or the Memory
  popup. It marks the topbar and `.stage-content` inert. A closed aside is
  inert too. The `.stage-controls` strip is inert only for a stage dialog or
  the Memory popup, so Mute/End and the composer stay usable while a drawer is
  modal.
- The page reports the resolved theme through `onthemechange`, and receives the
  shell's only setter through `onthemeready` (`{set: theme.set}`), so a voice
  theme command goes through the same persisted session.
- `opening(panel)` increments a focus-restore token, opens the panel, clears
  `rightOpener` when the header toggle opens the right rail, and below the
  breakpoint closes the other panel.
- `toggle(panel)` closes when open, otherwise calls `opening`.
- `closePanel(panel)` captures the opener and fallback, closes, `await tick()`,
  aborts if a newer open/close bumped the token, then focuses the opener if it
  is still connected, else the header toggle. The `tick()` is required because
  the trigger is still inert in the same flush; without it `.focus()` is a
  no-op that drops focus to `<body>`.
- Opening the Memory popup bumps the token and closes an overlay drawer, so the
  dialog owns focus; docked rails stay and go inert.
- A global `keydown` is installed on mount and removed on destroy. While the
  Memory popup is open the shell ignores keys. Tab is routed to
  `wrapTab(event, [dialogRegion])` when a stage dialog owns the modal layer,
  otherwise `session.onTab(event)`. Escape is ignored while a stage dialog or
  the Wordle dialog is open; otherwise it closes the overlay drawer returned by
  `session.escapeTarget()`.
- A `$effect` calls `observeDockGeometry(document.documentElement,
  controlsRegion, mainColumn, topbar)` after mount, so the change toast can
  position itself above the dock.

Contexts and accessibility:

- `setContext('shell-dialog-region', () => dialogRegion)` is the portal target
  used by `VoiceStage` and `WordleLauncher`. The region itself is never inert,
  so a portalled `aria-modal="true"` dialog is truthful.
- `setContext(DRAWER_CLOSE_CONTEXT, closePanel)` gives both drawers one close
  implementation.
- Triggers set `aria-expanded` and `aria-controls` to `shell-left` or
  `shell-right`. An open overlay aside gets `role="dialog"`,
  `aria-modal="true"` and the label; a closed or docked aside keeps native
  `<aside>` semantics. `.scrim` is a `tabindex="-1"` pointer-only close button.
- The topbar shows `SignOut` when `page.data.protectedMode` is true, then
  `ThemeSwitch`, an optional language button, `MemoryLauncher` and the right
  toggle. The left menu button is hidden at ≥1200 px.

What it renders:

```text
.shell[dir]
  .body
    aside#shell-left.sidebar.sidebar-left        (when `left`)
      .sidebar-brand (orb mark + SARJY)
      {left()}
    .main-column
      header.topbar
        menu button + "Voice Context Studio"
        actions: SignOut? ThemeSwitch, language?, MemoryLauncher?, right toggle
      main#voice-stage.stage
        .stage-content  {stage()}
        .stage-controls {controls()}
        .stage-dialog   (portal target)
    aside#shell-right.sidebar.sidebar-right      (when `right`)
      {right()}
  MemoryDialog[open] {memory()}
  button.scrim                                    (when an overlay is open)
```

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `ShellProps` (interface) | The full prop contract. | — | `dir`, `languageLabel`, `onLanguage`, `leftLabel`, `rightLabel`, the `left`/`stage`/`controls`/`right`/`memory` snippets, `stageDialogOpen`, bindable `leftOpen`/`rightOpen`/`memoryOpen`/`rightOpener`, and the `onthemechange`/`onthemeready` callbacks. |
| `AppShell` (component) | Renders the shell and owns modal/focus/theme state. | `ShellProps` -> markup | Uses `page`, `ThemeSwitch`, `SignOut`, `wordleDialogOpen`, `createThemeSession`, `createDrawerSession`, `wrapTab`, `observeDockGeometry`, `MemoryDialog`, `MemoryLauncher`, `DRAWER_CLOSE_CONTEXT`. |

## shellTypes.ts

File: [`apps/web/src/lib/ui/shellTypes.ts`](../../../../apps/web/src/lib/ui/shellTypes.ts).
One export, `ShellProps`, with the fields the table above lists. The comments
define the binding contracts: panel state is shared with the command store so a
voice command can open panels; `rightOpener` names a control outside the shell
(for example the caption bubble) that closing should return focus to;
`onthemechange` reports the resolved theme, not the preference, so consumers
such as the orb never re-derive it; and `onthemeready` is the one surface a
voice theme command may use.

## Drawer UI

### RightDrawer.svelte

File: [`apps/web/src/lib/ui/RightDrawer.svelte`](../../../../apps/web/src/lib/ui/RightDrawer.svelte).

Exports the type `TabId = 'controls' | 'transcript'`. Props: `arabic?`,
`voicePanel?` snippet, `transcriptPanel?` snippet, bindable `activeTab?`
(default `'controls'`). No custom events; selecting a tab mutates `activeTab`.

It renders a sticky `.drawer-top` with `DrawerCloseButton` first in the DOM and
a `role="tablist"` labelled "Settings and transcript panels" (Arabic when
`arabic`). The two tabs have stable ids `drawer-tab-controls` and
`drawer-tab-transcript`; the visible labels are "Settings" and "Transcript".
Both `role="tabpanel"` sections exist in the DOM so every `aria-controls`
resolves; the unselected one is `hidden`. The settings panel renders
`voicePanel` or "Voice controls are unavailable."; the transcript panel renders
`transcriptPanel` or "No messages yet.". Roving `tabindex`; ArrowRight/Down,
ArrowLeft/Up, Home and End focus and click the next tab. The close button
becomes the first focusable element, and CSS hides it at ≥1200 px because the
header toggle closes a docked panel.

### AppRightDrawer.svelte

File: [`apps/web/src/lib/ui/AppRightDrawer.svelte`](../../../../apps/web/src/lib/ui/AppRightDrawer.svelte).
An adapter with no state of its own.

Props: `arabic`, `conversationId`, `catalog`, `selectedVoice`, `sessionVoice`,
`live`, `speakingSpeed`, `captionsVisible`, `memory`, `turns`, `provisional?`,
`tools`, bindable `activeTab`, and the callbacks `onsearch`, `onloadmore`,
`onremember`, `onspeed`, `ontoggleCaptions`, `onmemorymode`.

It renders `RightDrawer` with a `transcriptPanel` snippet built from
`lib/chat/TranscriptPanel.svelte` and a `voicePanel` snippet built from
`lib/chat/VoiceSettings.svelte`, forwarding the catalog, live session, speed,
captions and memory controls. Those child components belong to the
voice-and-chat area.

### DrawerCloseButton.svelte

File: [`apps/web/src/lib/ui/DrawerCloseButton.svelte`](../../../../apps/web/src/lib/ui/DrawerCloseButton.svelte).
Props: `arabic?` (default false) and `panel: 'left' | 'right'`. It reads
`DRAWER_CLOSE_CONTEXT` and renders nothing when the context is absent, so it
only works inside the shell. Otherwise it renders a 44×44 `✕` button whose
`aria-label` is "Close" or "إغلاق" and calls `closePanel(panel)`. CSS hides it
at ≥1200 px.

## Browser persistence

Two small modules serve the shell and the studio page. They are not part of the
theme session but the same rule applies: storage is presentation-only.

### storage.ts

File: [`apps/web/src/lib/storage.ts`](../../../../apps/web/src/lib/storage.ts).

Reading `window.localStorage` can throw on the property access itself (privacy
modes, blocked third-party storage, enterprise policy), before a caller's
`try`/`catch` around `getItem` can run, and the returned methods can throw too.
`browserStorage()` therefore captures the native object inside a `try` and
returns guarded methods; callers need no `try`/`catch`.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `BrowserStorage` (interface) | The guarded surface. | — | `getItem`, `setItem`, `removeItem`. |
| `browserStorage` | Builds the wrapper. | — -> `BrowserStorage` | `getItem` returns `null` on any failure; writes and removals are best effort. Used by the theme session and the voice modules. |

### preferences.ts

File: [`apps/web/src/lib/preferences.ts`](../../../../apps/web/src/lib/preferences.ts).

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `storeCaptions` | Stores caption visibility. | `boolean` -> `void` | Writes `sarjy-captions` as `on`/`off`. |
| `storeLanguage` | Stores the UI language. | `boolean` -> `void` | Writes `sarjy-language` as `ar`/`en`; called by the studio page's language toggle and read by the voice studio when restore is enabled. |

Unlike `browserStorage`, these two write `localStorage` directly and do not
guard a throwing or blocked storage; callers use them where storage is
available.

## Focus and drawer session

### drawerFocus.ts

File: [`apps/web/src/lib/ui/drawerFocus.ts`](../../../../apps/web/src/lib/ui/drawerFocus.ts).
Pure DOM helpers. The file comment: `inert` already removes the background from
the tab order and the accessibility tree; these helpers cover what inert alone
cannot — choosing the element focus lands on, and wrapping Tab inside the modal
scope.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `focusableWithin` | Collects tab-reachable elements in the roots. | `Array<HTMLElement \| null \| undefined>` -> `HTMLElement[]` | Uses a fixed selector set, drops negative `tabindex`, zero-rect elements and anything inside `[inert]`, de-duplicates, then sorts into document order. |
| `firstFocusable` | The first reachable element of one root. | `HTMLElement \| null` -> `HTMLElement \| null` | `focusableWithin([root])[0]`. |
| `wrapTab` | Wraps Tab/Shift+Tab at the scope boundary. | `(KeyboardEvent, roots)` -> `boolean` | Moves focus to the first when focus is outside the scope; Shift+Tab at the first goes to the last; Tab at the last goes to the first. Returns true when it consumed the event. |

### drawerSession.svelte.ts

File: [`apps/web/src/lib/ui/drawerSession.svelte.ts`](../../../../apps/web/src/lib/ui/drawerSession.svelte.ts).
`createDrawerSession(options)` is a runes helper that returns the parts of the
overlay-drawer behaviour that are easier to test as units. It keeps a
`focused` panel and a `handoff` panel.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `Panel` (type) | Panel id. | — | `'left' \| 'right'`. |
| `DrawerSessionOptions` (interface) | Probes and callbacks. | — | `overlay`, `panel`, `trigger`, `toggle`, `controls`, `openState`, `setOpen`, `dialogOpen`, `closeOverlays`. |
| `createDrawerSession` | Builds the focus/handoff/breakpoint behaviour. | `DrawerSessionOptions` -> `{onTab, escapeTarget, onBreakpoint}` | An effect focuses the first control when an overlay opens; another closes overlays and remembers the panel when a stage dialog opens, then restores focus to its trigger only if nothing else claimed it. `onTab` traps within the panel plus the control strip. `onBreakpoint(docked)` opens the left rail when docking and repairs focus if a hidden close button lost it, and collapses both rails when undocking and restores focus to the trigger. `escapeTarget` returns only an overlay panel, so a docked rail ignores Escape. |

## The toast geometry

### dockGeometry.ts

File: [`apps/web/src/lib/ui/dockGeometry.ts`](../../../../apps/web/src/lib/ui/dockGeometry.ts).
The change toast (`lib/chat/ChangeToast.svelte`) is positioned from CSS
variables published on `<html>`, so it never overlaps the dock or the composer.

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `observeDockGeometry` | Measures now and on every relevant resize/scroll. | `(root, dock, column, topbar)` -> cleanup | Observes the dock and column with `ResizeObserver`, listens to the column's scroll and the window's resize. The cleanup disconnects and removes `--main-column-center`, `--toast-top`, `--toast-bottom` and `data-toast-ready`. |
| `publishDockGeometry` | Publishes the band above the dock. | `(root, dockRect, columnRect, topbar, viewportHeight)` -> `boolean` | Returns false and removes `data-toast-ready` when the dock has no height or the column no width. The toast top is the visible topbar bottom + 8 px (68 px fallback when there is no box); the centre is the column centre. If the dock is entirely below the viewport, the published bottom is 12 px above the viewport bottom. The gap above the dock is 12 px and the toast is hidden when the free band is under 40 px. |

## revealTranscript.ts

File: [`apps/web/src/lib/ui/revealTranscript.ts`](../../../../apps/web/src/lib/ui/revealTranscript.ts).

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `revealTranscript` | Opens the right drawer on its Transcript tab. | `(opener, panels, drawer, setOpener)` -> `Promise<void>` | Records the opener for focus restore, sets the drawer's `panelTab` to `'transcript'`, sets `rightOpen`, waits a tick and focuses `#drawer-tab-transcript`. Used by the caption bubble through `routes/+page.svelte`. |

## drawerCloseContext.ts

File: [`apps/web/src/lib/ui/drawerCloseContext.ts`](../../../../apps/web/src/lib/ui/drawerCloseContext.ts).

| symbol | what it does | inputs -> outputs | notes |
| --- | --- | --- | --- |
| `DRAWER_CLOSE_CONTEXT` | Context key. | — | `'shell-close-panel'`. |
| `ClosePanel` (type) | Close callback shape. | — | `(panel: 'left' \| 'right') => Promise<void>`. |

## Icons

All files under [`apps/web/src/lib/ui/icons/`](../../../../apps/web/src/lib/ui/icons/)
are inline SVGs with `aria-hidden="true"`, `focusable="false"`,
`stroke="currentColor"` (except `Stop.svelte`, which fills with
`currentColor`), and no props except `ProviderMark`.

| file | used by |
| --- | --- |
| [`Eye.svelte`](../../../../apps/web/src/lib/ui/icons/Eye.svelte) | `AccountForm` password-visible state. |
| [`EyeOff.svelte`](../../../../apps/web/src/lib/ui/icons/EyeOff.svelte) | `AccountForm` password-hidden state. |
| [`LogIn.svelte`](../../../../apps/web/src/lib/ui/icons/LogIn.svelte) | `AccountForm` submit button. |
| [`LogOut.svelte`](../../../../apps/web/src/lib/ui/icons/LogOut.svelte) | `SignOut`. |
| [`ProviderMark.svelte`](../../../../apps/web/src/lib/ui/icons/ProviderMark.svelte) | `AccountForm`; prop `provider: OAuthProvider`, brand glyph per provider. |
| [`Mic.svelte`](../../../../apps/web/src/lib/ui/icons/Mic.svelte) | `lib/chat/CallControls.svelte`. |
| [`MicOff.svelte`](../../../../apps/web/src/lib/ui/icons/MicOff.svelte) | `lib/chat/CallControls.svelte`. |
| [`HangUp.svelte`](../../../../apps/web/src/lib/ui/icons/HangUp.svelte) | `lib/chat/CallControls.svelte`. |
| [`Stop.svelte`](../../../../apps/web/src/lib/ui/icons/Stop.svelte) | `lib/chat/CallControls.svelte`. |

## How `routes/+page.svelte` wires the shell

File: [`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte).
The page keeps one reactive `panels` object (`history`,
`memory_explorer`), a `drawer` object (`rightOpen`), `drawerOpener`, and a
`theme` value initialised to `'dark'` so the server and the first client frame
agree with the CSS fallback.

Bindings and snippets:

- `bind:leftOpen={panels.history}`, `bind:rightOpen={drawer.rightOpen}`,
  `bind:memoryOpen={panels.memory_explorer}`,
  `bind:rightOpener={drawerOpener}`;
- `dir={arabic ? 'rtl' : 'ltr'}`, `stageDialogOpen={pendingIntent !== null}`,
  labels and `onLanguage` (the language switch is disabled by a page constant);
- `onthemechange={(value) => (theme = value)}` feeds the orb/stage, and
  `onthemeready={(control) => (shellTheme = control)}` lets a voice command call
  `set`;
- `left` = `HistoryPanel`; `stage` = `WordleLauncher` and `VoiceStage`;
  `controls` = a `.composer-dock` with `Composer` and `CallControls`;
  `memory` = `MemoryPanel`; `right` = `AppRightDrawer`;
- `openTranscript(opener)` calls
  `revealTranscript(opener, drawer, commands.state, setOpener)`.

Below the shell, the page renders a polite live region (`announcement`),
`CommandStatus` and `ChangeToast`, which belong to the command and chat areas.

## Invariants and gotchas

- Docked rails never trap focus and never respond to Escape; only an overlay
  panel is modal.
- One modal layer at a time: an overlay drawer closes before the Memory popup
  or a stage dialog takes over, and the drawer does not pull focus back while
  the dialog is open.
- The stage dialog region is never inert, so a portalled `aria-modal="true"`
  dialog is truthful; the topbar and stage body are inert instead.
- The control strip stays outside the inert set while a drawer is modal by
  design (Mute/End must remain usable), so the drawer's Tab trap includes it.
- Focus restore waits for `tick()` and abandons if a newer open/close happened;
  if the opener unmounted (for example a caption bubble after a call), focus
  falls back to the header toggle, never `<body>`.
- The left dock is pre-rendered open at desktop widths through
  `data-hydrated`; `leftOpen` is still false in the SSR state. This is the
  first-paint contract, not an inconsistency.
- `RightDrawer` has no third "system" pill; `ThemeSwitch` returns to `system`
  when the active explicit mode is selected again.
- The `controls` tab id is a stable ARIA id even though its visible label is
  "Settings", and the panel has only the Settings and Transcript tabs.
- Docking with only the right drawer open still opens the left rail, because
  the left toggle is hidden at that width.

## The help pop-up (`apps/web/src/lib/help/`)

A header "?" button opens a modal list of things to say. Files:

- [`helpSections.ts`](../../../../apps/web/src/lib/help/helpSections.ts) — `HelpSection` (`id`, `label`, `phrases`) and `helpSections(arabic)`, which reads `packages/contracts/command-phrases.json` and returns the sections in contract order, with the English or Arabic label and only the spoken `text` of each phrase.
- [`helpOpen.svelte.ts`](../../../../apps/web/src/lib/help/helpOpen.svelte.ts) — shared open state: `helpOpen()` reads it and `setHelpOpen(open)` writes it, so the shell can make the page inert.
- [`HelpButton.svelte`](../../../../apps/web/src/lib/help/HelpButton.svelte) — the "?" button (`aria-haspopup="dialog"`, `aria-expanded` follows `helpOpen()`). It portals `HelpDialog` to `document.body`, because the header is inert while help is open.
- [`HelpDialog.svelte`](../../../../apps/web/src/lib/help/HelpDialog.svelte) — `role="dialog"` with `aria-modal="true"` and a labelled title. Focus moves to the close button on open, Tab is trapped with `wrapTab` from `drawerFocus.ts`, Escape and a click on the scrim close it, and focus returns to the element that held it when the dialog opened. It reuses the memory pop-up's scrim and body classes.
- [`help.css`](../../../../apps/web/src/lib/help/help.css) — the section and list styling; [`index.ts`](../../../../apps/web/src/lib/help/index.ts) exports `HelpButton` and `helpOpen`.

Wiring: `AppShell.svelte` renders `HelpButton` in the header and adds `helpOpen()` to the inert conditions (background, left rail, stage body, right rail) and to the guard that stops the shell's own Escape handling. `onboarding/GetStarted.svelte` has a "Show me what to say" button that calls `setHelpOpen(true)`.

The phrase list is a contract file. Each phrase has a `kind`: `exact`, `voice`, `remember`, `forget`, `undo` or `conversational`. `tests/test_command_phrases.py` runs every phrase through the real parsers and fails if one stops working. "What do you remember?" is deliberately not listed, because it currently matches `MEMORY_SEARCH_UNSUPPORTED`. Tests: `help/helpSections.test.ts` (contract order and phrase text; the language changes labels only) and the help-dialog test in `test/shell-a11y.spec.ts` (traps Tab, closes on Escape, returns focus to the "?" button).

## Tests

- `apps/web/src/lib/ui/dockGeometry.test.ts` — the toast band, topbar fallback,
  hidden cases and the viewport-bottom fallback.
- `apps/web/test/shell-a11y.spec.ts`, `shell-drawer.spec.ts`,
  `shell-drawer-live.spec.ts`, `shell-storage.spec.ts`, `theme.spec.ts`,
  `layout-overlap.spec.ts` and `layout-short-viewports.spec.ts` — the rendered
  behaviour, described in [`tests-playwright.md`](tests-playwright.md).
