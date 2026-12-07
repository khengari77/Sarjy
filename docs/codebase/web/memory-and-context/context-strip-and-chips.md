# Context strip and chips

The context strip is the read-only "Used in this chat" lens on the compiler's
output for the selected conversation. It fetches the compiled block inventory,
keeps the memory and retraction rows, and renders them as chips with a state
label and a plain-language reason. A compact budget meter reports the character
budget when the server returns one. The strip never writes context state.

## Where it sits

`ContextStrip.svelte` is mounted by `MemoryPanel.svelte` inside the Memory
popup. It creates a `ContextStripState` from
[`apps/web/src/lib/context/strip.svelte.ts`](../../../../apps/web/src/lib/context/strip.svelte.ts), which calls
`loadContextBlocks` in [`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts). `context.ts` also
owns the strict parsers and re-exports [`apps/web/src/lib/context/mind.ts`](../../../../apps/web/src/lib/context/mind.ts), which
maps blocks to chips and budget values. [`apps/web/src/lib/context/copy.ts`](../../../../apps/web/src/lib/context/copy.ts)
supplies the retraction labels and the words used by the receipt.

The only route here is `GET
/api/v1/conversations/{id}/context/blocks?limit=100`. The strip is cold UI: it
loads when the panel mounts, and refreshes in place when the conversation or the
finalised-turn revision changes.

## Walkthrough

### Fetch and parse

`loadContextBlocks(conversationId, fetchImpl = fetch)` builds
`conversations/{id}/context/blocks?limit=100` and sends it through the private
`getJson`. A network throw becomes `ContextRequestError('API_UNAVAILABLE')`. A
response body that cannot be parsed becomes `API_RESPONSE_INVALID` when the
response was ok, else `HTTP_<status>`. A non-ok response throws the server's
`detail.code` when it is a non-empty string, otherwise `HTTP_<status>`; the
error carries the numeric status.

`parseContextBlocks` requires an object with a `blocks` array. Every block
requires a string `id`, `kind`, `role`, `text` and `state`, a boolean
`truncated`, a finite numeric `estimated_tokens`, and a `reason` that is a
string or null/undefined. The optional `budget`, when present, must have finite
numeric `used_chars` and `limit_chars`. Any violation throws
`CONTEXT_INVALID:<path>`.

### Strip lifecycle

`ContextStripState` holds reactive `data`, `loading`, `error`, the private
loaded-for conversation, the last refresh key, a generation and a retry nonce.
The derived `chips` and `budget` values are empty or undefined unless the loaded
data belongs to the selected conversation.

The constructor installs one effect that calls `refresh()`. `refresh` builds a
key from conversation, revision and nonce and returns immediately for a repeat.
It bumps the generation, and with no conversation it clears data, the
loaded-for marker, loading and error. A conversation switch clears the loaded
data before the request; a revision refresh may keep same-conversation data
visible while the next request runs. On success the result is stored only if the
generation and conversation still match. On failure, and under the same guard,
data and the loaded-for marker are cleared and `friendlyBlocksError()` becomes
the error. `retry()` increments the nonce and refreshes, so the repeat-key check
cannot suppress it.

### Chips

`memoryChips(blocks)` keeps only `kind === 'memory'` or `kind === 'retraction'`
blocks and drops the `deleted` chips (a deleted fact never shows). Turns and tool
results belong to the transcript receipt. The state labels are plain words: "Used",
"Didn't fit", "Not used", "Hidden by you", "Forgotten in this chat".

For a memory block, the chip state is chosen in this order:

| Block state and reason | Chip state |
| --- | --- |
| `state === 'included'` | `included` |
| `state === 'not_sent'` with reason `budget` or `budget_or_tool_policy` | `over_budget` |
| any other `not_sent` | `not_included` |
| `state === 'excluded'`, or reason `conversation_exclusion` | `forgotten` |
| `state === 'blocked'` with reason `hidden` | `hidden` |
| `state === 'blocked'` with reason `deleted` | `deleted` |
| `state === 'blocked'` with reason `lineage` | `replaced` |
| any other `blocked` state | `not_included` |

`humanReason` maps known reason codes (`budget`, `budget_or_tool_policy`,
`conversation_exclusion`, `hidden`, `deleted`, `lineage`,
`older_than_history_limit`, `source_of_blocked_memory`,
`derived_from_blocked_record`) and replaces underscores with spaces for an
unknown code. A chip's text is a 64-character excerpt; its accessible label is
the excerpt plus the state label and a differing reason.

A retraction block is different: its chip has the fixed label
`RETRACTION_CHIP_LABEL`, the fixed tooltip `RETRACTION_CHIP_TOOLTIP`, no reason
and no text, and `retraction: true`. Its block text can quote a forgotten fact,
so it is never rendered.

### Budget meter

`meterValues(budget)` rounds `used_chars` and `limit_chars` and clamps both at
zero. `now` is the smaller of used and limit, so the fill width never exceeds
100%. `max` is at least 1 for the ARIA maximum, `percent` is zero when the limit
is zero, and `over` compares the raw used value with the limit.

## Symbols

### [`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts)

