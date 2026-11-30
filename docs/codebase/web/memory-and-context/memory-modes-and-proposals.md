# Memory modes and Ask-mode proposals

This file covers the per-chat memory mode control and the Ask-mode proposal
card. The mode control reads the conversation's stored override and effective
mode, and writes a per-chat override or clears it so the chat follows the
account default. The proposal card shows the pending Ask-mode suggestion for the
chat and confirms or declines it. Both surfaces act only on server-confirmed
state.

## Where it sits

`ChatMemoryMode.svelte` and `ProposalCard.svelte` are mounted by
`MemoryPanel.svelte` inside the Memory popup. Their data comes from
[`apps/web/src/lib/memory/chatMemoryMode.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.ts) and
[`apps/web/src/lib/memory/proposal.ts`](../../../../apps/web/src/lib/memory/proposal.ts); both use `request` from
[`apps/web/src/lib/api.ts`](../../../../apps/web/src/lib/api.ts).

The mode read is not a dedicated endpoint: the conversation list already carries
`memory_mode` and `effective_memory_mode`, so `loadChatMemory` reads
`GET /api/v1/conversations` and finds the selected chat. A write is
`PUT /api/v1/conversations/{id}/memory-mode`. A proposal read is
`GET /api/v1/conversations/{id}/memory/proposal`; a decision is
`POST /api/v1/conversations/{id}/memory/proposal/decision`.

Neither surface is on the path to the first audio of a turn. They run while the
Memory popup is open and refresh when the panel's finalised-turn revision
changes.

## Walkthrough: per-chat mode

`normalizeChatMemory` accepts `memory_mode` and `effective_memory_mode`. A value
is a mode only when it is exactly `off`, `ask` or `auto`. The override is that
value or `null`; the effective mode is the valid contract value, then the
override, then `auto`. An unknown stored mode therefore becomes a `null`
override and `auto` effective mode, which is the behaviour of the code and
`chatMemoryMode.test.ts`; the source comment's wording about failing closed to
`off` does not match it. `null` means "follow the account default".

`choiceFor` returns the override or the pseudo-choice `default`. `followsDefault`
is true only when the override is `null`. `effectiveModeText` renders "Mode —
this chat only" or "Mode — account default (all chats)". The effective mode is
always shown, even when following the default, because the account default can
change in Settings without the chat being touched.

`ChatMemoryMode.svelte` keys its load on `${conversationId}:${revision}` and
skips a repeat key. A different conversation resets the state and error. A load
records a generation; a result from an older generation is dropped, and
`loading` is cleared only for the current generation. A successful load that
finds no matching conversation stores `null` and shows only the mode options.

`choose(choice)` ignores a call while saving. It increments the generation so
an in-flight read cannot overwrite the choice, clears `loading`, sets `saving`
and clears the error. `saveChatMemory` sends `{mode: null}` for `default` and the
concrete mode otherwise. On success the returned payload replaces the state; on
failure `chatMemoryFailureText` supplies the line. The segmented control shows
Follow my default, Off, Ask first and Automatic, and disables every button while
saving.

`chatMemoryFailureText` returns the session-expired line for
`WEB_AUTH_REQUIRED`, `ACCOUNT_SESSION_REQUIRED` and `HTTP_401`; every other
failure gets the calm "Couldn't change the memory mode for this chat. Nothing
changed; try again."

## Walkthrough: Ask-mode proposals

`normalizeProposal` turns an unknown payload into `null` unless it is an object
with a non-empty string `confirmation_id` and a non-empty string `text`. An
unknown `kind` becomes `save`, and a missing `created_at` becomes an empty
string. The card must never invent a pending fact.

`loadProposal(conversationId)` reads `{proposal}` and normalises it; a missing or
null proposal becomes `null`. `decideProposal(conversationId, confirmationId,
decision)` posts `{confirmation_id, decision}` with `emptyBody: null`, so a 204
response counts as success.

`ProposalCard.svelte` loads on conversation or revision change with the same
key and generation pattern as the mode control. The live region element is
always in the DOM with `aria-live="polite"` and `aria-atomic="true"`, so an
appearing card is announced; it is hidden by CSS when empty. Save and Not now
call `decideProposal`; both buttons are disabled while a decision is in flight
and show the in-progress label for the chosen action. On success the card clears
the proposal and starts a silent refresh with a bumped generation. The silent
refresh only replaces a loaded proposal; its failure is ignored because the
decision already landed and the next turn revision retries the read. A visible
decision error is never overwritten by that refresh.

`proposalFailureText` returns session-expired copy for the auth codes, "That
suggestion is no longer pending. Nothing was saved." for `PROPOSAL_INVALID`,
`PROPOSAL_EXPIRED`, `CONFIRMATION_NOT_FOUND`, `CONFIRMATION_EXPIRED` and
`MEMORY_NOT_FOUND`, and the generic "Couldn't finish that. Nothing changed; try
again." otherwise.

## Symbols

### [`apps/web/src/lib/memory/chatMemoryMode.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.ts)

