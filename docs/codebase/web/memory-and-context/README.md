# Browser memory and context

This area explains how the Sarjy web client shows what the system remembers and
what it carried into a reply. It covers the memory explorer popup, the
read-only context lens and per-turn receipt, the per-chat memory mode and
Ask-mode proposal card, the voice-command store and memory-change undo, the
change toast, the conversation-history sidebar, and the reviewer invitation
page. The browser renders server-confirmed state; it never parses a voice
transcript and never writes a memory, exclusion or setting without an API
response.

## Where it sits

These modules are browser UI. They are not on the worker's path to the first
audio of a turn. The only per-turn input is a refresh signal: when a turn
finalises, the route recomputes `memoryRevisionKey` and passes it to the memory
panel, which refreshes an open explorer in place. Everything else is fetched
when a surface is opened: the memory list and compiled context when the Memory
popup opens, and the turn receipt when a reply's "Why this answer" control is
expanded. The conversation list is not fetched by the sidebar: `bootStudio`
fetches it once at boot through `conversations.reload()`, and the sidebar renders
that store state.

The command store is shared by GUI controls and worker-authored command
results. That path runs whenever a command result arrives, but it does not
block a turn; the worker has already produced the result before the browser
sees it.

## In plain English

### The lens, chips and receipt

The **context strip** ("In Sarjy's context") is a read-only lens on the
compiler's output for the selected conversation. It reads the compiled blocks
from `GET /api/v1/conversations/{id}/context/blocks?limit=100`, keeps only
memory and retraction blocks, and renders them as chips. A chip says whether a
block was included, hidden, forgotten, deleted, replaced, over budget, or not
included, and shows a plain-language reason. A budget meter reports
`used_chars / limit_chars` when the server returns a budget. Every block must
carry `text`; the retraction chip discards it, so the chip shows a fixed
forget-reminder label and never renders block text.

The **turn receipt** ("Why this answer") is lazy. Each assistant reply can open
a `TurnContextReceipt`; opening it fetches
`GET /api/v1/conversations/{id}/turns/{turnId}/context` once and caches the
result per conversation and turn. The panel shows the character budget, how many
earlier turns were included as history, the included items (skipping `history`
kind rows because the count covers them), excluded ids with human reasons, the
diff against the previous turn, and the first 12 characters of the prompt hash.
A withheld item shows "Hidden since this reply" instead of its text. Chips and
receipts never write context state.

### The memory dialog: list, hide, delete

The Memory button in the header (`MemoryLauncher`), or a voice
`OpenMemoryExplorer` navigation result, opens `panels.memory_explorer`. The shell
mounts `MemoryDialog`; while it is open the rest of the shell is inert, and
`MemoryPanel` is mounted only then.

`MemoryPanel` builds a `MemoryExplorer`, which lists saved facts with
`GET /api/v1/memories?limit=50&offset=0[&conversation_id=…]` (no status filter).
Hidden rows stay in the list in place; deleted rows do not come back. Each row
shows its content, scope badge, state summary and chips, timestamp, version,
status and provenance (source conversation, source turn, and the record it
corrects).

The state dimensions stay separate: `stored` is true for a listed row,
`retrieved` means it matched the search, `candidate` means it is active, not
excluded, and inside the compiler's candidate set, `eligible` means active and
not excluded but possibly outside that set, and `excluded` means it is omitted
from this conversation. "Candidate" is never presented as "included": the
compiler can still trim the candidate set to its character budget.

Search posts to `POST /api/v1/memories/search` with the conversation id. The
client keeps only `relevantHits`: a hit survives when its cosine distance is at
most `SEARCH_MAX_DISTANCE = 0.5`, or when the query and content share a word
prefix of length at least three. Search hits outside the loaded page are counted
so the panel can ask the person to load more.

