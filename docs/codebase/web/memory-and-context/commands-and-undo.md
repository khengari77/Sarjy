# Commands and undo

The command store is one shared state object for GUI settings controls and
worker-authored command results. Both funnel through `apply`, which sets
absolute state, dedupes by request id and ignores a stale settings revision. The
command session adds server settings writes, the memory-mode control, and undo
for an auto-saved memory change. The browser never parses a transcript; it acts
only on a worker-published result or a GUI gesture.

## Where it sits

[`apps/web/src/lib/commands/commandStore.ts`](../../../../apps/web/src/lib/commands/commandStore.ts) owns the pure state transitions.
[`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts) wraps it in the reactive
session created by [`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte); the same session is read
by `CommandStatus.svelte` and `ChangeToast.svelte`. Settings writes and the
change undo go through helpers in [`apps/web/src/lib/chat/session.ts`](../../../../apps/web/src/lib/chat/session.ts), which call
`GET /api/v1/settings`, `POST /api/v1/settings/actions` and
`POST /api/v1/changes/{id}/undo`.

[`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts) holds the undo rule and per-change
in-flight scoping. The shell mounts `<CommandStatus session={commands} />` and
`<ChangeToast session={commands} arabic />` after `AppShell`.

The command path runs when a worker result arrives, but the worker has already
produced it; the browser does not sit between the user's speech and the first
audio of a turn. The settings writes are user gestures, not turn work.

## Walkthrough

### Validating a result

`normalizeCommandResult(value)` accepts only an object with a non-empty string
`request_id`, a known `kind` (`executed`, `unchanged`, `needs_confirmation`,
`unsupported`, `failed`, `unknown`), a non-empty string `spoken` and a boolean
`changed`. `action` must be a string or null; `detail` must be a string, null or
absent; `navigation` must be null, `history`, `memory_explorer` or absent; and
`theme` must be null, absent or one of `THEME_PREFERENCES`.

When `action === 'MemoryChange'`, the result must carry a valid `MemoryChange`;
the settings checks are skipped and `settings` is coerced to `null`, so the
result never keeps a settings snapshot. For every other action, a
settings-bearing action (`SelectApprovedVoice`, `AdjustSpeakingSpeed`,
`SetSpeakingSpeed`, `SetCaptionsVisible`, `SetMemoryMode`) needs a valid snapshot
only when the result is `executed` or `unchanged`; failed and unknown results
deliberately carry none. For those non-memory actions a present but malformed
snapshot is rejected. A `change` object on a non-memory action is rejected. The
returned object omits the `change` key when there is none, preserving payload
equality for existing results.

### Applying a result

`createCommandStore(state, options)` returns `apply`, `hydrate`, `fail`,
`openPanel` and `dismissChange`.

`apply(result)` returns `false` for a duplicate `request_id`. For a non-memory
result, a settings snapshot with a revision older than the current one is also
refused, so a replay cannot rewind authoritative state. Otherwise it records the
id in `applied`, replaces settings only for a non-memory result with a snapshot,
applies a theme only for `executed` or `unchanged`, sets the `history` or
`memory_explorer` panel flag, replaces `state.change` when the result carries
one, pushes `action ?? kind` to `trace`, sets `last`, and returns `true`.

`dismissChange(id?)` clears the change when no id is given or when the current
change still matches that id. `hydrate(settings)` merges a partial snapshot
unless its revision is older than the current one. `fail(action, requestId,
detail)` records a failed `last` result with the spoken line "I couldn't apply
that. Nothing was changed." and touches no settings, panels, change or trace.
`openPanel(panel)` sets a panel flag for GUI navigation.

### The session

`memoryRevisionKey(conversation, undoRevision)` returns
`${conversation.current ?? ''}:${conversation.turns.length}:${undoRevision}`. It
is pure so the popup and its tests agree on the invalidation key.

`createCommandSession(catalog?, panels?, options = {})` creates the reactive
state, optionally replaces the panel flags, builds the store with
`options.setTheme`, and keeps `memorySaving`, `memoryError`, an `undoing` array
of change ids, `changeError`, `changeStatus` and `memoryRevision`.

- `apply(result)` delegates to the store. A result carrying a change clears the
  inline change error and status. A settings snapshot syncs the catalog revision
  and saved voice id, and a `SelectApprovedVoice` result also sets the picked
  voice id.
- `setMemoryMode(mode)` ignores a second call while saving. It builds
  `memory:<revision>:<mode>`, calls `saveMemoryMode` and retries once after
  `SETTINGS_REVISION_CONFLICT` by adopting the newest snapshot through
  `fetchSettings` and `hydrate`. On success it applies a synthetic
  `CommandResult` with the authoritative snapshot, `executed` or `unchanged`,
  the spoken "Memory mode set to …" or "Memory mode is already …" and
  `detail: null`. On failure it sets `memoryError` through `memoryFailureText`
  ("Settings changed in another window. Try again." for the conflict, else
  "Couldn't change memory mode. Nothing was changed."), records the failure and
  returns `false`; the previous snapshot stays.
- `setCaptions(visible)` and `setSpeakingSpeed(speed)` call the module's
  writers. Each builds a deterministic request id
  (`captions:<revision>:on|off`, `speed:<revision>:<fixed1>`), sends the
  canonical settings action, and applies the authoritative snapshot with
  `executed` or `unchanged` and the matching spoken copy. A rejection goes
  through `fail` and returns `false`.
- `dismissChange()` clears the store change and both inline change fields;
  `clearChangeStatus()` clears only the "Undone." line.
- `undoChange(id)` calls `performUndo` with the shared state, store, `undoing`
  array and setters; on success it increments `memoryRevision` and calls
  `options.onMemoryChange`, which lets the route's revision key refresh the
  memory list.

The returned object exposes `state`, `change`, `changeError`, `changeStatus`,
`changeUndoing` (a change exists and its id is in `undoing`), `memoryRevision`,
`memory` (`{mode: state.settings.memory_mode ?? 'auto', saving: memorySaving,
error: memoryError}`), `memorySaving` and `memoryError`, plus `apply`, `hydrate`,
`setCaptions`, `setMemoryMode`, `setSpeakingSpeed`, `dismissChange`,
`clearChangeStatus`, `undoChange` and `openPanel`.

### Undo

`performUndo(id, context)` refuses a second undo for the same id. It pushes the
id into `undoing`, clears the inline error and status only when this id is the
current change, awaits the undo request, records whether the change was still
current, dismisses that change, calls `onUndone`, and sets "Undone." when the
undone change was current or when no change remains. A newer change therefore
never receives an older undo's confirmation.

On failure it sets an error only when the id is still current. The copy maps
`CHANGE_SUPERSEDED` and `HTTP_409` to "That memory changed since, so I left it
alone.", `CHANGE_NOT_FOUND` and `HTTP_404` to "That change is no longer
available.", and everything else to "Couldn't undo that change. Nothing was
changed." The `finally` block removes the id from the in-flight list whether the
request succeeded or failed.

`CommandStatus.svelte` renders one screen-reader-only paragraph carrying
`data-command-kind`, `data-command-trace`, `data-settings-revision`,
`data-captions-visible`, `data-approved-voice` and `data-speaking-speed` from the
session state, plus the last spoken line. Those data attributes are the parity
test surface.

## Symbols

### [`apps/web/src/lib/commands/commandStore.ts`](../../../../apps/web/src/lib/commands/commandStore.ts)

| Symbol | Behaviour |
| --- | --- |
| `CommandKind` | `executed`, `unchanged`, `needs_confirmation`, `unsupported`, `failed` or `unknown`. |
| `MemoryMode` | `off`, `ask` or `auto`; the store's own copy of the server contract. |
| `MemoryChangeKind` | `memory_saved` or `memory_updated`. |
| `MemoryChange` | `{id, kind, label, undoable, memory_id}` for a server-authored change. |
| `MemoryControl` | `{mode, saving, error}` for the account-level memory control. |
| `SettingsSnapshot` | Speaking speed, captions visibility, approved voice id, response preference, optional memory mode and revision. |
| `CommandResult` | A validated worker or GUI result: request id, kind, action, settings, navigation, theme, changed flag, spoken line, detail and optional change. |
| `PanelState` | Boolean `history` and `memory_explorer` flags. |
| `RightTab` | `controls` or `transcript`. |
| `CommandState` | Settings, panels, panel tab, last result, pending change, applied ids and trace. |
| `initialSettings()` | Defaults: speed 1, captions on, no approved voice, automatic response, memory mode `auto`, revision 0. |
| `initialCommandState()` | Both panels closed, `controls` tab, no last result or change, empty trace and applied lists. |
| `normalizeCommandResult` | Validates and normalises a worker-published result, returning `null` for any malformed shape. |
| `CommandStoreOptions` | An optional `applyTheme` callback. |
| `createCommandStore(state, options)` | Returns the store's `apply`, `hydrate`, `fail`, `openPanel` and `dismissChange`. |
| `CommandStore` | The return type of `createCommandStore`. |

### [`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts)

