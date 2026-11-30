# Memory explorer

The memory explorer is the browser surface for the transparent memory contract:
every saved fact is listed with its source, revision and timestamp, and each row
separates persistence, search retrieval, candidate eligibility and conversation
exclusion. Hide and restore are server-confirmed and reversible; delete is
permanent and available only here. The surface never invents a record and never
claims a write the server did not confirm.

## Where it sits

`MemoryPanel` is the top-level view. It is mounted by the `memory` snippet in
[`apps/web/src/routes/+page.svelte`](../../../../apps/web/src/routes/+page.svelte) and wrapped by the shell's `MemoryDialog`,
which is open only while `panels.memory_explorer` is true. The panel creates a
`MemoryExplorer` from [`apps/web/src/lib/memory/explorer.svelte.ts`](../../../../apps/web/src/lib/memory/explorer.svelte.ts); the explorer
calls [`apps/web/src/lib/memory/memory.ts`](../../../../apps/web/src/lib/memory/memory.ts) for all HTTP work through
`request` in [`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts). [`apps/web/src/lib/memory/scope.ts`](../../../../apps/web/src/lib/memory/scope.ts)
supplies the scope badge copy, and [`apps/web/src/lib/memory/memory.css`](../../../../apps/web/src/lib/memory/memory.css) styles
the panel, rows, chips, dialogs, diff and proposal card.

The explorer reads and writes the owner-scoped memory routes and the
conversation-scoped exclusion routes. It does not read or write the database
directly. The panel is cold UI: opening it triggers the list request, and a
finalised turn triggers a refresh of an already-open panel.

## Walkthrough

### Mounting and lifecycle

`MemoryPanel` accepts `conversationId`, `active` (the popup is visible) and
`revision` (a string that changes when a turn finalises or the chat changes).
It creates one `MemoryExplorer` with getter functions for all three values, so
the explorer always reads the current props rather than a snapshot.

The explorer installs two Svelte effects in its constructor:

1. The first effect compares the current `conversationId` with the last loaded
   scope. On a change it records the scope, resets transient search and row
   state, and calls `reload()`. The initial run also loads, because `#loadedFor`
   starts as `undefined`.
2. The second effect watches `${active}:${revision}`. It seeds the last signal
   without loading on the first run, and when the signal changes while the panel
   is active it calls `refresh()`. A panel can remain mounted while a voice turn
   saves, hides or restores facts, so activation and a finalised-turn revision
   both refresh.

`refresh()` reloads without flashing the loading state; `reload()` sets
`loading` and then refreshes. `#refresh` increments a generation, clears the
list error, fetches up to `min(100, max(50, items.length))` rows, drops the
result if the conversation or generation moved on, and on an initial failure
replaces the list with the empty page. Any failure sets `listError` through
`friendlyListError` and clears `loading`.

### Listing and paging

`#fetch` calls `loadMemories(scope, offset, limit)` and maps the server's
`next_offset` into `nextOffset`. Hidden rows remain in the list with status
`hidden`; deleted rows are never returned. `loadMore()` does nothing when
`nextOffset` is `null`; otherwise it fetches the next page, keeps the generation
it started with, dedupes by id, and appends. A load-more failure sets the same
list error but does not clear the rows already shown.

The derived `rows` value maps every item through `labelsFor(item,
retrieved)` using the ids from the current search result set. The derived
`outsideSearchMatches` value counts search hits that are in no loaded list, and
is zero until a search has run.

### Hide, restore and delete

`hide(id)` and `restore(id)` call `#change(id, 'hide' | 'unhide')`; `remove(id)`
calls `#change(id, 'delete')` and is meant only after the confirmation dialog.

`#change` uses a synchronous `Set` of in-flight ids in addition to the reactive
`busy` record, so a double click cannot send two requests before Svelte
re-renders the disabled button. It clears the id's previous row error, awaits
`changeVisibility`, applies the confirmed state locally so a failed refresh
cannot show a stale row, removes the id from the search results, and refreshes.
A delete decrements `total` only when the row is present and never below zero.
A hide sets the row status to `hidden`; a restore sets it to `active`. On
failure the row is untouched and `rowErrors[id]` receives
`visibilityFailureText(action, error)`; the method resolves `false`.

### Search

`search(value)` needs a conversation; without one it returns immediately. It
sets `searching`, clears `searchError`, posts `searchMemories`, filters through
`relevantHits(value, results)`, and sets `searchRan`. A failure clears the
results, leaves `searchRan` false and stores `friendlyMemoryError(code)`. A
result that resolves after a conversation switch is dropped, including the
`searching` reset.

### Parse, format and error helpers

`loadMemories`, `searchMemories`, `previewExclusion`, `confirmExclusion` and
`undoExclusion` are thin typed wrappers over `request`. `previewExclusion`
sends only exact memory ids and returns the signed proposal; the confirmation
sends the signed token, the expected revision and an idempotency key, never the
client's id list. `newIdempotencyKey` returns `kind-uuid` when
`crypto.randomUUID` exists, otherwise a time and random suffix, capped at 100
characters. `changeVisibility` uses the action name verbatim, so a restore posts
to `.../unhide`, and delete uses the `DELETE` method.

`labelsFor` returns every state dimension separately and picks the strongest
true summary: a non-active row uses its status label, an excluded active row
says "Excluded from this conversation", a candidate says "Candidate for the next
compiled context", an eligible row outside the candidate set says "Eligible, but
outside the current context candidates", and the rest say "Stored only".
`statusLabel` maps `active` to "Current version", `superseded` to "Earlier
version (corrected)", `hidden` to "Hidden", `inactive` to "Inactive" and
`excluded` to "Excluded", defaulting to "Stored fact".

`friendlyListError` always speaks as a read failure and says a confirmed change
still stands; it never says "Nothing was changed". `friendlyMemoryError` has
specific copy for unavailable embeddings, revision conflict, already-restored
operations, a missing memory, unconfigured proposals and an exhausted daily
budget, with a generic "did not confirm" line otherwise. `mutationFailure`
classifies an `HTTP_4xx` code or one of the known confirmation-rejection codes as
`rejected`; a timeout, dropped connection, 5xx or unparsable body is `unknown`
and explicitly claims nothing either way.

`matchesOutsideLoaded` counts search hits whose id is absent from every supplied
list; it takes the results first, then any number of loaded lists. `retrievedIds`
builds the set used by the row labels.
`formatTimestamp` formats a valid date with an English locale and returns the
raw value when the date is invalid. `provenance` starts with "Saved from
conversation …" and appends the source turn and the corrected record id when
present.

## Symbols

### Contract and row types

| Symbol | Behaviour |
| --- | --- |
| `MemoryList` | Generated contract type for the paginated memory list. |
| `MemoryListItem` | Generated contract type for one saved fact. |
| `MemorySearchResult` | Generated contract type for a search result. |
| `ContextProposal` | Generated contract type for the signed exclusion preview. |
| `ContextConfirmation` | Generated contract type for a confirmed exclusion. |
| `ContextUndoResult` | Generated contract type for an undone exclusion. |
| `MemorySearchHit` | A search result extended with an optional cosine `distance`. |
| `MemoryLabels` | Booleans `stored`, `retrieved`, `candidate`, `eligible`, `excluded` plus a `summary`. |
| `MemoryRow` | A list item paired with its `MemoryLabels`. |
| `MemoryVisibility` | Generated contract type for a hide, restore or delete response. |
| `VisibilityAction` | `'hide'`, `'unhide'` or `'delete'`. |
| `MutationFailureKind` | `'rejected'` or `'unknown'`. |
| `MutationFailure` | `{kind, code, message}` for a failed mutation. |

### Display and copy

| Symbol | Behaviour |
| --- | --- |
| `shortId(value)` | First 8 characters plus an ellipsis for ids longer than 12, else the value; empty for null. |
| `statusLabel(status)` | Maps a memory status to copy, defaulting to "Stored fact". |
| `labelsFor(item, retrieved)` | Derives the four state dimensions and the strongest true summary. |
| `retrievedIds(results)` | Returns the set of result ids. |
| `formatTimestamp(value)` | Locale string for a valid date, otherwise the raw value. |
| `provenance(item)` | "Saved from conversation …", plus optional source turn and "corrects …". |
| `friendlyListError(code)` | Read-side copy; auth gets a sign-in line and both variants say a confirmed change still stands. |
| `friendlyMemoryError(code)` | Maps known memory and context errors to calm copy. |
| `mutationFailure(error)` | Classifies a confirmed rejection versus an unknown outcome and supplies the matching message. |

### Scope

| Symbol | Behaviour |
| --- | --- |
| `MemoryScope` | `'conversation'` (deleted with the chat) or `'global'` (kept across chats). |
| `ScopeBadgeCopy` | `{scope, label, description}` for the scope badge. |
| `scopeBadge` | Maps the server's scope to EN/AR badge copy; anything other than the exact string `conversation` becomes global, so a missing or unknown scope never promises deletion with the chat. Takes the scope and an optional Arabic flag. |

### HTTP wrappers

| Symbol | Behaviour |
| --- | --- |
| `loadMemories(conversationId, offset = 0, limit = 50)` | GETs the paginated owner list, adding `conversation_id` only when non-null. |
| `SEARCH_MAX_DISTANCE` | Cosine distance at or below which a hit counts even with no shared word (`0.5`). |
| `relevantHits(query, hits)` | Keeps a hit whose numeric distance is at most the threshold or which shares a word prefix of length at least three. |
| `searchMemories(conversationId, query, limit = 10)` | POSTs a semantic search for the conversation. |
| `previewExclusion(conversationId, memoryIds)` | POSTs exact memory ids and returns a signed proposal. |
| `confirmExclusion(conversationId, proposal, expectedRevision, idempotencyKey)` | POSTs the signed token, expected revision and key. |
| `undoExclusion(conversationId, operationId, expectedRevision, idempotencyKey)` | POSTs an exclusion undo. |
| `newIdempotencyKey(kind)` | Returns `kind-uuid` or a time/random fallback, capped at 100 characters. |
| `changeVisibility(memoryId, action)` | DELETE for delete, otherwise POST to `hide` or `unhide`; the id is URL-encoded. |
| `visibilityFailureText` | Session-expiry line, or "Couldn't hide/restore/delete this memory. Nothing changed; try again." Takes the action and the error. |
| `matchesOutsideLoaded` | Counts search hits absent from every supplied list; accepts the results and then one or more loaded lists. |

### Explorer

| Symbol | Behaviour |
| --- | --- |
| `MemoryExplorerOptions` | Getters for `conversationId`, `active` and `revision`. |
| `MemoryExplorer` | Reactive class holding items, paging, search, busy and row-error state. |
| `createMemoryExplorer` | Constructs a `MemoryExplorer` from the options. |

`MemoryExplorer` exposes `items`, `total`, `nextOffset`, `loading`,
`loadingMore`, `listError`, `query`, `searching`, `searchError`, `searchRan`,
`searchResults`, `busy`, `rowErrors`, derived `rows` and
`outsideSearchMatches`, and the methods `reload`, `refresh`, `loadMore`,
`search`, `hide`, `restore` and `remove`.

## Components

| Component | Props and callbacks | What it renders and which module it uses |
| --- | --- | --- |
| `MemoryPanel.svelte` | `conversationId`, `active`, `revision`; internal `askDelete(row, trigger)` and `confirmDelete()` | Owns the explorer, `pendingDelete` and `deleting`; renders `MemoryIntro`, `ChatMemoryMode`, `ProposalCard`, `ContextStrip`, `MemorySearch`, the no-match status, `MemoryCandidateList` and, when a delete is pending, `DeleteMemoryDialog`. `confirmDelete` calls `explorer.remove`, then clears the pending state even on failure so the row keeps its inline error. |
| `MemoryIntro.svelte` | `conversationId` | Static explanation that the states stay separate and that candidacy is not a promise of model input; warns when no conversation is selected and states that hide is reversible and delete is permanent and only available in the dialog. |
| `MemoryCandidateList.svelte` | `rows`, `loading`, `error`, `total`, `hasMore`, `loadingMore`, `busy`, `rowErrors`, `searchRan`, `outsideSearchMatches`; callbacks `onretry`, `onloadmore`, `onhide`, `onrestore`, `ondelete(row, trigger)` | Renders the loading line, an error block with Retry, an empty state, or the shown-of-total count, search notes, row list and Load more. Passes per-row busy and error to `MemoryRow.svelte`. |
| `MemoryRow.svelte` | `row`, `busy`, `error`; `onhide()`, `onrestore()`, `ondelete(trigger)` | Renders content, `ScopeBadge`, summary and chips (Stored plus Matched search, Candidate and Excluded as applicable, or a single Hidden chip), one hide/restore toggle and a delete icon for `active` or `hidden` rows, an optional inline error, and the timestamp, version, status, provenance and short record id. It uses `labelsFor` results from the explorer and `formatTimestamp`, `provenance`, `shortId`, `statusLabel` from `memory.ts`. |
| `MemoryIconButton.svelte` | `kind: 'hide' \| 'restore' \| 'delete'`, `disabled`, `onclick` | Icon-only button whose accessible name and tooltip come from a label map. |
| `MemorySearch.svelte` | `query` (bindable), `searching`, `error`, `disabled`, `onsearch(query)` | Submits a non-empty trimmed query unless searching or disabled; shows "Searching…" and an alert on error. |
| `MemoryDialog.svelte` | `open`, `dir`, `children` snippet, `returnFocus`, `onclose` | Renders a scrim and a modal dialog with a close button and a scrollable region. Focus goes to Close on open and returns to `returnFocus` when still connected. Escape closes; Tab is trapped with `wrapTab`; arrow, page, Home and End on the close control scroll the body. A scrim click closes. It imports `memory.css`. |
| `MemoryLauncher.svelte` | `open` (bindable, default false), `dir`, `element` (bindable button reference) | Header Memory button; a click sets `open = true`; `aria-expanded` follows `open`. |
| `DeleteMemoryDialog.svelte` | `content`, `busy`, `trigger`, `fallback`, `ondelete`, `oncancel` | Body-portalled modal because the drawer is transformed. Previews content at 140 characters and states that deletion is permanent and only possible here, never by voice. Focus moves to Cancel on mount and back to the trigger when connected, else `fallback`. While busy it focuses the dialog and captures Escape/Tab at the window. |
| `ChatMemoryMode.svelte` | `conversationId`, `revision`, `arabic` | See [`memory-modes-and-proposals.md`](memory-modes-and-proposals.md). |
| `ProposalCard.svelte` | `conversationId`, `revision`, `arabic` | See [`memory-modes-and-proposals.md`](memory-modes-and-proposals.md). |
| `ScopeBadge.svelte` | `scope`, `arabic` | Renders `scopeBadge` as a label with the description as tooltip and accessible name; `data-scope` drives styling. |
| `ContextDiff.svelte` | `diff`, `title`, `removedLabel`, `keptLabel` | Shows revision before and after, excluded and preserved counts, and the removed, kept and added id lists using short ids. Added ids are labelled "Restored". |
| `ExclusionReview.svelte` | `preview`, `title`, `busy`, `error`, `onconfirm`, `oncancel` | Preview-only exclusion confirmation: matched facts, preserved records with reasons, an ambiguity warning, the diff and a Confirm button disabled while busy or when nothing would be removed. No component in [`apps/web/src`](../../../../apps/web/src) imports it. |
| `ExclusionOutcome.svelte` | `confirmation`, `undoResult`, `undoBusy`, `undoError`, `onundo` | Shows a confirmed exclusion with its applied diff and Undo, then the undo result. A zero-length `restored_ids` explicitly says no fact became eligible and nothing is claimed as restored. No component in [`apps/web/src`](../../../../apps/web/src) imports it. |
| `memory.css` | none | Shared styles for the panel, rows, chips, dialogs, diff and proposal card; imported by `MemoryDialog`, `MemoryPanel`, `ContextStrip`, `ContextReceiptPanel` and `TurnContextReceipt`. |

The exclusion preview/confirm/undo path is exported by `memory.ts` through
`previewExclusion`, `confirmExclusion`, `undoExclusion` and
`newIdempotencyKey`, and its view components exist, but `MemoryPanel.svelte`
mounts neither `ExclusionReview.svelte` nor `ExclusionOutcome.svelte`. The
panel's mounted actions are search, hide, restore and delete.

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/memory/memory.ts`](../../../../apps/web/src/lib/memory/memory.ts) | Contract types, display helpers, error copy, HTTP wrappers and visibility actions. |
| [`apps/web/src/lib/memory/scope.ts`](../../../../apps/web/src/lib/memory/scope.ts) | Scope badge copy. |
| [`apps/web/src/lib/memory/explorer.svelte.ts`](../../../../apps/web/src/lib/memory/explorer.svelte.ts) | Reactive list, paging, search and visibility lifecycle. |
| [`apps/web/src/lib/memory/MemoryPanel.svelte`](../../../../apps/web/src/lib/memory/MemoryPanel.svelte) | Panel composition and delete-dialog state. |
| [`apps/web/src/lib/memory/MemoryCandidateList.svelte`](../../../../apps/web/src/lib/memory/MemoryCandidateList.svelte) | List states, count and load-more control. |
| [`apps/web/src/lib/memory/MemoryRow.svelte`](../../../../apps/web/src/lib/memory/MemoryRow.svelte) | One saved fact with states, actions and provenance. |
| [`apps/web/src/lib/memory/MemoryIntro.svelte`](../../../../apps/web/src/lib/memory/MemoryIntro.svelte) | Static explanation of the state model and deletion rule. |
| [`apps/web/src/lib/memory/MemorySearch.svelte`](../../../../apps/web/src/lib/memory/MemorySearch.svelte) | Search form. |
| [`apps/web/src/lib/memory/MemoryDialog.svelte`](../../../../apps/web/src/lib/memory/MemoryDialog.svelte) | Modal shell, focus trap and scroll keys. |
| [`apps/web/src/lib/memory/MemoryLauncher.svelte`](../../../../apps/web/src/lib/memory/MemoryLauncher.svelte) | Header Memory button. |
| [`apps/web/src/lib/memory/DeleteMemoryDialog.svelte`](../../../../apps/web/src/lib/memory/DeleteMemoryDialog.svelte) | Permanent-delete confirmation. |
| [`apps/web/src/lib/memory/MemoryIconButton.svelte`](../../../../apps/web/src/lib/memory/MemoryIconButton.svelte) | Icon-only hide, restore and delete controls. |
| [`apps/web/src/lib/memory/ScopeBadge.svelte`](../../../../apps/web/src/lib/memory/ScopeBadge.svelte) | Scope badge view. |
| [`apps/web/src/lib/memory/ContextDiff.svelte`](../../../../apps/web/src/lib/memory/ContextDiff.svelte) | Revision and id diff view. |
| [`apps/web/src/lib/memory/ExclusionReview.svelte`](../../../../apps/web/src/lib/memory/ExclusionReview.svelte) | Unmounted exclusion preview view. |
| [`apps/web/src/lib/memory/ExclusionOutcome.svelte`](../../../../apps/web/src/lib/memory/ExclusionOutcome.svelte) | Unmounted exclusion outcome view. |
| [`apps/web/src/lib/memory/memory.css`](../../../../apps/web/src/lib/memory/memory.css) | Shared memory, context and diff styles. |
| [`apps/web/src/lib/memory/README.md`](../../../../apps/web/src/lib/memory/README.md) | Directory prose notes; its route examples use `/v1/...`, so they omit the `/api` prefix that `request` supplies, and the source modules above are authoritative. |

## Invariants and failure handling

- **No optimistic visibility write.** `#change` applies local state only after
  `changeVisibility` resolves; a rejected call leaves the row as it was and
  stores a short per-row error.
- **One in-flight request per memory id.** The synchronous `#inFlight` set
  closes the double-click window before the reactive disabled state exists.
- **Conversation and generation scoping.** A switch resets transient state and
  bumps the generation; a late page or search result is discarded.
- **Candidate is not inclusion.** `labelsFor` requires `status === 'active'`,
  no exclusion and `included_in_conversation === true` for a candidate;
  `candidate_eligible` alone yields eligibility, not candidacy.
- **Read failures are not mutation failures.** `friendlyListError` never claims
  nothing changed; `mutationFailure` says nothing either way when the outcome
  is unknown.
- **Deletion is not a voice action.** `DeleteMemoryDialog` and `MemoryIntro`
  both state that deletion happens only in the dialog.

## Tests

- [`apps/web/src/lib/memory/memory.test.ts`](../../../../apps/web/src/lib/memory/memory.test.ts) pins the state labels and candidate
  semantics, provenance, read-versus-mutation copy, idempotency keys, the
  visibility routes and search relevance.
- [`apps/web/src/lib/memory/explorer.svelte.test.ts`](../../../../apps/web/src/lib/memory/explorer.svelte.test.ts) pins refresh after a voice
  hide and undo, a single request for a double hide, and a row left in place
  with a short error after a failure.
- [`apps/web/src/lib/memory/scope.test.ts`](../../../../apps/web/src/lib/memory/scope.test.ts) pins conversation and global labels,
  Arabic copy and the unknown-scope fallback to global.
- [`apps/web/test/memory-panel.spec.ts`](../../../../apps/web/test/memory-panel.spec.ts) covers the list, hide and restore, the
  delete confirmation and focus, the in-flight lock, failure copy and a voice
  refresh.
- [`apps/web/test/memory-panel-recovery.spec.ts`](../../../../apps/web/test/memory-panel-recovery.spec.ts) covers a fact saved while the
  popup was closed appearing on reopen.
- [`apps/web/test/memory-popup.spec.ts`](../../../../apps/web/test/memory-popup.spec.ts) covers the launcher, dialog focus trap,
  Escape and scrim, voice opening, the inert background, delete inside the
  popup, responsive layout and a live call.
- [`apps/web/test/memory-scroll.spec.ts`](../../../../apps/web/test/memory-scroll.spec.ts) covers list scrolling at set viewports.
- [`apps/web/test/memory-harness.ts`](../../../../apps/web/test/memory-harness.ts) provides the shared mocked memory and
  conversation routes and the popup helper.
