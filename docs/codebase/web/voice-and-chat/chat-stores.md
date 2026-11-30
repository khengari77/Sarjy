# Chat stores, copy and timers

The non-component chat modules: the REST client for conversations, settings,
voice sessions, intro marking, memory changes and undo (`session.ts`); the
UI-only voice status used by the settings panel (`voice-state.ts`); every
user-facing string in both languages (`words.ts`); the pending-intent type
(`intent.ts`); the debounced screen-reader announcement
(`announcement.svelte.ts`); and the toast timer rules
(`changeToastTiming.ts`). None of them owns call state.

Files covered in this doc:

- `../../../../apps/web/src/lib/chat/session.ts`
- `../../../../apps/web/src/lib/chat/voice-state.ts`
- `../../../../apps/web/src/lib/chat/words.ts`
- `../../../../apps/web/src/lib/chat/intent.ts`
- `../../../../apps/web/src/lib/chat/announcement.svelte.ts`
- `../../../../apps/web/src/lib/chat/changeToastTiming.ts`

## chat/session.ts

### Purpose

Every REST call the browser makes for conversations, settings, voice sessions,
intro marking, memory changes and undo. It is a set of thin `fetch` wrappers
through `api.request` with no state of its own.

### Where it sits

`voice/sessionAttempt.ts` calls `startVoiceSession` and `markIntroComplete`;
`voice/sessionRelease.ts` calls `endVoiceSession`; `voice/conversations.ts`
calls `createConversation`, `deleteConversation` and `fetchConversation`;
`voice/catalog.ts` calls `fetchSettings`, `mergeVoices` and
`saveVoiceSelection`; the command and settings flows call the caption, memory,
speed and undo helpers.

### Walkthrough

`mergeVoices(current, incoming)` concatenates and de-duplicates by `id` through
a `Map`, so the last occurrence wins while each id keeps its first position.
`createConversation()` POSTs `conversations` with an empty body and returns the
created chat. `deleteConversation(id)` DELETEs with `emptyBody: null`; a
`HTTP_404` or `CONVERSATION_NOT_FOUND` is success, a `HTTP_409` or
`CONVERSATION_ACTIVE` throws `CONVERSATION_ACTIVE`, and anything else throws
`CONVERSATION_DELETE_FAILED`. `fetchConversation(id)` fetches turns and tool
calls in parallel. `fetchSettings()` GETs the authoritative settings.

`startVoiceSession(conversationId, language, browserGreeting = false)` posts
`{conversation_id, language, response_preference: 'automatic', intro_delivery:
browserGreeting ? 'browser' : 'worker'}` and returns the `SessionConfig`.
`markIntroComplete(sessionId)` posts `intro-complete` with `emptyBody: null`;
it is idempotent and a failure only means the intro replays.
`saveVoiceSelection(voiceId, expectedRevision)` posts a `SelectApprovedVoice`
action with request id `voice:<revision>:<voiceId|default>` and returns the
settings from the response. `saveCaptionSelection`, `saveMemoryMode` and
`saveSpeakingSpeed` post `SetCaptionsVisible`, `SetMemoryMode` and
`SetSpeakingSpeed` with request ids `captions:<rev>:<on|off>`,
`memory:<rev>:<mode>` and `speed:<rev>:<speed.toFixed(1)>`.
`undoChange(id)` posts `changes/<id>/undo` and treats a 204 body as
`{changed: true}` through `emptyBody`. `endVoiceSession(session)` posts
`voice/sessions/<id>/end`; a null session is a no-op.

### Invariants and gotchas

- "Never send a voice id here: the server owns resolution (saved -> default) and
  the saved voice's language. An explicit per-call override needs a distinct
  user intent and must not be inferred from whatever the picker happens to show."
  (comment in `startVoiceSession`). `connection.test.ts` pins "starts a call
  without resending the saved voice".
- Request ids are stable per intent, so a lost response replays the committed
  outcome instead of returning a revision conflict.
- `emptyBody` is how a 2xx with no body returns a value instead of
  `API_RESPONSE_INVALID`.
