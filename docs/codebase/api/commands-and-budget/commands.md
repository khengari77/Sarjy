# Commands

This file covers the one authoritative entry for a finalized utterance
(`services/commands.py`) and the pure whole-utterance grammar and result contract it
uses (`domain/commands.py`). Interpretation is deterministic or an explicit refusal;
exactly one effect is handed to the authorized dispatcher or settings writer, and `None`
means the caller keeps the conversational path.

## Where it sits

- `routes/worker.py` calls `handle_finalized_utterance` for
  `POST /internal/agent/command` and passes `StoredClassifier`.
- `services/commands.py` calls `domain/commands.py` parsers and result builders,
  `services/actions.py` (`dispatch_action`, `dispatch_setting`),
  `services/call_confirmations.py` (`answer_question`, `ask_first`, `call_question_key`),
  `services/voice_exclusions.py` (`discard_pending`, `propose_restore`,
  `resolve_confirmation`, `undo_last_hide`), the voice catalog, and the injected
  `UiClassifier`.
- It writes no table itself. Indirect writes: `context_operations` (memory proposals,
  call-control questions and dispatch idempotency), `user_settings` + `setting_revisions` +
  `setting_write_requests` (settings), `conversations` (chat memory mode), and
  `session_gate`.
- It is on the path to first audio: the worker awaits it before yielding the reply.

Source: [`services/commands.py`](../../../../apps/api/app/services/commands.py),
[`services/call_confirmations.py`](../../../../apps/api/app/services/call_confirmations.py),
[`domain/commands.py`](../../../../apps/api/app/domain/commands.py).

## Walkthrough

`handle_finalized_utterance` runs these steps in order. Each can return a
`CommandResult` and end the call. Steps 0-3 live in `_answer_pending` (turns another flow owns).
Every step shares one `_TurnClassification`: the turn's single Jev request (the one turn/start started), asked for at
most once and only for texts `should_classify_early` sends to Jev anyway, so reading Jev's answer adds no request (R2).

0. `answer_question` (`services/call_confirmations.py`) answers an open call-control question.
   The exact words (`parse_call_confirmation`) decide first; when they miss ("yeah sure", "nah") and a question is
   actually open, Jev's confident `answer` decides, unless Jev also heard a different call control ("yeah, mute
   me" to "End the call?"), which supersedes the question. Without Jev the exact words are the whole fallback. A "yes" returns the
   stored action, which runs through `_run_navigation` exactly like the exact phrase (dispatch,
   fixed line, client effect); a "no" returns `CONFIRM_DECLINED`; a timed-out question returns
   `CONFIRM_EXPIRED`. With no open question it returns `None` and memory consent goes next. This
   is the precedence rule: the call question is checked before memory consent, and only one of
   the two can be pending (see below).
1. `_handle_memory_confirmation` parses a whole-utterance yes/no with
   `parse_exclusion_confirmation`; on a miss `resolve_confirmation` asks Jev's answer (`decide`) only when a change
   is pending, and drops an answer that also names a request ("yes, dark mode"). A decision is applied by `resolve_confirmation`; a
   `ContextOperationError` becomes `failed_result` with its code, any other exception
   becomes `unknown_result` with `MEMORY_DECISION_DELIVERY_UNKNOWN`.
