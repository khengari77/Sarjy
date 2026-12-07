# Chat and stage components

These Svelte components render the voice stage and the surrounding chat UI.
They hold no call logic: the page passes state and callbacks down, and
`VoiceStage` composes the orb, the caption and the notices. Each component is
documented per file with its props, the callbacks it invokes, what it renders
and the modules it reads. `chat.css` is the shared stylesheet for all of them.

Files covered in this doc:

- `../../../../apps/web/src/lib/chat/VoiceStage.svelte`
- `../../../../apps/web/src/lib/chat/CaptionBubble.svelte`
- `../../../../apps/web/src/lib/chat/CallControls.svelte`
- `../../../../apps/web/src/lib/chat/Composer.svelte`
- `../../../../apps/web/src/lib/chat/TranscriptPanel.svelte`
- `../../../../apps/web/src/lib/chat/StageMessages.svelte`
- `../../../../apps/web/src/lib/chat/ToolTraceChip.svelte`
- `../../../../apps/web/src/lib/chat/ConversationList.svelte`
- `../../../../apps/web/src/lib/chat/VoiceSettings.svelte`
- `../../../../apps/web/src/lib/chat/usage.ts`
- `../../../../apps/web/src/lib/chat/ChangeToast.svelte`
- `../../../../apps/web/src/lib/chat/learnedPulse.ts`
- `../../../../apps/web/src/lib/chat/ToneSetting.svelte`
- `../../../../apps/web/src/lib/chat/chat.css`

## chat/VoiceStage.svelte

### Purpose

The stage: decorative waves, the idle hero title, the orb, the status line,
notices, the caption slot and the "end the current voice session?" dialog.

### Props and callbacks

Props: `presentation: OrbPresentation`, `micLevel`, `outputLevel`,
`live`, `connecting`, `connectionLost`, `voiceErrorCode`, `voiceErrorText`,
`audioBlocked`, `pendingIntent = null`, `turns: Turn[]`,
`provisional = null`, `greeting = null`, `captionsVisible`, `busy`,
`words`, `returning = false`, `learnedKey = null`.

Callbacks: `onretrymic`, `onreconnect`, `onend`, `onenableaudio`, `onorb`,
`ontranscript(opener)`, `oncancelintent`, `onconfirmintent`.

### What it renders

- An `svg.stage-waves` with two decorative paths (`aria-hidden`).
- When `pendingIntent` is set, a confirmation dialog with
  `role="dialog" aria-modal="true"`: "End the current voice session?" plus
  Cancel and End & start (for a create intent) or End & switch (for a switch
  intent). The dialog is moved into the shell's `shell-dialog-region` context
  through a `use:portal` action, so it is not inside the inert stage. Focus
  moves to Cancel after a `tick`, and one `svelte:window` keydown handler on
  Escape calls `oncancelintent`.
- The idle hero title (`words.welcomeBack` when `returning`, else
  `words.title`) inside `.orb-block` when `idleHero`.
- `.orb-wrap` with `.orb-glow`, whose `--orb-glow-color` is
  `presentation.primaryColor`, and `VoiceOrb` with
  `label={presentation.ariaLabel.en}`,
  `disabled={busy}` and `onactivate={onorb}`.
- `.orb-learned` inside `.orb-wrap` while `learnedKey` is set: a filled halo in
  the accent colour that swells once and fades (`@keyframes orb-learned`,
  1.6 s). It sits under `{#key learnedKey}`, so each newly saved memory
  remounts it and the animation replays; `aria-hidden`, because the change
  toast carries the words. Hidden under `prefers-reduced-motion: reduce`.
- `p.status-line[data-phase={presentation.effectivePhase}]` with
  `stageStatusText`; `words.greeting` in an sr-only `role="status"` while a
  clip plays; the intro line when idle and no notice is shown.
- `.caption-slot`: the notices snippet when `hasNotice`, and `CaptionBubble`
  when `showBubble`.
