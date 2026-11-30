# Change toast

The change toast tells the person that a voice turn saved or updated a memory,
offers Undo when the server says the change is still undoable, and shows a short
"Undone." confirmation after a successful undo. Its timers live in a separate
module so the rules are testable without a component. The visual layer is hidden
when the dock geometry leaves no room, while a screen-reader live region keeps
the message available.

## Where it sits

[`apps/web/src/lib/chat/ChangeToast.svelte`](../../../../apps/web/src/lib/chat/ChangeToast.svelte) is mounted by
[`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte) next to `CommandStatus.svelte`. It receives
the `CommandSession` from [`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts),
so `session.change`, `session.changeError` and `session.changeStatus` are the
source of the message. Undo goes back through `session.undoChange`, which uses
[`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts) and posts to the change route.

The toast's position is published by
[`apps/web/src/lib/ui/dockGeometry.ts`](../../../../apps/web/src/lib/ui/dockGeometry.ts): `observeDockGeometry` and
`publishDockGeometry` write `--toast-top`, `--toast-bottom`,
`--main-column-center` and `html[data-toast-ready]`. The toast module does not
measure the dock itself.

Nothing here runs on the path to a turn's first audio. A toast appears only
after a worker command result that carries a memory change.

## Walkthrough

### Timing rules

`createChangeToastTiming(handlers)` closes over one dismiss timer, one status
timer and the current change id. It returns `syncChange`, `syncStatus` and
`destroy`.

`syncChange(id)` treats a different id as a new change and records it; it always
clears the dismiss timer. A `null` id stops there. For a new, non-null change it
also clears the status timer, so any "Undone." still showing is replaced. It then
starts one 8-second dismiss timer. When the timer fires it clears itself and
checks the handlers: if an undo is in flight or an error is showing it does
nothing, otherwise it dismisses the change.

`syncStatus(status)` clears the status timer and, for a non-empty status, starts
one 3-second timer that calls `clearStatus`. `destroy()` clears both timers.

### Component behaviour

The component creates the timing helper with session getters:
`isUndoing` is `session.changeUndoing`, `hasError` is a non-empty
`session.changeError`, `dismiss` calls `session.dismissChange`, and
`clearStatus` calls `session.clearChangeStatus`.

One effect reads `session.change?.id`, `session.changeUndoing` and
`session.changeError` and calls `timing.syncChange` with the current id. Because
the effect depends on the undo flag and the error, an undo settling or a failure
appearing restarts the quiet window, so a just-displayed error stays visible for
a full interval. A second effect calls `timing.syncStatus(session.changeStatus)`.
`onDestroy` calls `timing.destroy`.

When a change or a status exists, the component renders:

- a screen-reader live region with `role="status"` and `aria-live="polite"`
  carrying the change label or the status text. It is the fallback when the
  visual band is hidden;
- a fixed `change-toast-layer` carrying the UI direction (`rtl` for Arabic,
  otherwise `ltr`). If a change exists it holds the label, an Undo button when
  `undoable` (disabled while the change is undoing), a dismiss button and, when
  present, the undo error as an alert. Otherwise, when only a status exists, it
  holds the status line.

The layer is a fixed band between the measured topbar edge and 12 px above the
dock. It is hidden until `html[data-toast-ready]` is set; the live fallback is
hidden while the visual layer is visible so the message is not announced twice.
The layer sits at `z-index: 29`, above the controls strip and the scrim and below
the drawers, so an open modal drawer wins the hit test. It is centered with
`left: var(--main-column-center, 50%)` and
`transform: translateX(-50%)`, capped at 520 px and `calc(100vw - 32px)`. The
layer itself ignores pointer events; the toast and its buttons accept them. The
status line does not accept pointer events. The entry animation is disabled under
`prefers-reduced-motion`.

## Symbols

### [`apps/web/src/lib/chat/changeToastTiming.ts`](../../../../apps/web/src/lib/chat/changeToastTiming.ts)

| Symbol | Behaviour |
| --- | --- |
| `CHANGE_TOAST_MS` | 8-second window before a change is dismissed when nothing holds it (`8000`). |
| `CHANGE_STATUS_MS` | 3-second window for the "Undone." status (`3000`). |
| `ChangeToastTimingHandlers` | `isUndoing()`, `hasError()`, `dismiss()` and `clearStatus()` callbacks. |
| `createChangeToastTiming(handlers)` | Returns `syncChange`, `syncStatus` and `destroy` over the two timers. |

## Component

| Component | Props | What it renders and which module it uses |
| --- | --- | --- |
| `ChangeToast.svelte` | `session: CommandSession`, `arabic: boolean` | The live region and, when a change or status exists, the fixed toast layer. Uses `createChangeToastTiming`, the session's change/undo/error/status getters and `wordsFor` for the Undo and dismiss labels. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/chat/ChangeToast.svelte`](../../../../apps/web/src/lib/chat/ChangeToast.svelte) | Live region, toast view and fixed layer styling. |
| [`apps/web/src/lib/chat/changeToastTiming.ts`](../../../../apps/web/src/lib/chat/changeToastTiming.ts) | Dismiss and status timer rules. |
| [`apps/web/src/lib/ui/dockGeometry.ts`](../../../../apps/web/src/lib/ui/dockGeometry.ts) | Publishes the toast band, centre and ready flag. |

## Invariants and failure handling

- **Never erase an in-flight undo or a visible failure.** The 8-second timer
  checks both conditions and leaves the toast alone when either is true.
- **A failure restarts the window.** The component effect depends on the undo
  flag and the error, so the timer is replaced when they change.
- **A new change replaces the old toast and any status.** Only a different id
  clears the status timer.
- **Dismissing the change does not erase "Undone.".** `syncChange(null)` returns
  after clearing the dismiss timer, leaving the status timer to clear the
  confirmation on its own schedule.
- **The message survives a hidden band.** The screen-reader live region is
  rendered whenever there is a change or status, independent of
  `html[data-toast-ready]`.
- **Direction is explicit.** The layer carries `dir` because it sits outside the
  shell that otherwise supplies it.
- **No geometry measurement in the component.** A stale or missing band keeps
  the visual layer hidden rather than placing it off-screen.

## Tests

- [`apps/web/src/lib/chat/changeToastTiming.test.ts`](../../../../apps/web/src/lib/chat/changeToastTiming.test.ts) pins the 8-second dismiss,
  the hold while undoing, the hold and restart around a failure, the 3-second
  status, cancellation by a new change and cancellation by `destroy`.
- [`apps/web/test/layout-overlap.spec.ts`](../../../../apps/web/test/layout-overlap.spec.ts) pins that the toast clears the dock,
  works in the dark theme and keeps a 44 px Undo target.
- [`apps/web/test/layout-short-viewports.spec.ts`](../../../../apps/web/test/layout-short-viewports.spec.ts) pins the LTR/RTL bounds, the
  layer direction, the z-order below an open drawer, short-viewport clamping, a
  hidden-band live region and the 44 px dismiss target on touch pointers.
- [`apps/web/src/lib/ui/dockGeometry.test.ts`](../../../../apps/web/src/lib/ui/dockGeometry.test.ts) pins the published band and the
  conditions that hide it; that module belongs to the UI shell area.