**Hide** (`POST /api/v1/memories/{id}/hide`) and **restore**
(`POST /api/v1/memories/{id}/unhide`) are reversible and apply everywhere. There
is no optimistic update: the row changes only after the server confirms, then
the explorer mirrors the status locally and refreshes. A failed call leaves the
row untouched and stores a short inline message.

**Delete** (`DELETE /api/v1/memories/{id}`) is permanent. It opens
`DeleteMemoryDialog`, which names the fact, states that it cannot be undone, and
says deletion is possible only in the dialog, never by voice. While the request
is in flight the dialog keeps Escape and Tab away from the shell; on failure the
row stays.

A conversation switch resets search and transient state, and every fetch
captures the conversation it was issued for so a late result is dropped.
Opening the popup, or a finalised-turn revision, refreshes an active panel in
place.

### Changes and undo from voice commands

1. The worker publishes a `command` voice event. The voice connection calls
   `applyCommand`, wired in [`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte) to
   `createCommandSession(...).apply`. Partial and final transcripts never
   dispatch an action in the browser; only the worker-authored result does.
2. `normalizeCommandResult` validates the payload before it becomes a result
   (called from `controlEvent` in `controlPayload.ts`). `createCommandStore.apply`
   then applies the validated result: it dedupes by `request_id`, ignores a
   settings snapshot older than the current revision, never treats a
   `MemoryChange` as a settings write, applies a theme only for `executed` or
   `unchanged`, opens the `history` or `memory_explorer` panel flag, stores the
   pending change, pushes the action to `trace`, and records `last`.
3. A `MemoryChange` result carries `{id, kind, label, undoable, memory_id}` and
   no settings. `ChangeToast` renders the label, an Undo button when `undoable`,
   a dismiss button and any undo error. A newer change replaces the older one.
4. Undo calls `performUndo`, which posts `POST /api/v1/changes/{id}/undo`,
   dismisses the change on success, increments the session's `memoryRevision`
   and calls `onMemoryChange`. The memory panel's revision key
   (`conversation.current:turns.length:undoRevision`) then refreshes the list.
   A 409/`CHANGE_SUPERSEDED` or 404/`CHANGE_NOT_FOUND` produces calm copy; other
   failures say nothing changed.
5. The undo guard is per change id, so a newer change stays undoable while an
   older request is in flight, and a late result only reports on its own change.

### Conversation history: load, refresh, failure

`HistoryPanel` is a thin wrapper over `ConversationList` and
`ChatHistorySidebar`. It receives the `ConversationState` owned by
`createConversationStore` and a selection controller.

The list loads with `GET /api/v1/conversations`. On failure the store records
the error code in `listError`. An automatic retry is scheduled only when the
list is empty, the failure is transient (not an auth code), and fewer than two
retries have run (delays 1.5 s and 4 s); `listRetrying` switches the failure
line to "Having trouble loading conversations. Retrying...". A manual Retry
cancels the automatic schedule and does not start another one.

Selecting a chat sets `current` and refreshes turns and tool calls. A live call
requires an explicit end or switch through the selection controller. A failed
turn load surfaces through the route's `run` error path, which writes the error
code to the conversation state.

Deleting calls `DELETE /api/v1/conversations/{id}`. A 404 means already deleted
(success); a 409/`CONVERSATION_ACTIVE` is a distinct refusal; every other failure
is generic. On success the row is removed, the selection is cleared if it was
current, and the list reloads; a failed reload is swallowed because the delete
already succeeded.

Client-side search folds Arabic diacritics, hamza forms, alef maqsura and
ta-marbuta before matching titles.

## Module to API routes

All paths are relative to `/api/v1/`, which `request` in
[`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts) prepends. GET is used when no body is passed, POST
when a body is passed and no method is given, and `PUT`/`DELETE` are explicit.