- Notices: audio blocked plus Enable audio; `voiceErrorText` plus Retry
  microphone when the code starts with `MICROPHONE_`; a lost connection with
  Reconnect and End.

Derived: `idleHero` is no live call, not connecting, no turns, no provisional
and no greeting; `showBubble` is live, connecting, has turns, a provisional or a
greeting; `hasNotice` is an error text, a lost live connection or blocked audio;
`stageStatusText` is the offline word when lost, the reconnecting word when live
and the effective phase is connecting, else the presentation label.

### Modules used

`../orb/VoiceOrb.svelte`, `./CaptionBubble.svelte`, `../orb/orbState` for the
presentation type, `../voice/connection` for `ProvisionalTranscript`,
`../voice/greeting` for `VoiceGreeting`, `./words` for `Words` and `./intent`
for `PendingIntent`.

### Invariants and gotchas

- The caption and notices share one reserved slot "so growing text never moves
  the orb or the controls" (comment).
- The dialog is portalled because the shell makes the stage inert while a
  dialog owns the modal layer; the shell also yields Escape while
  `stageDialogOpen`, so this is the only Escape handler for it.
- The component receives the presentation already theme-derived; it never reads
  the theme itself.

### The phone chat screen (≤655 px)

`VoiceStage` also takes `conversationId`. Once the chat has messages
(`hasMessages`: a turn or a provisional line), it renders `StageMessages` above
the orb zone and marks the section `data-messages`. It also sets `data-call`
while live or connecting; `data-live` keeps its old meaning.

`chat.css` shows that list only at ≤655 px. The width was measured: the 328 px
drawer covers more than half the screen below 656 px, so hiding a chat's
messages in its Transcript tab stops making sense there. In that layout:
- the stage stops scrolling and only the list scrolls;
- the orb shrinks to `--orb-compact` (72 px), or `--orb-call` (140 px) during a
  call, or 80 % of that on screens shorter than 700 px;
- the status line sits 8 px under the orb;
- the caption bubble is hidden, because the list already shows the live line.

Above 655 px nothing changes. A new, empty chat keeps the hero, the big orb and
the intro at every width.

## chat/learnedPulse.ts

`learnedPulseKey` (`MemoryChange | null -> string | null`) returns the
change id when Sarjy has just saved a new memory (`kind === "memory_saved"`)
and `null` otherwise (an update, a dismissed toast, nothing). `+page.svelte`
passes `learnedPulseKey(commands.change)` to `VoiceStage` as `learnedKey`.
Tests: `learnedPulse.test.ts`, `apps/web/test/orb-learned.spec.ts`.

## chat/ToneSetting.svelte

The Settings tone control, rendered by `AppRightDrawer` after `VoiceSettings`
(whose wrapper fills the drawer). Props: `tone: ToneControl`, `arabic`. On mount it
loads `GET /v1/tones`; it renders nothing until the server says tones are on. A
`select` ("How Sarjy talks") offers "Sarjy's own (playful)" (empty value, `null`)
and one `optgroup` per wheel sector; a change calls `tone.set`. Saving and error
states use the shared `.muted-text` and `.voice-error` styles. Tests:
`apps/web/test/tone-setting.spec.ts`.

## chat/CaptionBubble.svelte

### Purpose

One quoted line above the composer that opens the transcript drawer.

### Props and callbacks

Props: `turns`, `provisional = null`, `greeting = null`,
`captionsVisible`, `onopen(opener: HTMLElement)`.

### What it renders

A `<button class="caption-bubble" aria-haspopup="dialog">`. The quote priority
is the greeting text, then the live partial (either speaker), then the last
assistant turn with whitespace collapsed. `showQuote` is true for a greeting
even when captions are off, and otherwise requires `captionsVisible` and a
quote. A user quote is prefixed "You:"; an assistant quote is wrapped in curly
quotes; a provisional quote ends with an ellipsis. With no quote the button
shows the transcript label and gets the `quiet` class. The accessible name is
"Transcript" or `Transcript: <first 200 characters>` so it cannot grow without
bound. Clicking calls `onopen(button)`.