- An empty voice id is the explicit clear that restores the server default.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `ToolCall` | Tool-call row. | — | `id`, `name`, `result`. |
| `mergeVoices(current, incoming)` | De-duplicate two catalogs by id. | lists -> list | Last value wins, first position kept. |
| `createConversation()` | Create a chat. | — -> `Promise<Conversation>` | POST `conversations` with `{}`. |
| `deleteConversation(id)` | Delete one chat. | id -> `Promise<void>` | Missing is success; active throws `CONVERSATION_ACTIVE`. |
| `fetchConversation(id)` | Fetch turns and tool calls. | id -> `Promise<{turns, toolCalls}>` | Two GETs in parallel. |
| `fetchSettings()` | Authoritative settings. | — -> `Promise<UserSettings>` | GET `settings`. |
| `startVoiceSession(conversationId, language, browserGreeting?)` | Admit a session. | id, language, boolean -> `Promise<SessionConfig>` | Never sends a voice id; chooses browser or worker intro delivery. |
| `markIntroComplete(sessionId)` | Mark the full intro seen. | id -> `Promise<void>` | Idempotent; a failure only replays the clip. |
| `saveVoiceSelection(voiceId, expectedRevision)` | Persist the picker choice. | id, revision -> `Promise<UserSettings>` | Request id `voice:<rev>:<id|default>`. |
| `saveCaptionSelection(visible, expectedRevision)` | Persist captions visibility. | boolean, revision -> `Promise<SettingsActionResult>` | Request id `captions:<rev>:<on|off>`. |
| `saveMemoryMode(mode, expectedRevision)` | Persist the memory mode. | mode, revision -> `Promise<SettingsActionResult>` | Request id `memory:<rev>:<mode>`. |
| `saveSpeakingSpeed(speed, expectedRevision)` | Persist the speed. | speed, revision -> `Promise<SettingsActionResult>` | Request id `speed:<rev>:<speed>`. |
| `ChangeUndoResult` | Undo response. | — | `id`, `kind`, `label`, `undoable`, `memory_id`, `changed`. |
| `undoChange(id)` | Undo one memory change. | id -> `Promise<ChangeUndoResult>` | 204 becomes `{changed: true}`. |
| `endVoiceSession(session)` | Release an admitted session. | session or null -> `Promise<void>` | Null is a no-op. |

## chat/voice-state.ts

### Purpose

UI-only voice status for the settings panel. It never fabricates a worker
acknowledgement.

### Where it sits

Used by `VoiceSettings.svelte` and by `+page.svelte` for
`selectedVoiceOption`.

### Walkthrough

`selectedVoiceOption(voices, voiceId)` returns the matching catalog option, else
a synthetic `{id: voiceId, name: voiceId, languages: []}` when the id is
non-empty, else null. `voiceStatus({selected, session, confirmed, live})`
returns `confirmed-active` for a live call with a confirmed voice,
`selected-for-call` for a live call with a session voice, `selected-next-call`
for a selection, and `default-next-call` otherwise. `voiceStatusText` renders a
bilingual sentence per status; the "for this call" status names the session
voice, the other statuses name the selection.

### Invariants and gotchas

- "Active is reserved for a confirmed worker voice" (module comment).
- The browser has no worker-ACK path. `confirmedVoice` is a seam that the page
  leaves null, so a live call reports the session voice with a static statement
  of which voice it uses (`selected-for-call`), and `confirmed-active` is not
  reached from the page.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `VoiceStatus` | Status union. | — | Default, selected-next, selected-for-call, confirmed-active. |
| `VoiceStatusInput` | Status inputs. | — | `selected`, `session`, `confirmed`, `live`. |
| `selectedVoiceOption(voices, voiceId)` | Find or synthesise an option. | list, id -> `VoiceOption \| null` | Empty id is null. |
| `voiceStatus(input)` | Compute the status. | input -> `VoiceStatus` | Confirmed requires live; session requires live. |
| `voiceStatusText(input, arabic)` | Bilingual sentence. | input, boolean -> `string` | Uses the session voice only for the live status. |

## chat/words.ts

### Purpose

All user-facing voice and chat copy in English and Arabic.

### Where it sits

Used by `VoiceStage`, `CallControls`, `ChangeToast`, `VoiceSettings` and
`+page.svelte` through `wordsFor(arabic)`.

### Walkthrough

`Words` names every string. `wordsFor(arabic)` spreads the chosen table and adds
`audioBlocked` from `friendlyVoiceError('AUDIO_PLAYBACK_BLOCKED', arabic)`, so
the blocked-audio copy has one source of truth. The `BaseWords` type is `Words`
without `audioBlocked`.