| Symbol | Behaviour |
| --- | --- |
| `ContextKind` | `'memory'`, `'tool'` or `'history'`. |
| `ContextTrust` | `'data'` or `'conversation'`. |
| `ContextIncluded` | `{id, kind, text, trust, withheld}` for an included item. |
| `ContextExcluded` | `{id, reason}`; text is deliberately dropped. |
| `ContextBudget` | `{used_chars, limit_chars}`. |
| `ContextDiff` | `{added, removed}` id lists. |
| `TurnContext` | A stored receipt: turn id, revision, prompt hash, history count, included and excluded items, budget, previous turn and diff. |
| `ContextBlock` | A compiled block: id, kind, role, text, truncated flag, token estimate, state and optional reason. |
| `ContextBlocks` | `{blocks, budget?}`; the budget is optional. |
| `FetchLike` | A `fetch`-shaped function accepted for tests. |
| `ContextRequestError` | An `Error` with a `code` and numeric `status` (default 0) and name `ContextRequestError`. |
| `parseTurnContext(value)` | Validates every receipt field, rejects unknown kinds and trusts and non-finite counts, and drops excluded text. |
| `parseContextBlocks(value)` | Parses blocks and an optional budget; malformed input throws. |
| `loadTurnContext(conversationId, turnId, fetchImpl)` | GETs one turn's receipt and parses it. |
| `loadContextBlocks(conversationId, fetchImpl)` | GETs the block inventory at `limit=100` and parses it. |
| `isContextNotFound(error)` | True for a `ContextRequestError` with status 404. |
| `friendlyReceiptError()` | "The context receipt could not be loaded. Retry when the connection is back." |
| `friendlyBlocksError()` | "The compiled context could not be read. Your saved facts are still listed." |

`context.ts` re-exports `./mind`, so callers can import `memoryChips`,
`meterValues` and the chip types from the same module.

### [`apps/web/src/lib/context/copy.ts`](../../../../apps/web/src/lib/context/copy.ts)

| Symbol | Behaviour |
| --- | --- |
| `RETRACTION_CHIP_LABEL` | "Forget reminder in context". |
| `RETRACTION_CHIP_TOOLTIP` | "Sarjy was told to forget something you removed". |
| `ContextWords` | The receipt and inspector word set: why, loading, missing, characters, retry, withheld, and the inspector's titles, block names, badges, buttons and bar label. |
| `contextWords()` | Returns the word set. |

### [`apps/web/src/lib/context/mind.ts`](../../../../apps/web/src/lib/context/mind.ts)

| Symbol | Behaviour |
| --- | --- |
| `ChipState` | `included`, `hidden`, `forgotten`, `deleted`, `replaced`, `over_budget` or `not_included`. |
| `ContextChip` | `{id, state, label, reason, text, accessible, tooltip?, retraction}`. |
| `humanReason(reason)` | Maps known reason codes to copy and turns underscores into spaces otherwise. |
| `chipFor(block)` | Maps one block to a chip; retraction blocks get the fixed label, tooltip and no text. |
| `memoryChips(blocks)` | Keeps memory and retraction blocks, maps them through `chipFor` and drops `deleted` chips: a deleted fact never shows. |
| `MeterValues` | `{used, limit, now, min, max, percent, over}`. |
| `meterValues(budget)` | Rounds, clamps and computes the meter values. |
| `contextKindLabel` | "Memory", "Lookup" or "Message" for an item kind; the inspector's block cards use it. |