### Modules used

`../api` for `Turn`, `../voice/connection` for `ProvisionalTranscript`,
`../voice/greeting` for `VoiceGreeting`.

### Invariants and gotchas

- "Partial text is visible but never announced; the label is a bounded excerpt
  and the full text lives in the transcript." (template comment).
- "The greeting is what the caller is actually hearing, so it is shown even
  when ordinary captions are off; it leaves when the clip ends." (code
  comment).

## chat/CallControls.svelte

### Purpose

Mute, interrupt and end buttons for a live call; Cancel while connecting; the
retry-cleanup button when an admission is stuck.

### Props and callbacks

Props: `live`, `connecting`, `busy`, `muted`, `connectionLost`, `canInterrupt`,
`cleanupRequired`, `words`. Callbacks: `onend`, `onretrycleanup`, `oncancel`,
`ontoggle`, `oninterrupt`.

### What it renders

Connecting: one ghost "Cancel connecting" button. Live: a mic icon button whose
`aria-label` is Unmute when muted else Mute (disabled while busy or the
connection is lost), an interrupt button (disabled while busy or not
interruptible) and a danger end button (disabled while busy). Idle with
`cleanupRequired`: a "Retry ending previous call" button.

### Modules used

`../api` for `SessionConfig`, `../ui/icons/HangUp.svelte`, `Mic.svelte`,
`MicOff.svelte`, `Stop.svelte`, and `./words` for `Words`.

### Invariants and gotchas

- The mic button does not use `aria-pressed`; `calm-centre.spec.ts` pins the
  absence so the control is a plain action with a changing label.
- Mute is disabled while the connection is lost, because the transport cannot
  carry the change.
- The controls stay reachable while a drawer is modal; the page owns that
  layering.

## chat/Composer.svelte

### Purpose

The message composer pill with an optional microphone button that mirrors the
orb.

### Props and callbacks

Props: `draft = $bindable('')`, `placeholder`, `sendLabel`, `disabled`,
`onsend`, `micLabel = ''`, `micPressed = null` (`null` means no live call, so
the button starts one), `onmic?`. The mic button is omitted without `onmic`.

### What it renders

A `<footer class="composer">` with a `<textarea rows="1" aria-label={placeholder}
bind:value={draft}>`, an optional mic button (`aria-pressed` set only when
`micPressed` is not null) and a send button disabled while `disabled` or the
draft is blank.

### Behaviour

`fit()` resets the inline height to `auto` and sets it to
`min(scrollHeight, 96px)`, so the field grows to four 24 px lines and then
scrolls. An effect re-fits whenever the draft changes; another effect re-fits on
window resize because the height measured at the previous width is stale, and
removes the listener when the field is replaced or the component is destroyed.

### Modules used

Only Svelte and its own styles.

### Invariants and gotchas

- Enter is not special-cased here; the page's send handler trims and clears the
  draft after a successful send.
- The send button is disabled for a whitespace-only draft.

## chat/StageMessages.svelte

### Purpose

The phone chat screen's message list (≤655 px; see VoiceStage above). It renders
`TranscriptPanel` with `variant="stage"`, so the turns, status notes and "Why
this answer" receipts come from one component.

### Props

`conversationId: string | null`, `turns: Turn[]`, `provisional = null`.

### Behaviour

- **Pinned to the newest message.** An `$effect` follows the number of turns,
  the last turn's text, the provisional text and the chat id. While the list is
  within `FOLLOW_SLACK_PX` (48 px) of the bottom, or the chat just changed, it
  scrolls to the bottom after `tick()`.
- **Reading history.** Scrolling up to read stops the following until the user
  scrolls back down.
- **Appearing.** A `ResizeObserver` scrolls a following list to the bottom
  whenever its size changes. Above 655 px the list is hidden, with `scrollTop` 0.
  So when a phone turns from landscape to portrait, the list appears at the
  newest message instead of the oldest.
