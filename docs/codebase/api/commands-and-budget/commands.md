# Commands

This file covers the one authoritative entry for a finalized utterance
(`services/commands.py`) and the pure whole-utterance grammar and result contract it
uses (`domain/commands.py`). Interpretation is deterministic or an explicit refusal;
exactly one effect is handed to the authorized dispatcher or settings writer, and `None`
means the caller keeps the conversational path.

## Where it sits

- `routes/worker.py` calls `handle_finalized_utterance` for
  `POST /internal/agent/command` and passes `StoredClassifier`.
- `routes/actions.py` calls the same function for `POST /v1/actions`.
- `services/commands.py` calls `domain/commands.py` parsers and result builders,
  `services/actions.py` (`dispatch_action`, `dispatch_setting`),
  `services/voice_exclusions.py` (`discard_pending`, `propose_restore`,
  `resolve_confirmation`, `undo_last_hide`), the voice catalog, and the injected
  `UiClassifier`.
- It writes no table itself. Indirect writes: `context_operations` (memory proposals and
  dispatch idempotency), `user_settings` + `setting_revisions` +
  `setting_write_requests` (settings), `conversations` (chat memory mode), and
  `session_gate`.
- It is on the path to first audio: the worker awaits it before yielding the reply.

Source: [`services/commands.py`](../../../../apps/api/app/services/commands.py),
[`domain/commands.py`](../../../../apps/api/app/domain/commands.py).

## Walkthrough

`handle_finalized_utterance` runs these steps in order. Each can return a
`CommandResult` and end the call.

1. `_handle_memory_confirmation` parses a whole-utterance yes/no with
   `parse_exclusion_confirmation`. A decision is applied by `resolve_confirmation`; a
   `ContextOperationError` becomes `failed_result` with its code, any other exception
   becomes `unknown_result` with `MEMORY_DECISION_DELIVERY_UNKNOWN`.