| Symbol | Behaviour |
| --- | --- |
| `MemoryMode` | `'off'`, `'ask'` or `'auto'`, matching the server contract. |
| `ChatMemoryChoice` | A `MemoryMode` or the pseudo-choice `'default'`. |
| `ChatMemoryState` | `{memory_mode: MemoryMode \| null, effective_memory_mode: MemoryMode}`. |
| `normalizeChatMemory(payload)` | Normalises a conversation payload; unknown modes become a null override and effective `auto`. |
| `modeLabel(mode, arabic)` | Localised mode name. |
| `modeDescription(mode, arabic)` | Localised mode description. |
| `chatMemoryCopy(arabic)` | The module's copy object: title, scope note, follow label and hint, load/save/session lines, saving label, current prefix and per-mode copy. |
| `choiceFor(state)` | The selected segmented option: the override or `default`. |
| `followsDefault(state)` | True when the override is `null`. |
| `effectiveModeText(state, arabic)` | "Mode — this chat only" or "Mode — account default (all chats)". |
| `chatMemoryFailureText(error, arabic)` | Session-expired line for auth codes, else the calm save-failure line. |
| `loadChatMemory(conversationId)` | GETs the conversation list, finds the id and normalises it; `null` when absent. |
| `saveChatMemory(conversationId, choice)` | PUTs `{mode: null}` for `default` or the mode otherwise and returns the normalised response. |

### [`apps/web/src/lib/memory/proposal.ts`](../../../../apps/web/src/lib/memory/proposal.ts)

| Symbol | Behaviour |
| --- | --- |
| `ProposalKind` | `'save'` or `'replace'`. |
| `ProposalDecision` | `'confirm'` or `'decline'`. |
| `MemoryProposal` | `{confirmation_id, text, kind, created_at}`. |
| `ProposalEnvelope` | `{proposal: MemoryProposal \| null}`. |
| `normalizeProposal(value)` | Returns a proposal only for a non-empty confirmation id and text; unknown kinds become `save`. |
| `proposalHeading(kind, arabic)` | Localised heading for saving or updating a fact. |
| `proposalCopy(arabic)` | Localised Save, Not now, Saving…, Dismissing…, error, expired and session-expired lines. |
| `proposalFailureText(error, arabic)` | Session-expired, "no longer pending" for expiry-family codes, else the generic line. |
| `loadProposal(conversationId)` | GETs the pending proposal and normalises it. |
| `decideProposal(conversationId, confirmationId, decision)` | POSTs the decision and accepts an empty body. |

## Components

| Component | Props | What it renders and which module it uses |
| --- | --- | --- |
| `ChatMemoryMode.svelte` | `conversationId: string \| null`, `revision = ''`, `arabic = false` | Shows "Right now: <effective mode> — <scope>", the mode description, a segmented control (Follow my default, Off, Ask first, Automatic) and the scope note. The current line carries `data-override`; errors carry a test id. Uses `loadChatMemory`, `saveChatMemory`, `choiceFor`, `followsDefault`, `effectiveModeText`, `modeLabel`, `modeDescription`, `chatMemoryCopy` and `chatMemoryFailureText`. Renders nothing without a conversation. |
| `ProposalCard.svelte` | `conversationId: string \| null`, `revision = ''`, `arabic = false` | An always-present polite live region containing, when a proposal exists, the heading, text, Save and Not now buttons and an optional error. Uses `loadProposal`, `decideProposal`, `proposalHeading`, `proposalCopy` and `proposalFailureText`. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/memory/chatMemoryMode.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.ts) | Per-chat mode normalisation, copy, read and write. |
| [`apps/web/src/lib/memory/ChatMemoryMode.svelte`](../../../../apps/web/src/lib/memory/ChatMemoryMode.svelte) | Segmented mode control. |
| [`apps/web/src/lib/memory/proposal.ts`](../../../../apps/web/src/lib/memory/proposal.ts) | Ask-mode proposal normalisation, copy, read and decision. |
| [`apps/web/src/lib/memory/ProposalCard.svelte`](../../../../apps/web/src/lib/memory/ProposalCard.svelte) | Pending proposal card and live region. |

## Invariants and failure handling

- **No optimistic write.** The mode state and the proposal come from the
  server response; a failed save or decision leaves the displayed state in
  place and shows a short line.
- **One save at a time.** A second mode choice is ignored while `saving`; a
  second decision is ignored while `deciding` is set.
- **A starting save invalidates an older read.** `choose` bumps the generation
  and clears `loading`, so a slow load cannot overwrite the chosen mode.
- **Default is a real choice.** `null` is the only representation of "follow the
  account default"; a concrete value is a per-chat override, never an account
  change.
- **Expiry is uniform.** Expired, invalid and missing proposals all receive the
  same "no longer pending" copy, and a decision that lands does not produce a
  second visible error from the refresh.
- **No invented proposal.** A malformed envelope is `null`; the card renders
  nothing.

## Tests

- [`apps/web/src/lib/memory/chatMemoryMode.test.ts`](../../../../apps/web/src/lib/memory/chatMemoryMode.test.ts) pins default and override
  normalisation, the unknown-mode fallback, Arabic copy, GET/PUT routes, the
  null mode for clearing an override, and both failure lines.
- [`apps/web/src/lib/memory/proposal.test.ts`](../../../../apps/web/src/lib/memory/proposal.test.ts) pins proposal normalisation, the
  read and decision routes, acceptance of an empty response body, expiry copy,
  unknown-failure copy and Arabic headings and actions.
- [`apps/web/test/memory-control.spec.ts`](../../../../apps/web/test/memory-control.spec.ts) covers the rendered mode control
  putting a per-chat override and clearing it, scope badges on facts, and the
  proposal card appearing in a live region, saving and declining through the
  mocked routes.
- [`apps/web/test/memory-popup.spec.ts`](../../../../apps/web/test/memory-popup.spec.ts) covers the popup that mounts both
  surfaces.