- **Edges.** There is no mask on the scroller. WebKit (every iPhone browser)
  mis-sizes masks on scrolling boxes, which left the newest message half hidden.
  A mask also traps fixed-position children such as the "Why this answer" sheet.
  24 px of bottom padding keeps the newest message clear of the orb's halo.
- **Growing content.** The `ResizeObserver` also watches the list's content, so a
  reply arriving or a late font or receipt button keeps a following list at the
  bottom.

## chat/TranscriptPanel.svelte

### Purpose

The full transcript with speaker labels, turn status, context receipts and tool
traces.

### Props

`conversationId: string | null`, `turns: Turn[]`, `tools: {id, name, result}[]`,
`provisional = null`, `variant: 'drawer' | 'stage' = 'drawer'`.

The `stage` variant (used by `StageMessages`) is labelled "Messages" and draws
chat bubbles:
- your turns sit on the inline end and Sarjy's on the start, at most 85 % wide;
- the speaker name is only visually hidden, so screen readers still hear who spoke;
- a status note ("Interrupted", "Failed") stays visible.

An assistant turn that failed with no text (`failedEmpty`) shows one muted line, "Sarjy couldn't answer this one.",
instead of an empty card marked "Failed", and no "Why this answer" button.

### What it renders

A `<section class="transcript">` with the empty state "No messages yet." when
there are no turns and no provisional. Each turn is an `<article dir="auto">`
with the speaker name (Sarjy/You), a status note only for `interrupted` or
`failed`, the turn text, and for an assistant turn with a conversation a
`TurnContextReceipt`. The provisional turn is dashed, faded and italic and ends
with an ellipsis. Tool chips render in a `.traces` row at the end.

### Modules used

`../api` for `Turn`, `../voice/connection` for `ProvisionalTranscript`,
`../context/receipt.svelte` (`createTurnContextReceipts`),
`../context/TurnContextReceipt.svelte`, `./ToolTraceChip.svelte`.

### Invariants and gotchas

- "Only a turn that did not complete normally earns a status." (comment on
  `status`).
- Tool results appear only in the transcript, never on the stage.

## chat/ToolTraceChip.svelte

### Purpose

A quiet, human-readable label for one tool call in the transcript.

### Props

`name: string`, `result?: unknown`.

### What it renders

An inline `<span class="chip">` with a friendly map: `get_weather` and `weather`
become "Checked weather", `search_memory` becomes "Searched memory",
`propose_context_exclusion` becomes "Prepared a context change"; any other name
becomes "Used <name>". When the result is an object, it
reads `record.city ?? record.location ?? record.name` and appends that value as
" · <value>" only if it is a non-blank string; the value is trimmed and capped
at 60 characters. The `??` chain takes the first non-nullish value, so a blank
`city` ends the chain and yields no suffix instead of falling through to
`location` or `name`.

### Modules used

Only Svelte and its own styles.

### Invariants and gotchas

- "Audit detail, not conversation: quiet italic text in the full transcript
  drawer only. Never a pill under the live answer." (style comment).

## chat/ConversationList.svelte

### Purpose

A thin adapter from the page's props to the history sidebar.

### Props and callbacks

Props: `conversations`, `current`, `busy`, `loading`, `error`,
`retrying`, `callConversation`, `onselect`, `oncreate`, `onretry`,
`ondelete(id): Promise<string>` (an error code or `''`).

### What it renders

`ChatHistorySidebar` with the same props. It has no logic of its own.

### Modules used

`../api` for `Conversation`, `../history/ChatHistorySidebar.svelte`.

## chat/VoiceSettings.svelte

### Purpose

The settings panel, in this order (U3): Voice (status and catalog picker; the empty choice reads "Default voice"),
Speech (speaking speed), Memory (the account default, "Saving new facts") and Display (captions). The helper lines
are short. `ToneSetting` follows, and `ResetAccountSection` ("Account": usage and Reset account) comes last.

The usage meter now lives in `ResetAccountSection` (see accounts-and-oauth.md). It loads `GET /v1/usage` through
`loadUsage()` each time the panel mounts (the drawer opening) and renders only when the per-user window is enabled.
It is a labelled `<meter>` with "62% used, resets at 6:40 PM" in the viewer's locale and time zone, and "You're close
to your limit." at 80% or more.