| Symbol | Behaviour |
| --- | --- |
| `CommandSessionOptions` | Optional `setTheme` and `onMemoryChange` callbacks. |
| `memoryRevisionKey(conversation, undoRevision)` | Pure `current:turns.length:undoRevision` key for the memory refresh signal. |
| `createCommandSession(catalog?, panels?, options)` | Builds the reactive session over the command store. |
| `CommandSession` | The return type of `createCommandSession`. |

### [`apps/web/src/lib/commands/tone.ts`](../../../../apps/web/src/lib/commands/tone.ts)

Wheel-of-emotions tones. `ToneGroup` and `ToneOffer` mirror `GET /v1/tones`
(`parseToneOffer` validates it, `loadToneOffer` returns `null` on any failure);
`ToneControl` is what the Settings control needs (`tone`, `saving`, `error`, `set`).
`saveTone` posts `SetTone` to `settings/actions` with `toneRequestId`
(`tone:<revision>:<tone or self>`); `toneSpoken` repeats the server's sentences;
`toneLabel` and `sectorLabel` name options ("Intimate (warm)", "Anger"). The store
accepts `SetTone` as a settings action and `tone` (string or null, optional) in a
settings snapshot.

### [`apps/web/src/lib/commands/toneControl.svelte.ts`](../../../../apps/web/src/lib/commands/toneControl.svelte.ts)