2. `_handle_memory_mutation` first checks `memory_forget_everything_requested`, a whole-utterance
   match for erasing every memory ("forget everything about me", "delete all my memories"). A request
   that names a topic or scope ("forget everything about my trip", "forget everything I just said")
   never matches and stays on the conversational forget path. A match returns `global_retraction_refusal`, an unchanged result with
   `navigation="memory_explorer"` that opens the memory window and speaks
   `GLOBAL_RETRACTION_OPENED_SPOKEN` (#314). It then checks `memory_restore_requested` and
   `memory_undo_requested`, and runs `propose_restore` or `undo_last_hide` through
   `_run_memory_command`.
3. `discard_pending` runs unconditionally, so a consent proposal answers only the next
   turn (the code comment calls this one-shot consent).
4. `_resolve_action` tries, in order: `parse_exact_command`, `_voice_selection`, and only
   on a full miss `_jev_ui_action`.
5. `action is None` delegates to `_unsupported_result`, which asks
   `unsupported_command` for a known-but-unwired row. A `MEMORY_*` detail also discards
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
| `handle_finalized_utterance` | Ordered pipeline described above; one effect at most. | keyword args: `db`, `owner_id`, `conversation_id`, `request_id`, `expected_revision`, `settings_revision`, `text`, `catalog`, `approved_voice_ids`, `handlers`, `secret`, `search`, `ui_classifier`, `wordle_enabled`, `temporary_memory_producer` → `CommandResult \| None` |
| `_resolve_action` | Exact grammar first, then voice gender/name, then the Jev UI classifier only on a full miss. | `text`, `request_id`, `catalog`, `approved`, `ui_classifier`, `wordle_enabled` → `(Action, spoken_name) \| CommandResult \| (None, None)` |
| `_jev_ui_action` | Rejects ineligible text and yes/no words, calls `classify`, logs the decision, maps it to an action (including the help, Memories and history panels), a gendered-voice result, a Wordle-open refusal, or a clarification refusal. Any exception is a miss. | classifier, text, ids, catalog, approved, `wordle_enabled` → action tuple `\| CommandResult \| None` |
| `_log_ui_decision` | Writes one `jev_ui_decision` INFO line (compact JSON: request id, choices, probabilities, decision; never text) to `ui_decision_logger` (`sarjy.jev_ui`); a logging failure is swallowed. | fields → `None` |
| `_unsupported_result` | Recognises a known-but-unwired row; a `MEMORY_*` detail discards a pending proposal. | `db`, ids, text → `CommandResult \| None` |
| `_handle_memory_confirmation` | Applies a one-shot yes/no through `resolve_confirmation` with typed error mapping. | db, ids, text, `secret` → `CommandResult \| None` |
| `_handle_memory_mutation` | Refuses a global "forget everything" with `global_retraction_refusal`, else dispatches restore or undo wording through `_run_memory_command`. | db, ids, text, `secret` → `CommandResult \| None` |
| `_run_memory_command` | Awaits a memory operation; `ContextOperationError` → failed with its code, else unknown with `MEMORY_COMMAND_DELIVERY_UNKNOWN`. | awaitable, `request_id` → `CommandResult` |
| `_tone_command` | Only while `enabled` (the caller passes `PERSONA_ENABLED` as `tones_enabled`): `parse_tone_request`; a refused word → `unsupported_result` with `TONE_UNSUPPORTED` and `tone_refusal_spoken`; a `SetTone` → `_run_setting` with request id `tone:<revision>:<tone or self>`. Runs after the memory paths and before `_resolve_action`, so with the persona off every phrase behaves as before. | db, `enabled`, ids, `settings_revision`, text, catalog, approved → `CommandResult \| None` |
| `_run_setting` | Calls `dispatch_setting` with typed error mapping, then `_describe`. | db, ids, `settings_revision`, action, catalog, approved, `spoken` → `CommandResult` |
| `_run_conversation_memory_mode` | Calls `dispatch_action`; when the temporary producer is on and the mode is `off`, adds `TEMPORARY_MEMORY_OFF_COPY`. | db, ids, `expected_revision`, action, handlers, flag → `CommandResult` |
| `_run_navigation` | Calls `dispatch_action` for navigation, call control, help and other handlers. | db, ids, `expected_revision`, action, catalog, handlers → `CommandResult` |
| `_http_failure` | HTTP status below 500 → `failed` (definite no-op); 500 and above → `unknown`. | `HTTPException` → `CommandResult` |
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
| `parse_exact_command` | Collapses an immediate whole repetition, then dictionary rows → scoped memory mode → theme regex → captions regex → `slow down`/`speed up` → speed step regex → speed value regex (clamped). | `text` → `Action \| None` |
| `_clamp_speed` | Rounds to the 0.1 step and clamps into `SPEAKING_SPEED_MIN..SPEAKING_SPEED_MAX` (0.8-1.2). | `float` → `float` |
| `parse_voice_gender` | Matches whole-utterance gender patterns and returns `"male"` or `"female"`. | `text` → `Literal["male","female"] \| None` |
| `parse_voice_selection` | Matches `(use\|switch to\|...) the <name> voice` and returns the user's capitalisation of `<name>`. | `text` → `str \| None` |
| `parse_memory_exclusion_target` | Parses a simple `forget/exclude <target>`; rejects empty, referential/idiom targets, clause breaks, compounds and global scope. | `text` → `str \| None` |
| `memory_request_is_global` | True only for forget/exclude/delete/remove plus a global marker. | `text` → `bool` |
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
| `parse_tone_request` | Tones (persona on only): whole-utterance `_TONE_REQUEST` ("be / sound / act / get / talk / speak (a bit) (more) <word> (again, with me, from now on, today)"), `_TONE_MODE` ("<word> mode"), `_TONE_SERIOUS` ("stop joking", "no jokes" …) and `_TONE_DEFAULT` ("back to normal" …). The word goes through `emotion_wheel.resolve`, so only tone names and a few clear aliases count. "be less serious", "are you serious?", "my boss is too critical", "be honest with me" and "be open with me" never match. Not part of `parse_exact_command`. | `text` → `SetTone` (`tone=None` is Sarjy's own self) `\| str` (the refused word) `\| None` |
| `tone_refusal_spoken` | "I can't do <word>, but I can be peaceful, joyful, interested or serious." (`emotion_wheel.OFFERED`). | word → `str` |
| `_tone_outcome` | "Okay, <tone> from my next reply." / "I'm already <tone>."; for `None` "Back to my usual self from my next reply." / "I'm already my usual self." | `SetTone`, kind → `str` |

### Module data

`_EXACT_COMMANDS` is the whole-utterance dictionary: speed steps, caption on/off,
conversation history, memory explorer, call control, mute, new conversation, help,
memory mode and theme. `_panel_phrasings` adds the natural panel rows to it: every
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
`_MEMORY_EXCLUDE`, `_MEMORY_GLOBAL`, `_MEMORY_COMPOUND`, `_MEMORY_RESTORE`,
`_MEMORY_UNDO` and `_CLAUSE_BREAK`; the small lookup tables are `_THEME_NAMES`,
`_MEMORY_MODE_ACCOUNT_QUALIFIERS`, `_GENDER_WORDS`, `_YES` and `_NO`. Copy is held in
`TEMPORARY_MEMORY_OFF_COPY`, `_NAVIGATION_OUTCOMES` and `_HELP_OUTCOMES`; the memory help
sentence ends "To clear every memory, open the memory explorer."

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
- `tests/test_memory_mode_chat.py` — chat memory mode through `/command`.
- `tests/test_actions.py::test_nonexact_commands_do_not_parse`,
  `::test_quoted_negated_and_compound_commands_never_parse` — the whole-utterance rule.