### `chat/usage.ts`

| Symbol | Behaviour |
|---|---|
| `Usage` | `{enabled, percent_used, resets_at}` as `GET /v1/usage` returns it. |
| `USAGE_WARN_PERCENT` | `80`: the near-limit notice threshold. |
| `parseUsage(value)` | Accepts only the documented shape; `percent_used` is clamped to 0-100; anything else is `null`. |
| `loadUsage()` | `request('usage')` through `parseUsage`; any failure is `null`, so the meter simply does not render. |
| `nearLimit(usage)` | `percent_used >= USAGE_WARN_PERCENT`. |
| `resetTime(resetsAt, locale?)` | Local `toLocaleTimeString` with hour and minute. |
| `usageText(usage, locale?)` | "N% used" or "N% used, resets at TIME". |

The worker's `USAGE_LIMIT_REACHED` code on `sarjy.error` is accepted by `audio/controlPayload.ts` with the budget
codes and shown as "You've reached your limit for now." (`FRIENDLY` in `audio/livekitAdapter.ts`); the call stays
up and the worker speaks the refusal with how long to wait.

### Props and callbacks

Props: `voices`, `voiceId = $bindable('')`,
`voiceSearch = $bindable('')`, `nextVoicePage`, `voiceLoading`, `voiceError`,
`voiceSaving`, `settingsError`, `live`, `selectedVoice`, `sessionVoice`,
`confirmedVoice = null`, `speakingSpeed`, `captionsVisible`, `memory:
MemoryControl`.

Callbacks: `onsearch`, `onloadmore`, `onremember`, `onspeed(speed):
Promise<boolean>`, `ontoggleCaptions`, `onmemorymode(mode)`.

### What it renders

A `.sidebar-inner` with four `.panel-block` sections:

- Voice: the `voiceStatusText` line (`data-voice-status`), a search form that
  calls `onsearch`, a `<select bind:value={voiceId} onchange={onremember}>`
  with a "Server default voice" empty option, an extra option when a saved voice
  is not in the loaded list and one option per voice with its languages, a Load
  more button when `nextVoicePage` is set, saving/error messages through
  `friendlyVoiceError`, and the note that a new voice takes over from Sarjy's next reply, during a call too.
- Speed: a select over `SPEEDS = [0.8, 0.9, 1, 1.1, 1.2]`; `changeSpeed` calls
  `onspeed` and shows a local error when it resolves false.
- Memory: a segmented control over off/ask/auto, disabled while
  `memory.saving`, with `memory.error` shown.
- Display: a captions checkbox and the note that captions do not change the
  voice or what the assistant hears.

### Modules used

`../api` for `VoiceOption`, `../audio/livekitAdapter` for
`friendlyVoiceError`, `../commands/commandStore` for `MemoryControl` and
`MemoryMode`, `./words` for `wordsFor`, `./voice-state` for `voiceStatus` and
`voiceStatusText`.

### Invariants and gotchas

- "Mirrors the server contract (SPEAKING_SPEED_MIN/MAX/STEP). The server still
  validates every write; this only decides which options the picker offers."
  (comment on `SPEEDS`).
- Speed applies to the next turn of a live call; the worker reads it from the
  frozen turn snapshot.
- The status text (`voiceStatusText()` in `voice-state.ts`) distinguishes the saved voice, the voice the call
  started with, a voice chosen mid-call ("Switching to X at Sarjy's next reply.") and the voice the worker
  confirmed ("Active voice: X"). "Active" is shown only after the worker's `active_voice_id` message (#112);
  `confirmedVoice` comes from `voice.activeVoiceId`, which every new call clears.

## chat/ChangeToast.svelte

### Purpose

Render the auto-saved-memory change toast, with an Undo action and a short
status line.

### Props

`session: CommandSession`.

### What it renders