### Invariants and gotchas

- Both tables are complete; the page decides whether the language switch is
  offered.
- Adding a string means adding it to the type, both tables and every consumer.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `Words` | The copy shape. | — | Every user-facing string including `listError` and `listRetrying`. |
| `wordsFor(arabic)` | Pick the language table. | boolean -> `Words` | Adds `audioBlocked` from the friendly-error table. |

## chat/intent.ts

### Purpose

The type of the "end the call first?" intent held by the stage dialog.

### Where it sits

`voice/selection.ts` sets it, `+page.svelte` stores it and `VoiceStage.svelte`
renders the dialog.

### Walkthrough

`PendingIntent` is `{type: 'switch', id}` or `{type: 'create'}` or null.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `PendingIntent` | Dialog intent. | — | Null means no dialog. |

## chat/announcement.svelte.ts

### Purpose

A debounced screen-reader announcement of the voice status line.

### Where it sits

`+page.svelte` creates it with a reader for the presentation label and renders
`announcement.message` in an `aria-live` paragraph.

### Walkthrough

`createAnnouncement(readLabel, delay = 300)` is a Svelte 5 rune module: it keeps
a `$state` message and the last announced label, and an `$effect` watches
`readLabel()`. A label equal to the last one is ignored; otherwise a timer fires
after `delay` to set `last` and `message`, and the effect cleanup clears the
timer on a new label or unmount. It returns a getter for `message`.

### Invariants and gotchas

- "Each distinct label is announced once, after a short delay, so fast status
  churn (thinking → speaking) does not spam the screen reader." (module
  comment).
- The page's visible status line itself is not a live region; this is the only
  announcement path.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `createAnnouncement` | Build the debounced announcement. | reader, delay -> `{message}` | Repeated labels are not re-announced; timer cleared on change. |

## chat/changeToastTiming.ts

### Purpose

The timer rules for the auto-saved-memory change toast, kept out of the
component so they can be tested.

### Where it sits

Used by `ChangeToast.svelte`.

### Walkthrough

`createChangeToastTiming(handlers)` keeps a dismiss timer, a status timer and
the current change id. `syncChange(id)` records whether the id is new, clears
the dismiss timer, and returns for a null id. A new change also clears any
"Undone." status. It then arms an 8-second dismiss timer; when it fires it
checks `handlers.isUndoing()` and `handlers.hasError()` and skips the dismiss in
either case. `syncStatus(status)` clears and, for a non-empty status, re-arms a
3-second timer that calls `handlers.clearStatus`. `destroy()` clears both
timers.

### Invariants and gotchas

- "Never erase an in-flight undo or a just-displayed failure." (code comment).
- A new change replaces the old toast, including a still-visible "Undone."
  status.

### Symbol table

| symbol | what it does | inputs -> outputs | invariants, errors, side effects |
| --- | --- | --- | --- |
| `CHANGE_TOAST_MS` | Default dismiss delay. | — (`8000`) | Skipped while undoing or showing an error. |
| `CHANGE_STATUS_MS` | Status clear delay. | — (`3000`) | — |
| `ChangeToastTimingHandlers` | Session readers and actions. | — | `isUndoing`, `hasError`, `dismiss`, `clearStatus`. |
| `createChangeToastTiming(handlers)` | Build the timers. | handlers -> `{syncChange, syncStatus, destroy}` | One timer per concern; destroy clears both. |

## Tests

- `../../../../apps/web/src/lib/chat/session.test.ts` — request bodies,
  request ids, delete and undo semantics.
- `../../../../apps/web/src/lib/chat/voice-state.test.ts` — status selection and
  text.
- `../../../../apps/web/src/lib/chat/words.test.ts` — table completeness.
- `../../../../apps/web/src/lib/chat/changeToastTiming.test.ts` — dismiss,
  status and guard rules.
- `../../../../apps/web/test/chat.spec.ts` — call payload and picker.
- `../../../../apps/web/test/call-state.spec.ts` — announcement live region.
- `../../../../apps/web/test/memory-control.spec.ts` — toast in context.
- `../../../../apps/web/test/english-first.spec.ts` — copy smoke.
- `../../../../apps/web/test/voice-command-parity.spec.ts` — finalised commands
  only.