### [`apps/web/src/lib/context/strip.svelte.ts`](../../../../apps/web/src/lib/context/strip.svelte.ts)

| Symbol | Behaviour |
| --- | --- |
| `ContextStripOptions` | Getters for `conversationId` and `revision`, plus an optional `fetch`. |
| `ContextStripState` | Reactive fetch state with derived `chips` and `budget`. |
| `createContextStrip` | Constructs a `ContextStripState` from the options. |

## Components

| Component | Props | What it renders and which module it uses |
| --- | --- | --- |
| `ContextStrip.svelte` | `conversationId: string \| null`, `revision = ''` | The "Used in this chat" section (plain words, sentence case, U3). Shows a compact `BudgetMeter` labelled "Room used in this chat" when a budget exists, a loading line, an error with Retry, the no-conversation prompt, the no-chips line, or `MindChips`. It creates the strip state and imports `memory.css`. |
| `MindChips.svelte` | `chips: ContextChip[]` | A list of toggle buttons. Each button shows the excerpt, or the fixed label for a retraction, plus the state label and an expandable reason popover. `aria-expanded` follows the per-id revealed record; `aria-label` is the chip's accessible text. A retraction chip omits the text and state suffix. |
| `BudgetMeter.svelte` | `budget`, `label`, `compact = false` | A `role="meter"` with ARIA now/min/max, a fill width from `percent`, and "used / limit characters". It uses `meterValues` from `context.ts`. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts) | Strict parsers, fetch helpers and error copy. |
| [`apps/web/src/lib/context/copy.ts`](../../../../apps/web/src/lib/context/copy.ts) | Retraction labels and receipt words. |
| [`apps/web/src/lib/context/mind.ts`](../../../../apps/web/src/lib/context/mind.ts) | Block-to-chip and budget mapping. |
| [`apps/web/src/lib/context/strip.svelte.ts`](../../../../apps/web/src/lib/context/strip.svelte.ts) | Reactive strip fetch lifecycle. |
| [`apps/web/src/lib/context/ContextStrip.svelte`](../../../../apps/web/src/lib/context/ContextStrip.svelte) | Strip view. |
| [`apps/web/src/lib/context/MindChips.svelte`](../../../../apps/web/src/lib/context/MindChips.svelte) | Chip list and reason popover. |
| [`apps/web/src/lib/context/BudgetMeter.svelte`](../../../../apps/web/src/lib/context/BudgetMeter.svelte) | Accessible budget meter. |

## Invariants and failure handling

- **Strict parsing.** A malformed receipt or block throws instead of rendering
  partial data. Unknown kinds, trusts and non-finite counts are rejected.
- **Excluded text never reaches the UI.** `parseExcluded` keeps only the id and
  reason even when the response includes text.
- **Retraction text never reaches the UI.** `chipFor` and `MindChips` render a
  fixed label and tooltip with no block text.
- **Late responses are discarded.** The strip guards on both a generation
  counter and the conversation getter.
- **A switch never shows the previous conversation's chips.** A same-conversation
  revision refresh may keep them visible; a conversation change clears data
  before the request.
- **No write path.** The strip and its components only read.

## Tests

- [`apps/web/src/lib/context/context.test.ts`](../../../../apps/web/src/lib/context/context.test.ts) pins receipt parsing, rejection of
  a malformed included kind and a missing budget, dropping excluded text, the
  404 recognition, block parsing and malformed blocks, chip mapping, meter
  clamping and diff labels.
- [`apps/web/src/lib/context/mind.test.ts`](../../../../apps/web/src/lib/context/mind.test.ts) pins the full `(kind, state, reason)`
  chip table, unknown reasons, and the retraction chip rendering without its
  block text in the DOM.
- [`apps/web/src/lib/context/strip.svelte.test.ts`](../../../../apps/web/src/lib/context/strip.svelte.test.ts) pins clearing chips on a
  conversation switch and discarding a late response for the previous
  conversation.
- Browser coverage of the strip is indirect: [`apps/web/test/memory-control.spec.ts`](../../../../apps/web/test/memory-control.spec.ts)
  and [`apps/web/test/memory-popup.spec.ts`](../../../../apps/web/test/memory-popup.spec.ts) mount the panel that contains it, but
  the unit tests are the detailed specification of the chip and meter values.