When `session.change` or `session.changeStatus` exists, an sr-only
`role="status"` live region with the change label, then a fixed
`.change-toast-layer`. With a change it shows the label,
an Undo button when `undoable` (disabled while `changeUndoing`), a dismiss `×`,
and a `role="alert"` error line when present. With only a status it shows
`.change-status`.

### Modules used

`../commands/commandSession.svelte` for `CommandSession`,
`./changeToastTiming` for `createChangeToastTiming`, `./words` for `wordsFor`.

### Behaviour

The component creates the timing helper with `isUndoing`/`hasError` reading
the session and `dismiss`/`clearStatus` calling it. One effect re-syncs the
change timer on `change?.id`, `changeUndoing` and `changeError`; another syncs
the status timer; `onDestroy` destroys both.

### Invariants and gotchas

- The layer is mounted outside `AppShell`'s `.shell`, so it carries its own
  direction; it needs the shell's `--toast-*` variables and its controls snippet
  to measure the band.
- It is hidden until `html[data-toast-ready]` is set; once the visual toast is
  visible the fallback live region is `display: none` so nothing is announced
  twice.
- `z-index: 29` places it above the controls (26) and below the drawers (30),
  so an open modal drawer wins the hit test.

## chat/chat.css

### Purpose

All styling for the stage, orb wrapper, status line, notices, caption bubble,
controls, composer dock, side panels and settings widgets. It has no logic.

### What it groups

- Buttons: defined once in `lib/ui/controls.css` (`.ghost-button`, `.primary-button` and the rest); chat.css only keeps the compact `.stage-notice` variant.
- Stage: `.voice-stage`, `.stage-waves`, `.orb-wrap`, `.orb-glow` (one soft
  filled halo, "no outline rings"), `.status-line` (error/offline colours),
  `.icon-action` (44 px targets and a hover/focus label through `::after`),
  `.stage-notice`, `.orb-zone`, `.orb-block`, `.hero-title`, `.caption-slot`,
  `.stage-notices`, `.caption-bubble` (three-line cap, quiet and provisional
  styles, a user prefix), `.controls`, `.composer`, `.composer-dock`.
- Panels: `.sidebar-inner`, `.panel-block`, `.muted-text`, `.voice-search`,
  `.field-label`, `.voice-error`, `.toggle-row`, `.segmented-control`,
  `.segmented-button`.
- Media rules: up to 767 px, short viewports (`max-height: 480px`), a very
  small viewport at high zoom, coarse pointers (44 px targets) and reduced
  motion.

### Invariants and gotchas

- The layout comments encode the `calm-centre` requirements: the orb and
  controls stay inside a narrow viewport, and caption growth must not move the
  orb.
- The stylesheet is imported by the page's shell; component-scoped styles cover
  the orb, composer, transcript and toast internals.

## Tests

- `../../../../apps/web/test/calm-centre.spec.ts` — stage geometry, contrast,
  44 px targets, tab order and caption caps.
- `../../../../apps/web/test/call-state.spec.ts` — live, muted, lost and
  cleanup states.
- `../../../../apps/web/test/captions.spec.ts` — caption, transcript and tool
  results.
- `../../../../apps/web/test/transcript-tab.spec.ts` — transcript drawer.
- `../../../../apps/web/test/chat.spec.ts` — composer and picker.
- `../../../../apps/web/test/settings-tabs.spec.ts` — settings sections.
- `../../../../apps/web/test/memory-control.spec.ts` — memory mode and toast.
- `../../../../apps/web/test/voice-cleanup-retry.spec.ts` — retry-cleanup
  button.
- `../../../../apps/web/test/layout-overlap.spec.ts`,
  `../../../../apps/web/test/layout-short-viewports.spec.ts` — layout rules.
- `../../../../apps/web/test/history.spec.ts`,
  `../../../../apps/web/test/history-retry.spec.ts` — conversation sidebar.
- `../../../../apps/web/test/shell-storage.spec.ts` — display preferences.
- `../../../../apps/web/test/english-first.spec.ts` — English copy.
