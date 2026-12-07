# History sidebar

The history sidebar lists the person's conversations, filters them by title,
opens one, starts a conversation, and deletes one through an inline
confirmation. It also owns the keyboard and focus behaviour of the row menu and
the recovery copy for a failed list load. The data and lifecycle live in the
conversation store; the sidebar is the view and the selection controller decides
what a click means while a call is live.

## Where it sits

`HistoryPanel.svelte` is mounted by the left-drawer snippet in
[`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte). It forwards to
[`apps/web/src/lib/chat/ConversationList.svelte`](../../../../apps/web/src/lib/chat/ConversationList.svelte), a thin wrapper that mounts
[`apps/web/src/lib/history/ChatHistorySidebar.svelte`](../../../../apps/web/src/lib/history/ChatHistorySidebar.svelte). The sidebar calls
callbacks supplied by `createSelectionController` in
[`apps/web/src/lib/voice/selection.ts`](../../../../apps/web/src/lib/voice/selection.ts), which in turn drives
`createConversationStore` in [`apps/web/src/lib/voice/conversations.ts`](../../../../apps/web/src/lib/voice/conversations.ts). Those
stores call `request` in [`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts) and helpers in
[`apps/web/src/lib/chat/session.ts`](../../../../apps/web/src/lib/chat/session.ts).

The routes are `GET /api/v1/conversations`, `POST /api/v1/conversations`,
`DELETE /api/v1/conversations/{id}`, `GET /api/v1/conversations/{id}/turns` and
`GET /api/v1/conversations/{id}/tool-calls`. The store reads and writes the
owner's conversation rows; the sidebar itself holds only view state.

The sidebar is not on the path to a turn's first audio. The conversation list is
fetched at boot by `bootStudio` through `conversations.reload()`; the sidebar
itself only renders store state. Selecting a chat fetches turns and tool calls.

## Walkthrough

### Loading and retrying

`createConversationStore` starts with `loading` true, no conversations, no
current chat, empty turns and tool calls, and an empty `listError`. `load`
increments a list epoch, clears the error, sets `loading`, requests the list,
and applies it only when the epoch still matches. On failure it stores the error
code. An automatic retry is scheduled only when the caller asked for one, the
list is still empty, the code is not one of the auth codes, and fewer than two
retries have run. The delays are 1.5 s and 4 s; `listRetrying` is true while a
retry is pending. `reload()` resets the retry index and loads with scheduling;
`retry()` (the manual Retry button) resets the index and loads without
scheduling, after cancelling any automatic timer. `dispose()` marks the store
disposed, bumps the epoch and cancels the timer.

The auth codes that do not retry are `ACCOUNT_SESSION_REQUIRED`,
`DEMO_SESSION_REQUIRED`, `HTTP_401` and `HTTP_403`.

`ChatHistorySidebar` shows the error block when `error` is non-empty; the
`retrying` flag replaces the normal failure line with "Having trouble loading
conversations. Retrying..." and the block offers a Retry button wired to
`onretry`. The loading state is a skeleton; an empty list and a no-match list
use different `HistoryEmpty` modes.

### Selecting, creating and switching during a call

`ChatHistorySidebar.select(id)` closes any open row menu and calls `onselect`.
`HistoryPanel` wires `onselect` to `selection.requestSelect`, `oncreate` to
`selection.create`, `ondelete` to `selection.remove` and `onretry` to
`onreload`.

`requestSelect` ignores the already-current chat. If a call is live it stores a
pending `switch` intent instead of switching; the shell requires an explicit
confirmation. If a call is connecting it cancels the connect and then selects.
Otherwise it selects immediately. `create` follows the same live/connecting
rules with a `create` intent. `confirmSwitch` ends the call, then creates or
selects the pending conversation. `remove` runs the delete inside the shared
`run` wrapper and returns a failure code (empty on success).

The conversation store's `select` ends a live call through its dependency,
sets `current` and refreshes. A failed refresh is reported by the route's `run`
error handler, which writes the error code to `listError` so the sidebar shows
it.

### Refreshing turns and titles

`refresh()` captures the current id and a selection epoch. It fetches turns and
tool calls in parallel. It also fetches the conversation list only while the
selected chat is missing from the list or still carries the title "New
conversation", because a title is generated after a turn is durable; that fetch
supersedes an earlier list request only when the epoch still matches. Results
apply only when the current chat and selection epoch are unchanged.

`ensureConversation` creates a chat, sets it current, and skips the follow-up
history and title reads because the create response is the whole state of a
fresh chat.