2. `_handle_memory_mutation` first checks `memory_forget_everything_requested`, a whole-utterance
   match for erasing every memory ("forget everything about me", "delete all my memories"). A request
   that names a topic or scope ("forget everything about my trip", "forget everything I just said")
   never matches and stays on the conversational forget path. A match returns `global_retraction_refusal`, an unchanged result with
   `navigation="memory_explorer"` that opens the memory window and speaks
   `GLOBAL_RETRACTION_OPENED_SPOKEN` (#314). It then checks `memory_restore_requested` and
   `memory_undo_requested`, and runs `propose_restore` or `undo_last_hide` through
   `_run_memory_command`. A bare undo ("undo that") is decided by `_undo_means_a_memory_change`. The chat's
   record decides first: a user turn since the newest hide that was a command, or a settings write after it, means
   "that" is not the hide ("undo that" after "dark mode" returns `UNDO_NOT_A_MEMORY_CHANGE` with
   `UNDO_NOT_MEMORY_SPOKEN`, whatever Jev heard, since Jev sees only the words). Otherwise Jev's memory undo/restore
   runs it, another request Jev heard refuses it, and with no clear answer the newest hide is undone.
3. `_retire_questions` runs `discard_pending` unconditionally, so a consent proposal or
   call-control question answers only the next turn (the code comment calls this one-shot
   consent). It passes `keep_key=call_question_key(...)` for this turn: a replayed ask turn keeps
   its own question and gets it back (`replayed_question`) before Jev runs again, because a fresh
   classification (the early one evicted, another instance, Jev failing) could differ and leave an
   armed question the user never heard.
   Still inside the same step, when nothing pending answered, `_rename_chat` checks `parse_chat_rename` (#42): "rename
   this chat to Paris trip" renames the chat the user is talking in through `rename_conversation`
   (`services/titles.py`) and answers `RenameConversation` `executed` ("Done. This chat is now called Paris trip.") or
   `unchanged`; "rename this chat" with no name answers `unsupported` `CHAT_TITLE_REQUIRED` with
   `RENAME_TITLE_PROMPT`. A title is free text, which Jev cannot spell, so only this exact phrase family acts, like a
   voice name; the phrase must name the chat ("this chat", "the conversation"), so "let's call it a day" stays chat.
4. `_resolve_action` tries, in order: `parse_exact_command`, `_voice_selection`, and only
   on a full miss `_jev_ui_action`. A Jev call control comes back as `_AskFirst` and runs
   `ask_first` (the spoken question, `needs_confirmation`, no action, so no client effect); a
   Jev memory undo comes back as `_MemoryUndo` and runs `undo_last_hide` like the exact "undo".
5. `action is None` delegates to `_unsupported_result`, which asks
   `unsupported_command` for a known-but-unwired row, after Jev: a memory refusal (`_MEMORY_REFUSALS`) is skipped when
   Jev's `memory_op` forces a memory tool ("what do you remember about me" goes to recall) or Jev is sure the turn is
   not about memory ("remove the onions from that recipe" goes to the model); it stays when Jev is unsure or missing. A `MEMORY_*` detail also discards
   a pending proposal. If no row matches, the function returns `None`.
6. The action is routed by type: `SetTheme` returns a hint without a write; speed,
   captions, voice and account-scope memory mode go through `_run_setting`; chat-scope
   memory mode goes through `_run_conversation_memory_mode`; everything else goes
   through `_run_navigation`. All three end in `_describe`.
7. `_describe` converts the dispatcher payload into a `CommandResult`:
   `settings` → `command_result`; `navigation` in `{"history", "memory_explorer"}` →
   navigation result; `EndCall`/`MuteMicrophone`/`NewConversation` → spoken result; else
   `confirmed`. A non-dict payload becomes `unknown_result` with
   `ACTION_RESULT_INVALID`.

```mermaid
sequenceDiagram
    participant W as worker / actions route
    participant C as handle_finalized_utterance
    participant V as voice_exclusions
    participant D as domain.commands
    participant S as actions dispatcher
    W->>C: db, ids, revisions, text, catalog, handlers, classifier
    C->>D: parse_exclusion_confirmation
    alt yes/no
        C->>V: resolve_confirmation
        C-->>W: CommandResult
    else no
        C->>D: memory_restore_requested / memory_undo_requested
        C->>V: discard_pending
        C->>D: parse_exact_command
        C->>C: _voice_selection / _jev_ui_action
        C->>D: unsupported_command (on miss)
        C->>S: dispatch_setting or dispatch_action
        C-->>W: CommandResult or None
    end
```

## `services/commands.py`

Purpose: orchestrate interpretation and effect routing; make no provider call.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `command_request_id` | Builds a durable per-turn idempotency id `command:<sha256(turn_id)[:32]>`. | `turn_id: str` → `str` |
| `_retire_questions` | Calls `discard_pending` with this turn's `call_question_key`; returns the kept question for a replayed ask turn, else `None`. | db, ids → `CommandResult \| None` |
| `_AskFirst` | Frozen dataclass: Jev heard a call control; carries the `EndCall`/`MuteMicrophone`/`NewConversation` to ask about. | — |
| `_MemoryUndo` | Frozen dataclass: Jev heard "undo the last memory change". | — |
| `_answer_pending` | Steps 0-3: the call-question answer, memory consent, memory wording, then `_retire_questions`. | db, ids, `expected_revision`, text, catalog, handlers, `secret`, `classification`, `asked_at` → `CommandResult \| None` |
| `_question_in_play` | One read of the newest call and memory question rows: is one open here, or did this turn already answer one (a retry)? Only then do the answer paths read their rows and wait for Jev, so an ordinary turn with Jev configured reads one row more than without. | db, `owner_id`, `conversation_id`, `request_id` → `bool` |
| `_TurnClassification` | The turn's one Jev classification, memoized per call: `get` (only for `should_classify_early` texts; any error is `None`), `heard` (Jev's yes/no and the family it heard), `peek` (never starts one), `available`. | classifier, text, request id → — |
| `_undo_means_a_memory_change` | Whether a bare "undo" takes back a memory hide: Jev's undo/restore, else no when Jev heard another request, else a hide at least as new as the previous user turn. | db, `conversation_id`, `asked_at`, classification → `bool` |
| `handle_finalized_utterance` | Ordered pipeline described above; one effect at most. | keyword args: `db`, `owner_id`, `conversation_id`, `request_id`, `expected_revision`, `settings_revision`, `text`, `catalog`, `approved_voice_ids`, `handlers`, `secret`, `search`, `ui_classifier`, `wordle_enabled`, `temporary_memory_producer`, `asked_at`, `tones_enabled` (`PERSONA_ENABLED`) → `CommandResult \| None` |
| `_resolve_action` | Exact grammar first, then (tones on) the tone rows (`parse_tone_command`: a `SetTone`, or a `ToneRefusal` answered with `TONE_UNSUPPORTED`), then voice gender/name, then the Jev UI classifier only on a full miss. | `text`, `request_id`, `catalog`, `approved`, `classification`, `wordle_enabled`, `wordle_open`, `tones` → `(Action, spoken_name) \| CommandResult \| _AskFirst \| _MemoryUndo \| (None, None)` |
| `_jev_ui_action` | Rejects ineligible text and yes/no words, reads the turn's shared classification, logs the decision, maps it to an action (including the help, Memories and history panels and chat-scope memory mode), `_AskFirst` for a call control, `_MemoryUndo`, a gendered-voice result, a Wordle-open refusal, or a clarification refusal. Any exception is a miss. | classification, text, ids, catalog, approved, `wordle_enabled` → action tuple `\| CommandResult \| _AskFirst \| _MemoryUndo \| None` |
| `_log_ui_decision` | Writes one `jev_ui_decision` INFO line (compact JSON: request id, choices, probabilities, decision; never text) to `ui_decision_logger` (`sarjy.jev_ui`); a logging failure is swallowed. | fields → `None` |
| `_unsupported_result` | Recognises a known-but-unwired row after Jev: memory refusals step aside for a forced memory tool or a confident `memory_op` of none; a `MEMORY_*` detail discards a pending proposal. | `db`, ids, text, classification → `CommandResult \| None` |
| `_handle_memory_confirmation` | Applies a one-shot yes/no through `resolve_confirmation` with typed error mapping; Jev's answer (`heard`) decides when the exact words miss. | db, ids, text, `secret`, `heard` → `CommandResult \| None` |
| `_handle_memory_mutation` | Refuses a global "forget everything" with `global_retraction_refusal`, else dispatches restore or undo wording through `_run_memory_command`; a bare undo goes through `_undo_means_a_memory_change` first. | db, ids, text, `secret`, classification, `asked_at` → `CommandResult \| None` |
| `_run_memory_command` | Awaits a memory operation; `ContextOperationError` → failed with its code, else unknown with `MEMORY_COMMAND_DELIVERY_UNKNOWN`. | awaitable, `request_id` → `CommandResult` |
| `_plain_setting_request` | The settings write key for speed (`speed:<revision>:<amount>`), captions (`captions:<revision>:on\|off`) and tone (`tone:<revision>:<tone or self>`), the settings that speak the standard outcome; `None` for any other action. | action, `settings_revision` → `str \| None` |
| `_run_setting` | Calls `dispatch_setting` with typed error mapping, then `_describe`. | db, ids, `settings_revision`, action, catalog, approved, `spoken` → `CommandResult` |
| `_run_conversation_memory_mode` | Calls `dispatch_action`; when the temporary producer is on and the mode is `off`, adds `TEMPORARY_MEMORY_OFF_COPY`. | db, ids, `expected_revision`, action, handlers, flag → `CommandResult` |
| `_run_navigation` | Calls `dispatch_action` for navigation, call control, help and other handlers. | db, ids, `expected_revision`, action, catalog, handlers → `CommandResult` |
| `_http_failure` | HTTP status below 500 → `failed` (definite no-op); 500 and above → `unknown`. | `HTTPException` → `CommandResult` |
| `_rename_chat` | Renames the current chat when `parse_chat_rename` finds a rename request; `None` otherwise. A missing conversation is `failed`, any other error `unknown` (`RENAME_DELIVERY_UNKNOWN`). | db, ids, `request_id`, `text` → `CommandResult \| None` |
| `_voice_selection` | Checks a gender request first, then a named voice; returns an honest refusal for unknown or unapproved names. | text, `request_id`, catalog, approved → `(SelectApprovedVoice, name) \| CommandResult \| None` |
| `_gendered_voice` | Resolves an approved voice of the requested gender or refuses with `VOICE_GENDER_NOT_FOUND`. The approved set is `services/voices.approved_voice_ids` (the whole Aura-2 catalogue when `APPROVED_VOICE_IDS` is empty), so "a man" picks `aura-2-apollo-en`. | gender, `request_id`, catalog, approved → `(SelectApprovedVoice, name) \| CommandResult` |
| `_resolve_gendered_voice` | Requires `catalog.find_by_trait`, a non-empty approved set, and re-checks both id and gender. | catalog, gender, approved → voice `\| None` |
| `_resolve_voice` | Uses `catalog.find_by_name`; a `VoiceCatalogError` becomes not-found. | catalog, name → voice `\| None` |
| `_describe` | Maps a dispatcher payload into the final `CommandResult` shape. | `request_id`, action, raw payload, `spoken` → `CommandResult` |
| `_detail_code` | Returns `detail["code"][:100]` or `HTTP_<status>`. | `HTTPException` → `str` |

Module `__all__`: `CommandKind` (re-export), `command_request_id`,
`handle_finalized_utterance`.

## `domain/commands.py`

Purpose: pure, conservative grammar and result contracts. No I/O, no providers, no
effects. Only an exact whole utterance is a command; quoted, negated, compound or
otherwise different speech is never parsed here.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `CommandKind` | String enum: `executed`, `unchanged`, `needs_confirmation`, `unsupported`, `failed`, `unknown`. | — |
| `CommandResult` | Result contract: `request_id` (1-100), `kind`, `action` (kind string), `settings`, `navigation`, `theme`, `changed`, `spoken` (1-300), `detail` (max 100), `operation_id` (max 36). | — |
| `normalize_utterance` | Collapses whitespace, optionally folds case, strips trailing `.!?`, then loops stripping filler lead, polite lead and polite tail to a fixed point. | `text`, `fold=True` → normalised `str` |
| `_memory_mode_with_scope` | Repeatedly strips account qualifiers from either end, looks the base phrase up, and defaults scope to `chat`. | normalised text → `SetMemoryMode \| None` |
| `collapse_repetition` | Returns the repeated unit when the normalised utterance is one phrase said two or more times in a row (`help. help` → `help`); anything else is returned unchanged. | normalised text → `str` |
| `_call_control` | Strips one `_CALL_CONTROL_LEAD` ("we", "let's", "let us", "can we", "could we", optional "just") and a `_CALL_CONTROL_TAIL` ("here", "now"), and returns the row only when it is a call control. | normalised text → `Action \| None` |
| `is_call_control` | True for `EndCall`, `MuteMicrophone` and `NewConversation`. | `Action` → `bool` |
| `parse_call_confirmation` | The answer to a call-control question: the yes set (`_YES` minus "exclude it/that") → `True`, `_NO` → `False`, "yes, <call-control phrase>" → `True` only when the phrase names `asked` (any call control when `asked` is `None`), else `None`. | `text`, `asked=None` → `bool \| None` |
| `call_question_result` | `needs_confirmation`, no action, `detail` and question from `CALL_CONTROL_QUESTIONS`. | keywords → `CommandResult` |
| `call_declined_result` | `unchanged`, `CONFIRM_DECLINED`, e.g. "Okay, the call continues." | keywords → `CommandResult` |
| `call_expired_result` | `unchanged`, `CONFIRM_EXPIRED`, names the exact phrase to use instead. | keywords → `CommandResult` |
| `parse_exact_command` | Collapses an immediate whole repetition, then dictionary rows → call-control lead-ins (`_call_control`) → scoped memory mode → theme regex → captions regex → `slow down`/`speed up` → speed step regex → speed value regex (clamped). | `text` → `Action \| None` |
| `_clamp_speed` | Rounds to the 0.1 step and clamps into `SPEAKING_SPEED_MIN..SPEAKING_SPEED_MAX` (0.8-1.2). | `float` → `float` |
| `parse_voice_gender` | Matches whole-utterance gender patterns and returns `"male"` or `"female"`. | `text` → `Literal["male","female"] \| None` |
| `parse_chat_rename` | Whole-utterance rename phrases (`rename <the chat> [to X]`, `[let's] call/name/title <the chat> X`, `change <the chat's> name to X`) after the usual filler and courtesy words; keeps the user's capitalisation. Only courtesy words leave a title's end, so 'Groceries for me' keeps 'for me'. | `text` → the title, an empty string when no name was given, `None` when not a rename |
| `is_app_command` | True for a turn the application answers itself: `parse_exact_command`, `unsupported_command`, `parse_chat_rename` or a tone row (`parse_tone_command`; a tone phrase is never a fact about the user, so this holds whether tones are on or off). The memory observer and the temporary-fact pass skip these turns. | `text` → `bool` |
| `clean_chat_title` | One line of printable text, whitespace collapsed, at most `CHAT_TITLE_MAX_CHARS` (120). Shared by the command and `PUT /v1/conversations/{id}/title`. | `str` → `str` |
| `parse_voice_selection` | Matches `(use\|switch to\|...) the <name> voice` and returns the user's capitalisation of `<name>`. | `text` → `str \| None` |
| `memory_forget_everything_requested` | True only when the whole normalized utterance asks to erase every memory, with no topic or scope (`_FORGET_EVERYTHING`). | `text` → `bool` |
| `memory_restore_requested` | Regex match for restore / bring-back / undo-exclusion wording. | `text` → `bool` |
| `memory_undo_requested` | Regex match for bare undo / bring-it-back / unhide. | `text` → `bool` |
| `parse_exclusion_confirmation` | Strips punctuation and returns `True` for the yes set, `False` for the no set, else `None`. | `text` → `bool \| None` |
| `unsupported_command` | Walks the ordered known-but-unwired patterns and returns `(detail, spoken)`. | `text` → `tuple[str, str] \| None` |
| `command_result` | Builds a `CommandResult`; `settings` chooses executed/unchanged, `confirmed is False` chooses `needs_confirmation`, otherwise executed. `changed` is also true for navigation, theme and call-control actions. | keyword args → `CommandResult` |
| `unsupported_result` | `kind=unsupported` with the given spoken line and detail. | keywords → `CommandResult` |
| `failed_result` | `kind=failed` with the fixed line "I couldn't apply that. Nothing was changed." | keywords → `CommandResult` |
| `unknown_result` | `kind=unknown` with the fixed line "I'm not sure whether that was applied. Please check before trying again." | keywords → `CommandResult` |
| `_memory_mode_outcome` | Per-mode, per-scope sentence that distinguishes `unchanged`. | `SetMemoryMode`, kind → `str` |
| `spoken_outcome` | One short sentence per action kind; falls back to `"Done."`. `SetTone` shares the memory-mode branch and uses `_tone_outcome`. | `Action`, `kind` → `str` |
| `parse_tone_command` | Tones (the service asks only while `PERSONA_ENABLED` is on): a dictionary lookup of the normalized whole utterance in `_TONE_COMMANDS`, never a pattern. | `text` → `SetTone` (`tone=None` is Sarjy's own self) `\| ToneRefusal \| None` |
| `_tone_rows` | Generates `_TONE_COMMANDS` from the wheel's own words (`emotion_wheel.spoken_tone_words`, each resolved by `emotion_wheel.resolve`): every `_TONE_LEADS` ("be", "be more", "be a bit", "sound more", "try to be" …) × word × `_TONE_TAILS` ("", " with me", " again", " from now on" …), plus `_TONE_MODES` ("<word> mode", "switch to <word> mode" …), the `_TONE_SERIOUS_ROWS` ("stop joking" …) and `_TONE_DEFAULT_ROWS` ("back to normal" …). About 5,000 rows. Outer-ring words ("be honest with me", "be confident"), "be less serious" and "are you serious?" are not rows. | → `dict[str, SetTone \| ToneRefusal]` |
| `ToneRefusal` | Frozen dataclass: the refused word of a negative tone. | `word` |
| `tone_refusal_spoken` | "I can't do <word>, but I can be peaceful, joyful, interested or serious." (`emotion_wheel.OFFERED`); without a word (Jev's refusal) "I can't take on that tone, but I can be …". | word `\| None` → `str` |
| `_tone_outcome` | "Okay, <tone> from my next reply." / "I'm already <tone>."; for `None` "Back to my usual self from my next reply." / "I'm already my usual self." | `SetTone`, kind → `str` |

### Module data

`_EXACT_COMMANDS` is the whole-utterance dictionary: speed steps, caption on/off,
conversation history, memory explorer, call control (including "wrap up the call"), mute,
new conversation, help, memory mode and theme. Call controls alone also accept a "we" /
"let's" / "can we" lead-in and a trailing "here" / "now" (`_call_control`): on a real call
(1 Dec) "Can we end the call here?" reached the model, which said "we can wrap up here" and left
the call running. "goodbye", "bye", "end", "stop" and "end the conversation" are still not rows.
`CALL_CONTROL_QUESTIONS` maps each call control to its `CONFIRM_*` detail and question ("End the
call?", "Start a new chat?", "Mute your microphone? You'll need to tap to unmute.");
`CALL_CONFIRMATION_DETAILS` is the set of those details, which the worker reads. `_panel_phrasings` adds the natural panel rows to it: every
`<verb> <determiner><noun>` with the verbs `show`, `show me` and `open` for help
(`help`, `help menu`, `help panel` → `ShowHelp`), the Memories panel (`memory`,
`memories`, `memory panel`, `memories panel` → `OpenMemoryExplorer`) and the history
(`history`, `conversation history`, `chat history`, `conversations`,
`previous conversations`, `chats` → `ShowConversationHistory`), plus the bare `help menu`,
`my memories` and `memory panel`. They are still whole rows: "what is the memory
panel?" is conversation. `_REPEAT_SEPARATORS` splits copies for `collapse_repetition`.
`_CAPTIONS_SETTING` also accepts `transcript` as a synonym (`show the transcript`,
`transcript off`); a bare "transcript" is not a command. `_UNSUPPORTED_COMMANDS` is an ordered tuple of
`(compiled pattern, detail, spoken)` rows for memory search, memory mutation, unscoped
memory clearing and response-length preferences. The regexes are `_THEME_SETTING`,
`_SPEED_STEP`, `_CAPTIONS_SETTING`, `_SPEED_SETTING`, `_VOICE_SELECTION`,
`_MEMORY_RESTORE`, `_MEMORY_UNDO` and `_CLAUSE_BREAK` (with `_FORGET_IDIOM_TARGETS`, unused since the old
forget parser was deleted, kept as code first on main after 23 Nov); the small lookup tables are `_THEME_NAMES`,
`_MEMORY_MODE_ACCOUNT_QUALIFIERS`, `_GENDER_WORDS`, `_YES` and `_NO`. Copy is held in
`TEMPORARY_MEMORY_OFF_COPY`, `_NAVIGATION_OUTCOMES` and `_HELP_OUTCOMES`; the memory help
sentence ends "To clear every memory, open the memory explorer."

## `services/call_confirmations.py`

Purpose: the pending question a Jev-routed call control waits on. An exact phrase acts at
once; a Jev-heard end call / new chat / mute asks first (owner decision, 1 Dec) and acts only on
the very next "yes".

- **State**: one `context_operations` row, `command_type = CALL_CONTROL_PROPOSAL`
  (`"call_control_proposal"`), `outcome` `proposed` → `applied` / `declined` / `expired` /
  `superseded`. The payload holds the action kind, `expires_at`, the spoken `question`, `asked_at`
  (the ask turn's stored time, passed by `/internal/agent/command`), and once
  answered `answered_by` (the answering request id) and `response`. It is in the database, so a
  worker restart loses nothing.
- **TTL**: `CONFIRM_TTL_SECONDS = 30`. A "yes" after that speaks `CONFIRM_EXPIRED` and runs nothing.
- **Next turn only**: a "yes" counts only when at most one user turn (the answer itself) was
  stored after the ask turn (`_next_user_turn`; `asked_at`, or the row's own time when absent). A
  slow Jev can store the question after the user already moved on; counting from the ask turn
  keeps that unheard question from answering a later "yes". Also, a turn that reached `turn/start` but never
  `/command` (a Wordle guess the worker records and answers itself) still moves past the
  question. A client-owned exact Wordle command never reaches `turn/start` and stores no turn, so
  only the TTL bounds that case.
- **Retiring**: any other utterance retires the question inside `discard_pending`'s single
  supersede statement (`ONE_SHOT_TYPES`), so an ordinary turn costs no extra statement; only a
  yes/no utterance reads this table.
- **One pending kind**: recording a memory proposal supersedes the question, and the question is
  recorded only after the turn discarded any memory proposal. The answer is still checked before
  memory consent, so a "yes" can never reach a memory proposal while a call question is open.
- **Idempotency**: the question's key is `call_question_key(owner, conversation, request_id)`; a
  replayed ask turn gets the stored question back from `discard_pending(keep_key=...)` (the same
  `SELECT`) before Jev runs, and the question stays armed. A replay after the question was
  dropped finds nothing pending and runs normally. A replayed "yes" finds its `answered_by` row and gets the action back, and the dispatch
  itself replays by request id, so nothing runs twice.

| Symbol | Behaviour | Inputs → outputs |
|---|---|---|
| `call_question_key` | `call:<sha256(owner, conversation, request_id)>`, at most 100 characters. | ids → `str` |
| `ask_first` | Replays an existing question for this request id, else records the pending row (with `asked_at`) and returns `call_question_result`. | db, ids, action, `asked_at` → `CommandResult` |
| `answer_question` | `None` unless the text is an exact yes/no or a Jev answer (`heard`) is available. Reads the five newest answerable rows: an `answered_by` match replays (the action for `applied`, the stored result otherwise); with no pending row → `None`. A mismatched "yes, <other control>" or a question a later turn moved past is superseded → `None`. With no exact word, Jev's confident yes/no decides, awaited only now that a question is open. "No" → declined; expired → expired; "yes" claims the row (`applied`) and returns the action, or `None` if a concurrent answer claimed it first. | db, ids, text → `CommandResult \| Action \| None` |
| `replayed_question` | The `question` stored in a still-pending row's payload, as a `CommandResult`. | payload → `CommandResult \| None` |
| `_next_user_turn` | Counts user turns stored after the ask turn (`asked_at`, else the row's time); true when at most one. | db, row → `bool` |
| `_finish` | Conditional `UPDATE ... WHERE outcome = 'proposed'` with `answered_by` and the response, then commit; true when this call won. | db, row, outcome, request id, response → `bool` |
| `_response` | Reads a stored `CommandResult` from the payload (`response` or `question`). | row, field → `CommandResult \| None` |
| `_stored_action` | The call-control action named by the payload. | row → `Action \| None` |

## Invariants and gotchas

- `None` is the only "not a command" answer; the caller must then keep the guarded
  conversational path. One call never applies more than one effect.
- A pending consent decision owns the utterance; `discard_pending` runs after the
  consent/mutation checks so a proposal answers only the very next turn.
- Theme is never persisted server-side: `SetTheme` returns a hint only, and the client's
  theme session owns storage and resolution.
- Speed, captions, voice and account-scope memory mode use `dispatch_setting`, the single
  owner-scoped writer. Chat-scope memory mode uses `dispatch_action` with the caller's
  per-turn `request_id`.
- Setting request ids embed the settings revision and the value:
  `speed:{rev}:{amount}`, `captions:{rev}:on|off`, `memory_mode:{rev}:{mode}`,
  `voice:{rev}:{id|default}`. A retry at the same revision replays instead of rewriting.
- A Jev decision never applies a call control: it asks first, and the question result has no
  `action` and is not `executed`, so the web runs no client effect for it.
- `_jev_ui_action` is a miss (`None`) for ineligible text, a yes/no consent word, a
  classifier exception, or a classification with no decision.
- `WORDLE_OPEN` is returned as an `UNSUPPORTED` result with `detail="WORDLE_OPEN"`; the
  worker intercepts it and runs the real play.
- Error mapping differs by path: memory uses `MEMORY_DECISION_DELIVERY_UNKNOWN` and
  `MEMORY_COMMAND_DELIVERY_UNKNOWN`; the settings path and chat-scope memory mode use
  `SETTING_DELIVERY_UNKNOWN`; navigation uses `ACTION_DELIVERY_UNKNOWN`. A non-dict
  payload becomes `ACTION_RESULT_INVALID`.
- `search: MemorySearcher | None` is accepted and never used in this module; no caller
  in the repository passes it. Treat it as a dead seam.
- `secret` is used only by the memory-exclusion paths.
- `normalize_utterance` strips only wrappers around the whole utterance, so quoting or
  negation around a command still prevents a match.
- Speed values off the 0.1 step are rounded, and out-of-range values are clamped rather
  than refused. A phrasing that matches no pattern returns `None`.
- `_CLAUSE_BREAK` is deny-by-default: an unrecognised sentence boundary fails closed
  rather than hiding a memory the user said to keep.
- `__all__` omits `parse_voice_gender` and `memory_undo_requested`, although other modules
  import them directly; `__all__` only affects `import *`.

## Tests

- `tests/test_command_phrasing.py` — theme, speed, caption and gender phrasings, near
  misses, the normaliser, memory phrasing and keep clauses.
- `tests/test_voice_ui_commands.py` — one action per phrase, no partial application,
  unchanged-speed honesty, compound fall-through.
- `tests/test_finalized_commands.py` — seam end-to-end: navigation, voice, GUI
  convergence, settings writer, chat vs account memory mode, unapproved voice refusal,
  duplicate navigation idempotency, unwired rows, worker replay and owning-session
  check, call-control/help rows, Wordle-enabled call commands.
- `tests/test_worker_commands.py`, `tests/test_worker_command_followups.py` — retry once,
  fall-through, lost publication resync, pending consent owns the utterance.
- `tests/test_command_statements.py` — joined read and pending-proposal supersession.
- `tests/test_call_confirmations.py` — call-control lead-ins and near misses, confirmation words,
  ask → yes runs / any other reply drops / no / timeout / next turn only / replays / no collision
  with memory consent, through `/command` and the transcript adapter.
- `tests/test_memory_mode_chat.py` — chat memory mode through `/command`.
- `tests/test_actions.py::test_nonexact_commands_do_not_parse`,
  `::test_quoted_negated_and_compound_commands_never_parse` — the whole-utterance rule.