| Module | Routes |
| --- | --- |
| [`apps/web/src/lib/memory/memory.ts`](../../../../apps/web/src/lib/memory/memory.ts) | `GET memories?limit&offset[&conversation_id]`; `POST memories/search`; `POST conversations/{id}/context/exclusions`; `POST conversations/{id}/context/confirm`; `POST conversations/{id}/context/undo`; `DELETE memories/{id}`; `POST memories/{id}/hide`; `POST memories/{id}/unhide` |
| [`apps/web/src/lib/memory/chatMemoryMode.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.ts) | `GET conversations`; `PUT conversations/{id}/memory-mode` |
| [`apps/web/src/lib/memory/proposal.ts`](../../../../apps/web/src/lib/memory/proposal.ts) | `GET conversations/{id}/memory/proposal`; `POST conversations/{id}/memory/proposal/decision` |
| [`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts) | `GET conversations/{id}/turns/{turnId}/context`; `GET conversations/{id}/context/blocks?limit=100` |
| [`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts) through [`apps/web/src/lib/chat/session.ts`](../../../../apps/web/src/lib/chat/session.ts) | `GET settings`; `POST settings/actions` |
| [`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts) through [`apps/web/src/lib/chat/session.ts`](../../../../apps/web/src/lib/chat/session.ts) | `POST changes/{id}/undo` |
| [`apps/web/src/lib/history/`](../../../../apps/web/src/lib/history/) through [`apps/web/src/lib/voice/conversations.ts`](../../../../apps/web/src/lib/voice/conversations.ts) | `GET conversations`; `POST conversations`; `DELETE conversations/{id}`; `GET conversations/{id}/turns`; `GET conversations/{id}/tool-calls` |
| [`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts) | `POST reviewer/session` |

`request` also maps a failed response: a `detail.code` string becomes the
thrown error message, otherwise `HTTP_<status>`; an `ACCOUNT_SESSION_REQUIRED`
code redirects the page to `/sign-in`.

## Data flow

Arrows point from the caller or producer to the callee or consumer.

```mermaid
flowchart LR
  subgraph Voice["Voice path"]
    EV[worker command result] -->|applyCommand| CS[CommandSession.apply]
  end
  CS --> ST[commandStore.apply]
  ST -->|panels.memory_explorer| SHELL[AppShell memoryOpen]
  SHELL --> DIALOG[MemoryDialog]
  DIALOG -->|open| MP[MemoryPanel]
  ST -->|state.change| TOAST[ChangeToast]
  TOAST -->|Undo| UNDO[performUndo]
  UNDO -->|POST changes/id/undo| API[(API /api/v1)]
  UNDO -->|onUndone| REV[memoryRevision]
  REV -->|memoryRevisionKey| MP
  MP --> EX[MemoryExplorer]
  EX -->|GET memories, POST search, hide/unhide/delete| API
  MP --> STRIP[ContextStrip]
  STRIP --> SSTATE[ContextStripState]
  SSTATE -->|GET context/blocks| API
  MP --> MODE[ChatMemoryMode]
  MODE -->|GET conversations, PUT memory-mode| API
  MP --> PROP[ProposalCard]
  PROP -->|GET proposal, POST decision| API
  TP[TranscriptPanel] --> REC[TurnContextReceipt]
  REC --> RECS[TurnContextReceipts]
  RECS -->|GET turns/id/context| API
  HP[HistoryPanel] --> CL[ConversationList]
  CL --> SIDEBAR[ChatHistorySidebar]
  SIDEBAR -->|select, create, delete| SEL[SelectionController]
  SEL --> CONV[ConversationStore]
  SIDEBAR -->|retry| CONV
  CONV -->|GET/POST/DELETE conversations, GET turns and tool-calls| API
  REVIEW[routes/review] --> INV[openInvitation]
  INV -->|POST reviewer/session| API
```

## Files in this area

| Document | Source covered | Role |
| --- | --- | --- |
| [`memory-explorer.md`](memory-explorer.md) | [`apps/web/src/lib/memory/memory.ts`](../../../../apps/web/src/lib/memory/memory.ts), [`apps/web/src/lib/memory/scope.ts`](../../../../apps/web/src/lib/memory/scope.ts), [`apps/web/src/lib/memory/explorer.svelte.ts`](../../../../apps/web/src/lib/memory/explorer.svelte.ts), the list/dialog/row components, [`apps/web/src/lib/memory/memory.css`](../../../../apps/web/src/lib/memory/memory.css) | Saved-fact list, search, hide/restore, permanent delete, exclusion helpers |
| [`memory-modes-and-proposals.md`](memory-modes-and-proposals.md) | [`apps/web/src/lib/memory/chatMemoryMode.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.ts), [`apps/web/src/lib/memory/proposal.ts`](../../../../apps/web/src/lib/memory/proposal.ts), [`apps/web/src/lib/memory/ChatMemoryMode.svelte`](../../../../apps/web/src/lib/memory/ChatMemoryMode.svelte), [`apps/web/src/lib/memory/ProposalCard.svelte`](../../../../apps/web/src/lib/memory/ProposalCard.svelte) | Per-chat mode and Ask-mode proposal card |
| [`context-strip-and-chips.md`](context-strip-and-chips.md) | [`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts), [`apps/web/src/lib/context/copy.ts`](../../../../apps/web/src/lib/context/copy.ts), [`apps/web/src/lib/context/mind.ts`](../../../../apps/web/src/lib/context/mind.ts), [`apps/web/src/lib/context/strip.svelte.ts`](../../../../apps/web/src/lib/context/strip.svelte.ts), [`apps/web/src/lib/context/ContextStrip.svelte`](../../../../apps/web/src/lib/context/ContextStrip.svelte), [`apps/web/src/lib/context/MindChips.svelte`](../../../../apps/web/src/lib/context/MindChips.svelte), [`apps/web/src/lib/context/BudgetMeter.svelte`](../../../../apps/web/src/lib/context/BudgetMeter.svelte) | Compiled-context lens, chip states and budget meter |
| [`turn-context-receipt.md`](turn-context-receipt.md) | [`apps/web/src/lib/context/receipt.svelte.ts`](../../../../apps/web/src/lib/context/receipt.svelte.ts), [`apps/web/src/lib/context/TurnContextReceipt.svelte`](../../../../apps/web/src/lib/context/TurnContextReceipt.svelte), [`apps/web/src/lib/context/ContextReceiptPanel.svelte`](../../../../apps/web/src/lib/context/ContextReceiptPanel.svelte), [`apps/web/src/lib/context/inspector.ts`](../../../../apps/web/src/lib/context/inspector.ts), [`apps/web/src/lib/context/InspectorDialog.svelte`](../../../../apps/web/src/lib/context/InspectorDialog.svelte), [`apps/web/src/lib/context/BlockCard.svelte`](../../../../apps/web/src/lib/context/BlockCard.svelte), [`apps/web/src/lib/context/BlockBar.svelte`](../../../../apps/web/src/lib/context/BlockBar.svelte) | Lazy "Why this answer" receipt |
| [`commands-and-undo.md`](commands-and-undo.md) | [`apps/web/src/lib/commands/commandStore.ts`](../../../../apps/web/src/lib/commands/commandStore.ts), [`apps/web/src/lib/commands/commandSession.svelte.ts`](../../../../apps/web/src/lib/commands/commandSession.svelte.ts), [`apps/web/src/lib/commands/changeUndo.ts`](../../../../apps/web/src/lib/commands/changeUndo.ts), [`apps/web/src/lib/commands/CommandStatus.svelte`](../../../../apps/web/src/lib/commands/CommandStatus.svelte) | Shared command state, settings writes, memory-change undo |
| [`change-toast.md`](change-toast.md) | [`apps/web/src/lib/chat/ChangeToast.svelte`](../../../../apps/web/src/lib/chat/ChangeToast.svelte), [`apps/web/src/lib/chat/changeToastTiming.ts`](../../../../apps/web/src/lib/chat/changeToastTiming.ts), [`apps/web/src/lib/ui/dockGeometry.ts`](../../../../apps/web/src/lib/ui/dockGeometry.ts) | Toaster timing, live region and dock geometry |
| [`history-sidebar.md`](history-sidebar.md) | all of [`apps/web/src/lib/history/`](../../../../apps/web/src/lib/history/), plus the conversation and selection stores it calls | Conversation list, search, menus, retry and delete |
| [`reviewer-invitations.md`](reviewer-invitations.md) | [`apps/web/src/lib/reviewer/invite.ts`](../../../../apps/web/src/lib/reviewer/invite.ts), [`apps/web/src/routes/review/+page.svelte`](../../../../apps/web/src/routes/review/+page.svelte) | Fragment-token exchange for reviewer access |

## Shared invariants

- **No optimistic writes.** Hide, restore, delete, chat-mode and proposal
  decisions change the UI only after the server confirms.
- **Read and mutation failures differ.** A read failure never borrows a
  mutation's "Nothing was changed" line, because a confirmed change still
  stands. A mutation whose response is lost is reported as an unknown outcome,
  not as "nothing changed".
- **Conversation scoping.** The explorer and context strip key their work by
  conversation and discard a late result after a switch; the explorer also uses
  a generation counter. The receipt cache behaves differently: a late receipt
  is stored under its original conversation/turn key, so it cannot appear in
  another conversation.
- **Request ordering.** The command store ignores duplicate request ids and
  stale settings revisions; `hydrate` ignores an older bootstrap snapshot; a
  chat-mode save bumps a generation so a stale read cannot overwrite the chosen
  mode.
- **Focus ownership.** `MemoryDialog` traps Tab; `DeleteMemoryDialog` captures
  Escape and Tab at the window while busy; the history menu consumes Escape so
  the shell does not close the dock; a failed delete returns focus to Cancel.
- **No voice delete.** Deletion is offered only by `DeleteMemoryDialog` and its
  copy says so. The voice path can hide, restore and undo an auto-save.

## Tests

The unit tests sit beside the modules; the browser specs are in
[`apps/web/test/`](../../../../apps/web/test/).

| Test | Pins |
| --- | --- |
| [`apps/web/src/lib/memory/memory.test.ts`](../../../../apps/web/src/lib/memory/memory.test.ts) | State labels, provenance, read vs mutation copy, idempotency keys, visibility routes, search relevance |
| [`apps/web/src/lib/memory/explorer.svelte.test.ts`](../../../../apps/web/src/lib/memory/explorer.svelte.test.ts) | Refresh after a voice hide/undo, one request for a double call, row kept on failure |
| [`apps/web/src/lib/memory/proposal.test.ts`](../../../../apps/web/src/lib/memory/proposal.test.ts) | Proposal normalisation, read and decision routes, empty body, expiry copy |
| [`apps/web/src/lib/memory/scope.test.ts`](../../../../apps/web/src/lib/memory/scope.test.ts) | Conversation/global labels, unknown-scope fallback |
| [`apps/web/src/lib/memory/chatMemoryMode.test.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.test.ts) | Default/override normalisation, copy, GET/PUT routes, failure copy |
| [`apps/web/src/lib/context/context.test.ts`](../../../../apps/web/src/lib/context/context.test.ts) | Receipt and block parsing, excluded text dropped, chip mapping, meter clamping, diff labels |
| [`apps/web/src/lib/context/inspector.test.ts`](../../../../apps/web/src/lib/context/inspector.test.ts) | Block order, bar shares, new-this-turn |
| [`apps/web/src/lib/context/mind.test.ts`](../../../../apps/web/src/lib/context/mind.test.ts) | Full chip-state table, unknown reason, retraction chip text suppression |
| [`apps/web/src/lib/context/receipt.svelte.test.ts`](../../../../apps/web/src/lib/context/receipt.svelte.test.ts) | Lazy fetch and cache, 404 missing, retryable error, switch safety |
| [`apps/web/src/lib/context/strip.svelte.test.ts`](../../../../apps/web/src/lib/context/strip.svelte.test.ts) | Switch clears chips, late response discarded |
| [`apps/web/src/lib/commands/commandStore.test.ts`](../../../../apps/web/src/lib/commands/commandStore.test.ts) | Dedupe, stale settings, panel flags, failure record, theme, validation |
| [`apps/web/src/lib/commands/commandStore.change.test.ts`](../../../../apps/web/src/lib/commands/commandStore.change.test.ts) | MemoryChange payload, null settings, change dismissal and replacement |
| [`apps/web/src/lib/commands/commandSession.test.ts`](../../../../apps/web/src/lib/commands/commandSession.test.ts) | Mode write/revision retry/in-flight guard, undo success and error copy, revision key |
| [`apps/web/src/lib/commands/commandSession.undo.test.ts`](../../../../apps/web/src/lib/commands/commandSession.undo.test.ts) | Undo error copy and per-change scoping |
| [`apps/web/src/lib/commands/voiceCommandIngress.test.ts`](../../../../apps/web/src/lib/commands/voiceCommandIngress.test.ts) | Partial transcripts dispatch nothing, final transcripts are not parsed, duplicate delivery |
| [`apps/web/src/lib/chat/changeToastTiming.test.ts`](../../../../apps/web/src/lib/chat/changeToastTiming.test.ts) | 8 s dismiss, undo/error hold, 3 s status, destroy |
| [`apps/web/src/lib/reviewer/invite.test.ts`](../../../../apps/web/src/lib/reviewer/invite.test.ts) | Token pattern, fragment clearing, generic invalid result, boot on success |
| [`apps/web/test/memory-harness.ts`](../../../../apps/web/test/memory-harness.ts) | Shared mocked memory and conversation routes |
| [`apps/web/test/memory-panel.spec.ts`](../../../../apps/web/test/memory-panel.spec.ts) | List, hide/restore, delete confirmation, in-flight lock, failure copy, voice refresh |
| [`apps/web/test/memory-panel-recovery.spec.ts`](../../../../apps/web/test/memory-panel-recovery.spec.ts) | A fact saved while the popup was closed appears on reopen |
| [`apps/web/test/memory-popup.spec.ts`](../../../../apps/web/test/memory-popup.spec.ts) | Launcher and dialog focus, Escape/scrim, voice open, inert background, responsive layout |
| [`apps/web/test/memory-control.spec.ts`](../../../../apps/web/test/memory-control.spec.ts) | Per-chat mode, scope badges, proposal Save and Not now |
| [`apps/web/test/memory-scroll.spec.ts`](../../../../apps/web/test/memory-scroll.spec.ts) | Memory list scrolling at set viewports |
| [`apps/web/test/history.spec.ts`](../../../../apps/web/test/history.spec.ts) | Search and Arabic folding, selection, menus, empty state, mid-call switch, delete and failure |
| [`apps/web/test/history-retry.spec.ts`](../../../../apps/web/test/history-retry.spec.ts) | Automatic and manual list retry |
| [`apps/web/test/voice-command-parity.spec.ts`](../../../../apps/web/test/voice-command-parity.spec.ts) | GUI/voice convergence, partial/final transcript, duplicate result, memory popup navigation |
| [`apps/web/test/layout-overlap.spec.ts`](../../../../apps/web/test/layout-overlap.spec.ts) | Toast clears the dock and keeps a 44 px Undo target |
| [`apps/web/test/layout-short-viewports.spec.ts`](../../../../apps/web/test/layout-short-viewports.spec.ts) | Toast direction, bounds, z-order and hidden-band live region |