`createToneControl` (`state, apply, fail`) keeps the tone control's own `saving` and
`error` runes and applies the authoritative snapshot through the session's `apply`,
like captions. The session exposes it as `commands.tone`.

### [`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts)

| Symbol | Behaviour |
| --- | --- |
| `UndoContext` | Shared `state`, `store`, `undoing` list, error and status setters, and `onUndone`. |
| `performUndo(id, context)` | Undoes one change with per-id in-flight scoping and scoped error/status reporting. |

## Component

| Component | Props | What it renders |
| --- | --- | --- |
| `CommandStatus.svelte` | `session: CommandSession` | One visually hidden paragraph with the command kind, trace, settings revision, captions, approved voice, speaking speed and the last spoken line, used by the GUI/voice parity tests. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/commands/commandStore.ts`](../../../../apps/web/src/lib/commands/commandStore.ts) | Validated command results and shared state transitions. |
| [`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts) | Reactive session, settings writes, mode control and undo wiring. |
| [`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts) | Per-change undo rule and error scoping. |
| [`apps/web/src/lib/commands/CommandStatus.svelte`](../../../../apps/web/src/lib/commands/CommandStatus.svelte) | Hidden parity surface for the last command and settings. |

## Invariants and failure handling

- **Dedupe by request id.** A repeated worker delivery applies once; `applied`
  also feeds the parity trace.
- **Settings never rewind.** A non-memory snapshot older than the current
  revision is refused, and `hydrate` refuses an older bootstrap read.
- **A memory change is never a settings write.** It cannot replace the settings
  snapshot even if a payload carries one, and it is exempt from the settings
  revision check.
- **Theme is presentation-only.** Only an `executed` or `unchanged` hint reaches
  the shell's theme session; failed, unsupported and unknown results change
  nothing.
- **Failed results carry no snapshot.** The validator requires one only for an
  applied settings action; for any non-memory action a present but malformed
  snapshot is rejected, while `MemoryChange` skips the settings checks and
  stores `null`.
- **Undo is per id.** The in-flight guard and error/status checks compare the
  change id, so a newer change remains independently undoable and never inherits
  an older result.
- **One mode save at a time.** `setMemoryMode` ignores a call while saving and
  retries a revision conflict once with the newest server revision.

## Tests

- [`apps/web/src/lib/commands/commandStore.test.ts`](../../../../apps/web/src/lib/commands/commandStore.test.ts) pins GUI/voice convergence,
  duplicate request ids, stale settings replay, late bootstrap hydration, panel
  flags, unsupported results, GUI failure recording, theme application once per
  id and result validation.
- [`apps/web/src/lib/commands/commandStore.change.test.ts`](../../../../apps/web/src/lib/commands/commandStore.change.test.ts) pins the MemoryChange
  payload with null settings, failed settings results without a snapshot,
  rejection of a malformed snapshot or an out-of-place change, change
  replacement and dismissal.
- [`apps/web/src/lib/commands/commandSession.test.ts`](../../../../apps/web/src/lib/commands/commandSession.test.ts) pins mode write success,
  rejection, revision-conflict retry, the in-flight guard, final failure, undo
  success and the 409/404 copies, error reset, replacement by a newer change and
  the revision key.
- [`apps/web/src/lib/commands/commandSession.undo.test.ts`](../../../../apps/web/src/lib/commands/commandSession.undo.test.ts) pins the failure copy
  and per-change scoping of errors and "Undone." confirmations.
- [`apps/web/src/lib/commands/voiceCommandIngress.test.ts`](../../../../apps/web/src/lib/commands/voiceCommandIngress.test.ts) pins that a partial
  transcript dispatches nothing, a final transcript is not parsed in the
  browser, a resync fetches settings once and a duplicate worker result applies
  once.
- [`apps/web/test/voice-command-parity.spec.ts`](../../../../apps/web/test/voice-command-parity.spec.ts) covers GUI/voice convergence,
  partial and final transcripts, duplicate delivery and memory-popup
  navigation.
- [`apps/web/test/voice-call-commands.spec.ts`](../../../../apps/web/test/voice-call-commands.spec.ts) covers the adjacent call, mute and
  conversation command surface.