### Deleting

`ChatHistorySidebar.confirmDelete` computes the focus index from the filtered
ids, sets `deletingId`, clears the previous error and awaits `ondelete`. On a
failure it maps `CONVERSATION_ACTIVE` to the "call is live" copy and every other
code to the generic delete-failure copy, then focuses Cancel. On success it
closes the menu and focuses the row now at the remembered index, else the
previous row, else the New conversation button.

The conversation store's `remove` bumps the list epoch to invalidate an earlier
list request, calls `deleteConversation`, removes the row, clears the current
chat and its turns if it was selected, and reloads. A failed reload is swallowed
because the delete already succeeded. `deleteConversation` treats
`HTTP_404`/`CONVERSATION_NOT_FOUND` as already deleted (success),
`HTTP_409`/`CONVERSATION_ACTIVE` as a distinct refusal, and everything else as
`CONVERSATION_DELETE_FAILED`.

`askDelete` refuses while the sidebar is busy, while another delete is in
flight, or when the row's conversation is the live call. The live-call menu item
carries `aria-describedby` pointing at the "end the call first" note.

### Renaming (#42)

The row menu lists Rename, then Delete. `ChatRowMenu.svelte` renders the menu's items and owns the rename flow; the
sidebar keeps the menu itself, the delete flow and focus. Rename opens `RenameForm.svelte` in place of the items: a
labelled text field ("Chat name", at most 120 characters) holding the current title, already selected, so typing
replaces it. Enter saves and Escape (the menu's own Escape handling) closes the menu without saving. Save is disabled
while the field is blank or a save is running.

`ChatRowMenu.save` closes the menu without a request when the trimmed title is unchanged. Otherwise it calls the
sidebar's `onrename(id, title)`, which goes through the selection controller's `rename` to the store's `rename`:
`renameConversation` sends `PUT /v1/conversations/{id}/title`, and the row shows the title the server stored (it may be
trimmed). A failure keeps the menu open with the "Could not rename this chat" alert and gives focus back to the field.
A live call's chat can be renamed; only Delete is blocked during a call. While the field is open, `onMenuKeydown`
leaves Tab and the arrow keys to the field and its buttons, and a pointerdown outside or Escape cannot close the menu
while a save is in flight.

A rename by voice or typed command ("rename this chat to Paris trip") is done by the API, which answers with a
`RenameConversation` command result; `+page.svelte`'s `applyCommand` then reloads the list so the new title shows.

### Menus, keyboard and focus

`toggleMenu` closes an open menu or opens the row's menu, stores the trigger,
clears confirmation and error, and moves focus to the first enabled menu item.
ArrowDown and ArrowUp on the trigger also open the menu, focusing the first or
last item. `onMenuKeydown` uses `moveMenuFocus` for ArrowDown, ArrowUp, Home and
End with wrapping. While a delete is in flight it swallows Tab; otherwise Tab
returns focus to the trigger before closing, so focus never falls to the body.

A document-level effect runs while a menu is open. A pointerdown outside the
menu and trigger closes it unless a delete is in flight. Escape is always
consumed so the shell does not close the whole dock; when no delete is in
flight it closes the menu and returns focus to the trigger.

`DeleteConfirm.svelte` keeps keyboard ownership inside the confirmation while
the request runs: Delete is disabled, Cancel is `aria-disabled` but still
focusable, and the effect focuses Cancel (or the group) so disabling Delete does
not drop focus to the body.

### Search

`HistorySearch.svelte` is a bindable search input with a clear button when the
query is non-empty. `ChatHistorySidebar` filters with
`filterConversations(conversations, query)`: the query is NFKD-normalised,
Arabic diacritics and Quranic marks are removed, `أإآٱ` fold to `ا`, `ى` to `ي`,
`ة` to `ه`, whitespace collapses, and the result is lowercased. An empty
normalised query returns the input list; otherwise a title matches by substring.
Arabic titles therefore match without diacritics or hamza variants.

## Symbols

### [`apps/web/src/lib/history/chatSearch.ts`](../../../../apps/web/src/lib/history/chatSearch.ts)

| Symbol | Behaviour |
| --- | --- |
| `normalizeChatQuery` | NFKD, removes Arabic diacritics and Quranic marks, folds common letter variants, collapses whitespace and lowercases. |
| `filterConversations(conversations, query)` | Returns the input for an empty normalised query, otherwise filters by normalised title substring. |
| `headerTitle(conversations, current)` | The open chat's trimmed title for the desktop header; "New chat" when there is none or it is the server's "New conversation" placeholder. |

### [`apps/web/src/lib/history/deleteFlow.ts`](../../../../apps/web/src/lib/history/deleteFlow.ts)

| Symbol | Behaviour |
| --- | --- |
| `deleteFocusIndex(ids, deletedId)` | The deleted row's index, never below zero. |
| `focusAfterDelete(root, index)` | Focuses the `.chat-item` at the index, else the previous one, else `.new-chat`. |
| `focusConfirmAction(menu)` | Focuses the first `.menu-actions button`, which is Cancel. |

### [`apps/web/src/lib/history/menuNav.ts`](../../../../apps/web/src/lib/history/menuNav.ts)

| Symbol | Behaviour |
| --- | --- |
| `focusMenuItem(menu, last = false)` | Focuses the first or last enabled `[role="menuitem"]`. |
| `moveMenuFocus(menu, key)` | Handles ArrowDown, ArrowUp, Home and End with wrapping; returns true when consumed. |

### Callers in [`apps/web/src/lib/voice/`](../../../../apps/web/src/lib/voice/)

| Symbol | Behaviour |
| --- | --- |
| `ConversationState` | The list, current chat, turns, tool calls, loading, list error and retrying flag. |
| `createConversationStore(state, deps)` | Returns `refresh`, `reload`, `retry`, `dispose`, `createChat`, `ensureConversation`, `select`, `remove` and `rename`. |
| `renameConversation(id, title)` | `PUT /v1/conversations/{id}/title` (in `chat/session.ts`); answers with the stored chat. |
| `createSelectionController(deps)` | Returns `requestSelect`, `confirmSwitch`, `create`, `remove` and `rename`, applying the live-call confirmation rules; `rename` returns `''` or the failure code. |

## Components

| Component | Props and callbacks | What it renders and which module it uses |
| --- | --- | --- |
| `HistoryPanel.svelte` | `conversation: ConversationState`, `voice: VoiceState`, `busy`, `selection`, `onreload` | Forwards the list, loading, error and retrying flags to `ConversationList`; passes `callConversation` only while the voice is live or connecting; wires select, create, delete and retry to the selection controller and `onreload`. |
| `ChatHistorySidebar.svelte` | `conversations`, `current`, `busy`, `loading`, `error`, `retrying`, `callConversation`; callbacks `onselect(id)`, `oncreate()`, `onretry()`, `ondelete(id) => Promise<string>`, `onrename(id, title) => Promise<string>` | Renders the drawer close button, New conversation, the Wordle quick entry, the search input, the RECENT label, the error/loading/empty/no-match/list states and the footer. Uses `filterConversations`, `deleteFocusIndex`, `focusAfterDelete`, `focusConfirmAction`, `focusMenuItem`, `moveMenuFocus`, `wordsFor` and `history.css`. |
| `HistorySearch.svelte` | `query` (bindable, default `''`) | Accessible search input with an icon and a clear button when the query is non-empty. |
| `HistoryEmpty.svelte` | `mode: 'empty' \| 'noMatches'`, `onclear` | The empty-list hint with a voice or message-box prompt, or the no-match message with Clear search. |
| `HistoryFooter.svelte` | none | A workspace row with an avatar, "Your workspace", and the Open-Meteo weather-data credit. The "Voice Context Studio" line is gone since U3: the header names the open chat instead. |
| `ChatRowMenu.svelte` | `chat`, `words`, `busy`, `live`, `confirmingDelete`, `deleting`, `deleteError`, bindable `editing` and `saving`; `onaskdelete`, `oncanceldelete`, `onconfirmdelete`, `onrename(title)`, `onclose()` | The row menu's items (Rename, Delete and the live-call note), the rename form or the delete confirmation. |
| `RenameForm.svelte` | `words`, `chatId`, `title`, `saving`, `error`, `oncancel`, `onsave(title)` | The labelled title field with Cancel and Save; `onsave` gets the trimmed title, never a blank one. |
| `DeleteConfirm.svelte` | `words: Words`, `busy`, `deleting`, `error`, `oncancel`, `onconfirm` | An inline confirmation group with the title and warning, a soft-disabled Cancel, a Delete button disabled while busy or deleting (label "Deleting…") and an error alert. |
| `history.css` | none | Left-rail styling for geometry, actions, search, rows, menus, delete confirmation, empty state, footer and responsive states. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/history/ChatHistorySidebar.svelte`](../../../../apps/web/src/lib/history/ChatHistorySidebar.svelte) | Conversation list, menus, search, delete and focus management. |
| [`apps/web/src/lib/history/HistoryPanel.svelte`](../../../../apps/web/src/lib/history/HistoryPanel.svelte) | Thin wrapper that forwards conversation and voice state. |
| [`apps/web/src/lib/history/HistorySearch.svelte`](../../../../apps/web/src/lib/history/HistorySearch.svelte) | Search input and clear action. |
| [`apps/web/src/lib/history/HistoryEmpty.svelte`](../../../../apps/web/src/lib/history/HistoryEmpty.svelte) | Empty-list and no-match states. |
| [`apps/web/src/lib/history/HistoryFooter.svelte`](../../../../apps/web/src/lib/history/HistoryFooter.svelte) | Workspace footer and credits. |
| [`apps/web/src/lib/history/ChatRowMenu.svelte`](../../../../apps/web/src/lib/history/ChatRowMenu.svelte) | A row menu's items and the rename flow. |
| [`apps/web/src/lib/history/RenameForm.svelte`](../../../../apps/web/src/lib/history/RenameForm.svelte) | The rename field. |
| [`apps/web/src/lib/history/DeleteConfirm.svelte`](../../../../apps/web/src/lib/history/DeleteConfirm.svelte) | Inline delete confirmation with focus retention. |
| [`apps/web/src/lib/history/chatSearch.ts`](../../../../apps/web/src/lib/history/chatSearch.ts) | Arabic-aware client-side title search. |
| [`apps/web/src/lib/history/deleteFlow.ts`](../../../../apps/web/src/lib/history/deleteFlow.ts) | Focus targets after a delete or a failure. |
| [`apps/web/src/lib/history/menuNav.ts`](../../../../apps/web/src/lib/history/menuNav.ts) | WAI-ARIA menu focus movement. |
| [`apps/web/src/lib/history/history.css`](../../../../apps/web/src/lib/history/history.css) | Left-rail styles. |

## Invariants and failure handling

- **A stale list request cannot win.** List and selection epochs guard every
  late result.
- **Retry is bounded and only for an empty list.** At most two automatic
  retries run, only for transient failures; auth failures need a new session,
  and a stale list on screen is kept rather than replaced by a retry loop.
- **Manual Retry is manual.** It cancels the automatic schedule and does not
  schedule another.
- **A live call needs an explicit decision.** Selecting or creating while live
  stores a pending intent instead of switching; the pending switch ends the
  call first.
- **A delete is not a failed delete because a reload failed.** The delete is
  confirmed before the reload, and the reload failure is swallowed.
- **Focus never falls to the body.** Menu Tab, Escape, delete failure and
  in-flight delete all move focus deliberately.
- **Arabic search is folded, not exact.** Diacritics, hamza forms, alef
  maqsura and ta-marbuta do not block a title match.

## Tests

There is no unit test beside [`apps/web/src/lib/history/`](../../../../apps/web/src/lib/history/); the browser specs and
the conversation-store unit test pin the behaviour.

- [`apps/web/test/history.spec.ts`](../../../../apps/web/test/history.spec.ts) covers title search, Arabic folding,
  selection and `aria-current`, menu dismissal and focus, resuming a
  conversation without starting a microphone session, the empty state, a live
  call's switch and new conversation, inline delete, the in-flight delete lock,
  and refused or failed deletes.
- [`apps/web/test/history-rename.spec.ts`](../../../../apps/web/test/history-rename.spec.ts) covers renaming from the
  menu (Enter saves, Escape keeps the old name, a blank name cannot be saved) and a voice rename refreshing the list.
- [`apps/web/test/history-retry.spec.ts`](../../../../apps/web/test/history-retry.spec.ts) covers a transient failure recovering
  automatically and an exhausted automatic retry followed by manual Retry.
- [`apps/web/src/lib/voice/conversations.retry.test.ts`](../../../../apps/web/src/lib/voice/conversations.retry.test.ts) pins the retry delays,
  the empty-list condition, the auth-code exclusion, epoch guards and manual
  retry behaviour.
- [`apps/web/src/lib/voice/selection.test.ts`](../../../../apps/web/src/lib/voice/selection.test.ts) only covers `create`, with the
  default non-live voice state. The live and connecting switching paths are
  covered by [`apps/web/test/history.spec.ts`](../../../../apps/web/test/history.spec.ts).
