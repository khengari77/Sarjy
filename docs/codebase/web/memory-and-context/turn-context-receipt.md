# Turn context receipt

The turn receipt is the lazy "Why this answer" panel attached to an assistant
reply. It fetches the stored context for that turn once, caches it by
conversation and turn, and shows what the compiler included, what it left out
and why, the change from the previous turn, and the prompt hash. It is
read-only.

## Where it sits

[`apps/web/src/lib/context/TurnContextReceipt.svelte`](../../../../apps/web/src/lib/context/TurnContextReceipt.svelte) is rendered per
assistant turn by [`apps/web/src/lib/chat/TranscriptPanel.svelte`](../../../../apps/web/src/lib/chat/TranscriptPanel.svelte). The transcript
panel creates one `TurnContextReceipts` cache from
[`apps/web/src/lib/context/receipt.svelte.ts`](../../../../apps/web/src/lib/context/receipt.svelte.ts) and passes it to every receipt
instance. The cache calls `loadTurnContext` in
[`apps/web/src/lib/context/context.ts`](../../../../apps/web/src/lib/context/context.ts), which reads
`GET /api/v1/conversations/{id}/turns/{turnId}/context` and parses the result.
`ContextReceiptPanel.svelte` renders a parsed receipt and reuses `BudgetMeter`
from [`apps/web/src/lib/context/BudgetMeter.svelte`](../../../../apps/web/src/lib/context/BudgetMeter.svelte).

The receipt is cold UI. Nothing is fetched until the person opens it, and a
ready, missing or in-flight entry is served from the cache on later opens.

## Walkthrough

### Cache and lazy fetch

`TurnContextReceipts` keeps an `entries` record keyed by
`${conversationId}:${turnId}`. The conversation is read through a getter, so the
key follows the current chat. `entry(turnId)` returns the entry for the current
conversation key or a shared idle entry.

`open(turnId)` returns immediately without a conversation. It then builds the
same key and returns for a cached entry whose status is anything other than
`idle` or `error`; that covers `ready`, `missing` and `loading`, so only an
idle or failed turn can start a request. It stores a `loading` entry and calls
`loadTurnContext` with the captured conversation id.

On success the entry becomes `{status: 'ready', data}`. A 404 recognised by
`isContextNotFound` becomes `{status: 'missing', message: 'No context was
recorded for this reply.'}`. Any other failure becomes `{status: 'error',
message: '<friendlyReceiptError()> (<errorCode>)'}`, which the panel offers to
retry.

The response is stored under the key it was requested for. A reply whose
response lands after a conversation switch is therefore stored under the
original conversation and cannot appear in another chat; returning to the
original conversation finds the cached `ready` entry. It also cannot leave the
new conversation's entry stuck loading, because the keys differ.

### Rendering the receipt

`TurnContextReceipt.svelte` keeps a local `open` flag and a panel id derived from
the turn id. The toggle sets `open` and, when opening, calls
`receipts.open(turnId)`. The panel shows the loading line, the missing line, an
error with Retry that calls `receipts.open` again, or the receipt panel when
`entry.data` exists.

`ContextReceiptPanel.svelte` renders the parsed data:

- a `BudgetMeter` with the receipt's budget;
- the history count line;
- the included items except `kind === 'history'`, because the history count
  already covers those. Each item shows its kind chip, a "data, not
  instructions" badge, and either its text or, when `withheld`, the "Hidden
  since this reply, so its text is not shown." line;
- the excluded ids with `shortId` and `humanReason`;
- the diff: the first-turn note when `previous_turn_id` is `null`, the no-change
  note when no ids were added or removed, or the added and removed labels
  resolved through `diffLabel`;
- the first 12 characters of `prompt_sha256` and the same-inputs/same-hash note.

## Symbols

### [`apps/web/src/lib/context/receipt.svelte.ts`](../../../../apps/web/src/lib/context/receipt.svelte.ts)

| Symbol | Behaviour |
| --- | --- |
| `ReceiptStatus` | `'idle'`, `'loading'`, `'ready'`, `'missing'` or `'error'`. |
| `ReceiptEntry` | `{status, data?, message?}` for one cached reply. |
| `ReceiptOptions` | A `conversationId` getter and an optional `fetch`. |
| `TurnContextReceipts` | Reactive cache with `entry(turnId)` and `open(turnId)`. |
| `createTurnContextReceipts` | Constructs a `TurnContextReceipts` from the options. |

## Components

| Component | Props | What it renders and which module it uses |
| --- | --- | --- |
| `TurnContextReceipt.svelte` | `turnId`, `arabic = false`, `receipts: TurnContextReceipts` | The "Why this answer" toggle and its panel. Uses `contextWords`, the shared cache and `ContextReceiptPanel`. |
| `ContextReceiptPanel.svelte` | `data: TurnContext`, `arabic = false` | The budget meter, history count, included items, excluded items, diff and prompt hash. Uses `BudgetMeter`, `contextKindLabel`, `diffLabel`, `humanReason`, `shortId` and `contextWords`, and imports `memory.css`. |

## Source files

| Source | Role |
| --- | --- |
| [`apps/web/src/lib/context/receipt.svelte.ts`](../../../../apps/web/src/lib/context/receipt.svelte.ts) | Per-conversation, per-turn receipt cache. |
| [`apps/web/src/lib/context/TurnContextReceipt.svelte`](../../../../apps/web/src/lib/context/TurnContextReceipt.svelte) | "Why this answer" toggle and panel states. |
| [`apps/web/src/lib/context/ContextReceiptPanel.svelte`](../../../../apps/web/src/lib/context/ContextReceiptPanel.svelte) | Receipt body: budget, items, exclusions, diff and hash. |

## Invariants and failure handling

- **Lazy and cached.** A reply is fetched only when opened, and a ready,
  missing or loading entry is never fetched twice.
- **A failure is retryable.** An `error` entry is not final; opening it again
  starts a new request and can replace it with `ready` or `missing`.
- **Missing is not an error.** A 404 is a stable `missing` entry with its own
  copy, not a retry prompt.
- **Conversation-scoped keys.** A late response cannot land on another chat,
  and switching away hides the previous chat's entries without deleting them.
- **The server's redaction is respected.** Excluded entries carry no text by
  construction in `parseTurnContext`, and withheld included items show a line
  instead of their text.
- **No write path.** The receipt never changes context state.

## Tests

- [`apps/web/src/lib/context/receipt.svelte.test.ts`](../../../../apps/web/src/lib/context/receipt.svelte.test.ts) pins lazy fetch and cache,
  the 404 missing entry, a retryable error that later becomes ready, doing
  nothing without a conversation, and a response that resolves after a
  conversation switch.
- [`apps/web/src/lib/context/context.test.ts`](../../../../apps/web/src/lib/context/context.test.ts) pins the receipt parser that
  supplies `TurnContext`, including the dropped excluded text and the required
  budget.
- There is no browser spec that asserts the receipt fields; the receipt is
  mounted by the transcript panel, and browser coverage of the surrounding
  panel is indirect.
