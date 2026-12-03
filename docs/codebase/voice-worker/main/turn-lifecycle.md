# Turn lifecycle

This file follows one user turn in the order the code runs it: the final transcript segment, the
LiveKit turn hook, the frozen snapshot from `/turn/start`, the command lookup, the reply branch,
and the persistence of the spoken answer plus its metrics. The preemptive early-turn machinery is
here too, because it decides which turn owns the reply before `llm_node` produces anything. The
model and TTS internals are in [`reply-pipeline.md`](reply-pipeline.md); commands, memory and
Wordle details are in [`tools-memory-and-commands.md`](tools-memory-and-commands.md).

Source: [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py).

## Sequence

```mermaid
sequenceDiagram
    autonumber
    participant LK as LiveKit session
    participant A as SarjyAgent
    participant API as Internal API
    participant P as Provider
    participant T as TTS
    participant UI as Web client

    LK->>A: user_input_transcribed (final)
    A->>A: note_transcript → recent_finals
    LK->>A: on_user_turn_completed(turn_ctx, message)
    A->>A: clear recent_finals; adopt or retire an early turn
    alt message is an exact client command
        A->>A: suppressed.add(message.id); return
    else conversational turn
        A->>API: POST /internal/agent/turn/start (once)
        API-->>A: turn_id, context, memory_proposal
        A->>A: compile state, resolve/arm memory consent
        LK->>A: llm_node(chat_ctx, tools, settings)
        A->>A: _serve → compile (cached)
        A->>A: _wordle_reply_text; _start_reply_early
        A->>API: POST /internal/agent/command (once)
        API-->>A: command, memory_op
        alt command turn
            A->>A: _command_speech
            A->>UI: sarjy.command (except WORDLE_OPEN)
            A->>T: deterministic spoken line (speech_budget.take first)
            T-->>LK: audio frames and transcript
        else no command
            A->>A: _reply chooses a fixed line, a question or the model
            opt model branch
                A->>P: stream primary attempt (reservation dispatched, not awaited)
                P-->>A: text / tool / usage events
            end
            A->>T: reply text (speech_budget.take first)
            T-->>LK: audio frames and transcript
        end
        A->>API: POST /internal/agent/turn/finalize
        A->>API: POST /internal/agent/turn/metrics
    end
```

## Stage 0: final transcript

`note_transcript` is bound to the session's `user_input_transcribed` event. When preemptive
generation is enabled and the event `is_final`, it appends the transcript to `recent_finals`
(`RecentFinals` keeps the last four normalized segments). It writes a debug line and nothing else.
This is the only signal that separates spoken input from typed input before the turn hook:
`RecentFinals.covers(text)` answers whether a message ends with the newest final segment, and
`llm_node` uses that to decide whether an unseen message can be an early reply.

## Stage 1: the turn hook

`on_user_turn_completed(turn_ctx, new_message)` is the LiveKit hook that runs when the SDK has
decided the user finished speaking. In order:

1. Record `started = time.perf_counter()` and, when preemptive, a debug line.
2. `recent_finals.clear()`: the segments before this hook belong to earlier turns.
3. If `self.preempt` exists, try `_adopt_preempt(text)`. Adoption returns `True` when the early
   turn opened from the same transcript and is still current; the hook then restarts that turn's
   reassurance clock at its own start (`reassurance.begin`) and returns, because the early reply
   already opened the turn. Otherwise it calls `_cancel_preemption()` so
   the SDK abandons its own early reply, retires the entry, and continues.
4. If `is_command(text)` accepts the utterance, add the message id to `suppressed` and return. No
   `/turn/start`, no reservation, no command lookup and no model call run for this message. The
   web client answers exact Wordle commands itself through `sarjy.say`.
5. Stash the hook start in `turn_anchor_pending[new_message.id]`, await `compile(new_message)`,
   and always pop the pending anchor in `finally`. `compile` binds the anchor to the API-assigned
   turn id.
6. `reassurance.begin(turn_id, started)` starts the slow-reply clock from the hook, not from the
   model call.

Errors from `compile` propagate out of the hook; this module adds no fallback reply for a turn whose
snapshot could not be obtained.

### Usage refusal

When turn start is refused with 429 `USAGE_LIMIT_REACHED`, `on_user_turn_completed`
catches `UsageLimitReached`, calls `_refuse_for_usage` and returns. No turn is recorded.
`llm_node` then pops the line from `usage_refusals` and yields it as the only chunk, so the
fixed notice is spoken with no model call. `turn_usage` and `usage_refusals` are per-call
maps created in `SarjyAgent.__init__`; `_record_usage` fills `turn_usage` from each model
call and `_send_turn_metrics` uploads it as `usage_calls`.

## Stage 2: `compile`

`compile(message, live=None)` obtains the frozen snapshot once per message id and moves all
per-turn state to that turn. It is called twice on a normal turn (hook and `_serve`); the
`prepared` map prevents a second POST, though the second call still re-applies turn state.

1. `loop_lag.take()` resets the event-loop lag window here rather than at the end of the previous
   reply. Because the model node calls `compile` again for the same message, the window the model
   request is measured against starts at that second compile.
2. If `message.id` is not in `prepared`: record `started`, call `_post_turn_start`, store
   `response.json()` in `prepared[message.id]`, read `turn_id`, bind the pending hook anchor with
   `_bind_turn_anchor`, create the empty `turn_stages[turn_id]`, and record the `/turn/start`
   timings (`turn_start_ms`, the two `t_turn_start_*` offsets, the server and DB headers, and the
   traced API phases).
3. If a `live` callback is supplied and returns false, return `None` before touching the live
   turn's state. This is how an early turn retired during its own compile is prevented from moving
   `current_turn`, memory state or `current_text`. The snapshot it already fetched stays in
   `prepared` so a later finalize can close the turn.
4. Read the prepared result. Save `previous_turn`, set `current_turn` to the API turn id, and when
   the turn actually changed call `reassurance.finish(previous_turn)`. The comment explains the
   filler phrase stays until that turn's playout is persisted, so a fast next turn must not lose
   it.
5. Set `current_text`, await `_publish_resync()` (at most one UI resync per turn boundary), and
   apply the snapshot's saved voice and speaking speed with `_apply_voice_settings()`.
6. Memory consent, once per message id (`message.id != self.memory_message`), in `_decide_memory`:
   - Set `memory_message` and clear `memory_outcome`.
   - If a proposal is armed and its `_proposal_key` differs from `memory_prompted_key`, the exact
     question was never heard: disarm the proposal and set `memory_outcome = "not_saved"`.
   - Otherwise read the decision with `_clarify_decision` (when `memory_clarify`) or
     `_memory_decision`; on a miss, Jev's answer through `_jev_memory_answer` (an abandoned early compile returns
     `None` and leaves the decision to the live compile). A decision calls `_resolve_memory`, sets `decided = True`,
     `command_blocked_turn = message.id` and `decision_turn = turn_id`.
   - No decision means the one-shot proposal is disarmed with `memory_outcome = "not_saved"`
     (`_drop_memory_question`).
7. Arm a new proposal from `result["memory_proposal"]` only when the turn was not a decision, the
   utterance is not itself a decision phrase, the turn was not armed by a typed memory tool, a
   proposal exists, and its text is not referential. A changed proposal identity clears the
   prompted and question keys. The proposal and `memory_question_turn` are then stored.
8. Return `result["context"]`, the frozen turn context used to build the model request.

The decision-phrase check is computed for every compile: `_memory_decision(text) is not None or
_clarify_decision(text) is not None`. The code comment states the intent: a confirmation or
rejection utterance is never itself a capture, with or without a pending proposal. In this module
that check prevents arming a new proposal from this turn's snapshot.

## Stage 3: the model node

`llm_node` selects one of three paths for the last user message:

- no user message → yield nothing;
- a suppressed message → discard the id from `suppressed` and yield nothing;
- otherwise `_serve`, optionally behind an early-turn gate.

The full policy is in [`reply-pipeline.md`](reply-pipeline.md). For the turn timeline the
important facts are:

- `_serve` calls `compile` again; the cached result avoids a second POST, and the second call
  re-applies turn state without deciding consent twice.
- `_serve` calls `reassurance.begin_if_missing` so a typed turn, which never ran the hook, still
  gets a start time.
- An application Wordle reply, when present, is the whole answer and no command lookup runs. A
  fixed line needs no model call; the reply to a recorded guess is one model call worded from the
  stored result, with the server's line as the fallback.
- A guess typed on the board has no user utterance: the `wordle.guessed` notice makes
  `SarjyAgent.wordle_guessed` open an application turn with `session.generate_reply`, whose user
  message is the application note (`wordle_reply.application_note`). It runs this same path, so
  `turn/start`, the usage limit, the budget, persistence and metrics apply as for any turn.
- Otherwise `command_for` runs before `_reply` unless the turn is command-blocked, so a command
  result can replace the model.

## Stage 4: command lookup

`command_for(message)` asks `/internal/agent/command` once per message id. A success caches the
`command` dict (or `None`) and, when the body carries a dict `memory_op`, stores it for
`_forced_memory_choice`. Only a transport error or an HTTP status of 500 or above is retried, once;
the comment explains the request id derives from the source turn and the endpoint replays a
committed result, so the retry cannot double-apply. If both attempts fail, the turn continues
through the ordinary conversational path and nothing is claimed as a successful command.

The command path is skipped entirely when `command_blocked_turn == message.id`: the utterance was
a consent decision and owns its turn. Details and publication rules are in
[`tools-memory-and-commands.md`](tools-memory-and-commands.md).

## Stage 5: reply

`_reply` applies this order:

1. A command result speaks the command line and returns.
2. A fixed deterministic line (`_fixed_reply`: a forced question, or the Wordle-mode answer to a stray yes/no)
   speaks and returns.
3. A due memory question speaks the exact proposal question, arms the playout watcher and
   schedules persistence before returning.
4. Otherwise the model request is built, an outcome note is appended when a memory outcome was
   just consumed, a forced memory tool may be set as `tool_choice`, and the reply streams from the
   held early reply or a fresh attempt.

Persistence is scheduled on the normal path before the model is asked: even a failed generation
then finalizes with the status the playout reports. The full ordering and the early/held reply
rules are in [`reply-pipeline.md`](reply-pipeline.md).

## Stage 6: persistence, finalize and metrics

`_schedule_persistence(user, handle)` is the single entry point for writing the assistant turn.
It is a no-op when there is no speech handle (an early reply that was never scheduled) or when the
handle id is already in `speeches`, which makes persistence at-most-once per spoken handle even
across repeated inference. It resolves the turn id through `prepared[user.id]`, refuses a turn in
`retired_turns`, then adds the handle and turn to `speeches` and `persisting`.

The background `persist_playout` task:

1. Calls `_playout_result(handle)`:
   - awaits `handle.wait_for_playout()`;
   - joins the assistant `ChatMessage` texts with newlines;
   - returns status `"failed"` when the handle carries an exception, else `"interrupted"` when the
     user barged in, else `"completed"`.
2. Strips the turn's reassurance phrase from the front of the text with `_without_leading_filler`,
   popping the phrase from `reassurance_fillers`.
3. Calls `_finalize_turn(turn_id, text, status)`, which returns whether it persisted.
4. Calls `_send_turn_metrics(turn_id, user, handle)`.
5. Only for a persisted `completed` or `interrupted` reply (never `failed`), calls
   `_observe_memory(turn_id)` (the API accepts `interrupted` only for a turn that
   left facts to the observer): `POST
   /internal/agent/memory/observe {turn_id}` with `OBSERVE_TIMEOUT_SECONDS` (15 s). A returned
   change is published by `_publish_memory_change` as a `MemoryChange` command
   (`memory_change_command`), so the app shows "Remembered: … · Undo". Every failure logs one
   warning and publishes nothing. This runs after the reply has played, never before first audio.
6. Is tracked in `agent.pending` and removed by a done callback; shutdown gathers it.

`_finalize_turn` posts `{turn_id, text, status}` to `/internal/agent/turn/finalize` up to three
times. It catches `httpx.HTTPError` only; between attempts it sleeps `0.25 * (attempt + 1)`
seconds. It returns `True` on success; after the third HTTP failure it logs `"Turn persistence
failed after three attempts"` and returns `False`. Non-HTTP errors are not caught here.

`_send_turn_metrics` pops `turn_stages[turn_id]` and `turn_anchor[turn_id]` **before** the request,
then builds `turn_metrics.build_payload` from the user message's `metrics`, the first assistant
message with metrics, and the stage map. It posts `/internal/agent/turn/metrics` with a two-second
timeout and swallows every exception with a warning. A metrics failure therefore cannot affect the
finalize that already happened, and a duplicate or late report cannot find the stage entry.

```mermaid
flowchart LR
    H[speech handle] --> P[_playout_result]
    P -->|text, status| S[strip filler]
    S --> F[_finalize_turn: 3 attempts]
    F --> M[_send_turn_metrics: 2 s timeout]
    M --> D[task removed from pending]
    F -->|failure| L[log, never raise]
    M -->|failure| L
```

## Stage 7: metric stages

All values are whole milliseconds unless named otherwise. `_record_value` writes into
`agent.turn_stages[turn_id]`; a missing turn or a `None` value writes nothing. With
`first_only=True` the first write wins and a second successful attempt may be written under
`second_name`. `_record_stage` turns a start into an elapsed value; `_record_offset` turns an
instant into an offset from the hook anchor. Only the `/turn/start` compile opens a stage entry,
so a late timing cannot reopen a turn that was already sent.

| Stage | Written by | Meaning |
|---|---|---|
| `turn_start_ms` | `compile` | Time from before the `/turn/start` POST to a parsed snapshot. |
| `t_turn_start_begin_ms`, `t_turn_start_end_ms` | `compile` | Offsets of the start and of the completed `/turn/start` block (after the snapshot is parsed) from the hook anchor. |
| `turn_start_server_ms`, `turn_start_db_ms` | `compile` | `x-server-ms` and `x-db-ms` response headers. |
| `api_connect_ms`, `api_headers_ms`, `api_body_ms` | `compile` | Traced API phases for the successful `/turn/start` attempt. |
| `command_server_ms`, `command_db_ms`, `command_api_headers_ms` | `command_for` | Command lookup server, DB and header timings. |
| `command_ms` | `command_for` | Whole command lookup, including a retry. |
| `t_command_begin_ms`, `t_command_end_ms` | `command_for` | Command lookup offsets from the hook anchor. |
| `llm_reserve_ms` | none | No longer recorded: the model is not reserved per call. Kept in the stage list so it matches the API schema. |
| `request_bytes` | `_require_deepseek_bounds` | Serialized request-bearing fields. |
| `tts_reserve_ms` | `tts_node` | How long the first words waited for paid characters. |
| `t_tts_first_ms` | `tts_node` | Offset of the first granted speech text. |
| `release_wait_ms` | `_reply` | Time from reply start to the first released chunk. |
| `reassurance_ms` | `on_filler` in `_serve` | Time from the turn start to the filler decision. |
| `first_answer_ms` | `on_answer`, `_serve` direct path | Time from the turn start to the first real answer. |
| `t_model_request_ms` | `_reply` | Offset of the model request (early or fresh). |
| `model_first_chunk_ms`, `t_model_first_chunk_ms` | `_reply`, `_record_early_chunk` | First model chunk from the request start, and its offset. |
| `t_tool_start_ms`, `t_tool_end_ms` | the tool methods | Tool call offsets from the hook anchor. |
| `prompt_cache_hit_tokens`, `prompt_cache_miss_tokens` | `_stream_attempt` | Provider cache counters for the first successful attempt; `_2` suffix for the second. |
| `provider_connect_ms`, `provider_headers_ms` | `_stream_attempt` | Provider transport phases, recorded even on failure. |
| `loop_lag_ms` | `_stream_attempt` | Worst event-loop overshoot, without resetting the window. |
| `predicted_prefix_hit_pct` | `_stream_attempt` | Prefix-cache prediction against the previous prompt, computed after the attempt. |
| `speculation_exact`, `speculation_prefix_pct` | `_shadow_speculation` in `compile` | Shadow check of a speculative model start: whether the request predicted from the previous stored reply equals the compiled one (0/1), and how much of its messages matched. Nothing is sent. |
| `speculation_used` | `_start_reply_early` | `SPECULATIVE_START` only: 1 when the turn used the reply started from the prediction, 0 when one was started and discarded because the compiled request differed. Absent when none was started. |

`turn_metrics.build_payload` also carries `stt_ms`, `eot_ms`, `llm_ttft_ms`, `tts_ttfb_ms` and
`ttfa_ms`, converted from the SDK's user and first assistant metrics. It drops non-finite,
negative or above-two-minute values.

## Preemptive early turns

Early turns are opt-in (`PREEMPTIVE_GENERATION=1|true`). The SDK may produce a user message before
the turn hook has run; if the last final STT segment covers that message, `llm_node` can open the
turn early so the model starts while the SDK finalizes the turn.

```mermaid
stateDiagram-v2
    [*] --> Opening: _open_early_turn, eligible
    [*] --> WaitMode: _open_early_turn, state in play
    Opening --> Opened: compile returns a turn id
    Opening --> Retired: hook or cancellation retires it
    Opened --> Adopted: _adopt_preempt matches the transcript
    Opened --> Retired: hook rejects or the reply ends unused
    WaitMode --> Retired: the hook retires the waiting entry
    Adopted --> [*]: gate opens, held reply may be used
    Retired --> [*]: _finalize_retired closes the turn as failed
```

| Symbol | What it does | Invariants and failure handling |
|---|---|---|
| `note_transcript` | Adds a final STT segment to `recent_finals`. | Only when `preemptive` and `event.is_final`; the raw transcript is normalized inside `RecentFinals`. |
| `_cancel_preemption` | Asks the SDK to drop its own early reply. | Uses the private `session._activity._cancel_preemptive_generation` when callable; a `RuntimeError` outside a session returns; an absent method is ignored. |
| `_retire_preempt` | Retires the current early turn and closes it as failed. | Returns when absent, adopted or already retired; when the futures are still pending, resolves `decided` and `ready` false; restores the nine saved state fields when this entry still owns them; calls `_finalize_retired`. |
| `_close_orphan` | Closes a turn created after an early open was cancelled. | Acts only when the opening task finished without cancellation or exception and the message is now in `prepared`; takes the created turn id and finalizes it (a no-op when a `closing` task owns the entry). |
| `_finalize_retired` | Posts a superseded failed finalize for a retired turn. | Returns when the entry already has a `closing` task. With no turn id yet and the `opening` still in flight (the API may already have committed the fragment), starts `_close_when_open` as the entry's `closing` task and maps it to that opening in `retiring_opening`. With no turn id and the opening done but not yet resumed, reads the turn id from `prepared` (unless the opening was cancelled or created no turn) and continues; otherwise returns. With a turn id, calls `_release_retired` and, when it agrees, starts `_finalize_turn(turn_id, "", "failed", superseded=True)` through `_track_retiring`. |
| `_close_when_open` | Finalizes a turn whose turn/start was still in flight when it retired. | Waits for the opening without raising its error; returns when it was cancelled or never reached `prepared`; otherwise records the turn id, calls `_release_retired` and awaits the superseded finalize. It is the only finalizer of that entry, so the later `_close_orphan` and retired-on-open paths leave it alone; `compile` waits for it through `retiring`. |
| `_release_retired` | Releases a retired turn's per-turn state. | Returns false when the turn is already persisting (a started playout finalizes it as interrupted) or already in `retired_turns`; otherwise adds it there, pops stages and anchor and the turn's `compiled_at`, `compiled_requests`, `compiled_app_states` and `speculation_alias` entries (it is never persisted), finishes reassurance and returns true. |
| `_track_retiring` | Runs a retire close as a task. | Adds it to `pending` and `retiring`; its `settled` callback removes it from both and from `retiring_opening`, and logs a failure from the task. |
| `_settle_retired` | Waits for retire closes before a turn/start. | Waits, at most `RETIRE_SETTLE_SECONDS`, for the tasks in `retiring`, skipping a closer whose opening is still running and has not passed its last retire check (`_closes_unposted`: not in `posted_openings`). That compile is retired, so it returns before posting and no turn exists; waiting would only stall, and two retired compiles (or one and its own closer) would wait on each other. Logs a warning when any waited close is still running. |
| `_adopt_preempt` | Hands the early turn to the finalized turn. | Requires mode `"early"`, a non-command utterance, and `transcripts_equivalent`; waits up to 3 s on the shielded `ready` future; an `Exception` returns false, a `BaseException` retires and re-raises so a cancelled hook never leaves the gate hanging; on success marks adopted, clears `self.preempt` and resolves `decided` true. |
| `_open_early_turn` | Opens a turn speculatively. | Retires any previous entry; returns mode `"wait"` when a proposal, a due question, Wordle, a command, a yes/no to an open call-control question (`call_question_open` and `parse_call_confirmation`), forced speech or a memory outcome is in play; otherwise saves memory/current state, compiles with `live=lambda: not entry.retired` (kept as `entry.opening`), and resolves `ready`; a `BaseException` resolves `ready` false, retires, arranges `_close_orphan`, and re-raises without storing the error. |
| `_retire_preempt_entry` | Retires one specific entry. | No-op when it is retired or adopted; otherwise makes it current and calls `_retire_preempt`. |

The early turn's fields live in `EarlyTurn` (`services/voice-agent/preempt.py`): `message_id`,
`text`, `ready`, `mode`, `turn_id`, `adopted`, `retired`, `decided`, `saved`, `opening` (the early
compile while it is in flight) and `closing` (the one task that finalizes it once retired before its
turn id was known). The hook's `_adopt_preempt` and the early reply's gate both wait on those futures, so the two tasks agree on
one of two outcomes: adopted, or retired.

### Why an early turn is safe to discard

- Its `/turn/start` is the same idempotent request, keyed by the user message id.
- It does not yield model text until adopted: `_serve` waits on `entry.decided` and returns when
  the gate is false.
- Its model call, if one already started, is cancelled before it reports usage, so it is not counted
  in the API's daily spend.
- Memory state armed by the interim compile is restored on retirement, so a discarded early turn
  cannot leave a proposal armed for the next real turn.
- A turn that opened after its retirement is still closed with a failed finalize (`_close_orphan`).

## Symbols for the turn state

### Construction

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `SarjyAgent` | The per-call agent class. | — | Mixes `WordleTools` into the SDK `Agent`; overrides the turn hook, model node and TTS node. |
| `SarjyAgent.__init__` | Initializes all per-call state. | backend client, pipeline, instructions, notify, publish callbacks, wordle callbacks, reassurance threshold, preemptive flag → instance | Creates the metric maps, consent state, pending-task set, speech-handle set, loop-lag monitor and the speech budget wired to `_reserve_speech`, `_report_reservation` and `_spawn_refill`. Defaults make Wordle inactive, commands absent and the agent non-preemptive. `global_limits` (default `True`, from `config.global_limits_enabled`) is stored for `_send_reservation`; `turn_usage` and `usage_refusals` start empty. |

### Hook and snapshot

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `on_user_turn_completed` | The turn hook described above. | turn context, user message → `None` | Awaits `compile`; a command returns before any API turn call; an adopted early turn returns without compiling. |
| `_post_turn_start` | POST `/internal/agent/turn/start`. | message → `(response, CompletionState)` | A 429 `USAGE_LIMIT_REACHED` raises `UsageLimitReached` (via `_usage_refusal`); two attempts; only `STALE_CONNECTION_ERRORS` retried; each attempt gets a fresh `CompletionState` in `api_phase_state`; payload includes `wordle_open` so the API includes Wordle rules only while the popup is open. |
| `compile` | Freezes and applies the turn snapshot. | message, optional `live` callback → context or `None` | One POST per message id, after `_settle_memory_saves` and `_settle_retired`; an early turn retired during those waits returns `None` before its POST (no turn is created, and its own speculation is dropped), and past that check `_mark_posted` adds the compile to `posted_openings` so a later closer waiting for it is waited for; a retired early turn returns before mutating state; memory consent is decided once per message id. |
| `_bind_turn_anchor` | Moves the pending hook start to the API turn id. | message id, turn id → `None` | Needed because the API assigns the turn id after the hook start. |
| `_apply_voice_settings` | Applies the snapshot's saved voice, then its pace, to TTS (async). | context → `None` | Reads the voice with `_saved_voice()` (the server app state's `saved_voice_id`, which the API fills with the saved choice or, for "Server default voice", its default; older snapshots fall back to `model_request.settings.approved_voice_id`) and `speaking_speed`; the voice goes through `apply_saved_voice`; with no live session (unit callers) it does nothing; the speed controller clamps and refuses unsupported voices. |
| `apply_saved_voice` | Switches the live voice to a server-saved one (#112). | voice id → `None` | `DeepgramVoiceController.apply` sends `update_options(model=...)` only for a known Aura-2 voice that differs from the one speaking; the speed controller then follows the new voice, and the worker publishes `{"active_voice_id": ...}` on `sarjy.command` so the browser can show it as active. Also called by `_command_speech` for a `SelectApprovedVoice` command, so its confirmation is spoken in the new voice. |
| `_refuse_for_usage` | Handles a `/turn/start` refusal: the per-user usage limit or the day's model budget. | message id, `UsageLimitReached` → `None` | Stores the line in `usage_refusals[message_id]` and notifies the app with the refusal's `code` (`USAGE_LIMIT_REACHED` or `DAILY_BUDGET_EXHAUSTED`). |
| `_record_usage` | Keeps one completed model call's tokens. | turn id, usage event → `None` | Appends `model_usage(event)` to `turn_usage[turn_id]`; nothing without a turn id or usage. |
| `_proposal_key` | Returns `(confirmation_id, confirmation_revision)`. | proposal or `None` → tuple | `(None, None)` for no proposal; the identity consent is bound to. |

### Metric writers

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `_record_value` | Writes one integer into a turn's stage map. | agent, turn id, name, value, optional first-only and second name → `None` | No turn or no value writes nothing; `first_only` keeps the first value and optionally writes a second attempt under `second_name`. |
| `_record_stage` | Writes an elapsed millisecond value. | turn id, name, start → `None` | Missing stage entry writes nothing; same first-only rule. |
| `_record_offset` | Writes an instant as an offset from the hook anchor. | turn id, name, instant → `None` | A turn with no anchor writes nothing. |
| `_record_stage` on `tts_node` and `_record_offset` on the same path | See `reply-pipeline.md` for the TTS use. | — | — |
| `_header_int` | Parses an integer header. | response, header name → `int` or `None` | Missing or non-integer records nothing. |

### Persistence

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `_playout_result` | Waits for a handle and summarizes it. | handle → `(text, status)` | Status is `failed` for an exception, `interrupted` for barge-in, else `completed`; failure is data, not an exception. |
| `_schedule_persistence` | Starts one background finalize per handle. | user message, speech handle → `None` | Skips when there is no handle, the handle is already in `speeches`, or the turn is retired; adds to `speeches` and `persisting`; strips the filler before finalize. |
| `_finalize_turn` | Persists one assistant turn. | turn id, text, status → `bool` | Three attempts, `0.25 * (attempt + 1)` backoff, HTTP failures logged after the third attempt; non-HTTP errors are not caught. |
| `_observe_memory` | Runs the server's background memory observer for a finished turn and publishes its change. | turn id → `None` | 15 s timeout; HTTP or JSON failure logs a warning; a malformed change publishes nothing. |
| `_publish_memory_change` | Publishes one server change as a `MemoryChange` command. | change → `None` | Goes through `memory_change_command`; a malformed change is dropped. |
| `memory_change_command` | Builds the `MemoryChange` result the web parser accepts. | change → `dict \| None` | `request_id` `memchange:<id>`, `kind` `executed`, `spoken` and `change.label` the server label; `None` for a missing id, an unknown kind, an empty label, a non-boolean `undoable` or a non-string `memory_id`. |
| `_send_turn_metrics` | Uploads the turn's metrics. | turn id, user message, handle → `None` | Pops stage and anchor first; payload from `build_payload` with `usage_calls=turn_usage.pop(turn_id)`; two-second timeout; every exception logged as a warning. |

## Invariants and gotchas

- **The hook and the model node compile the same message twice.** `prepared` makes the second call
  local, and `memory_message` makes the consent decision once.
- **A command message never compiles.** `suppressed` is checked in both places: set at the hook,
  consumed and cleared in `llm_node`.
- **A consent decision owns the turn.** `command_blocked_turn` prevents the command lookup and
  `decision_turn` prevents new proposals and forced tools.
- **A question yielded is not a question heard.** The prompted key advances only in
  `_schedule_prompt_confirmation`, after a clean playout of the same proposal revision.
- **A proposal is a one-shot.** Any unrelated next utterance disarms it with `not_saved`; repeated
  compiles of the same message do not re-arm it.
- **Persistence is scheduled before generation on the normal path.** A timed-out or failed model
  still has a finalize task; the status comes from the handle, not from the generation outcome.
- **Metrics never gate finalize.** They are popped before the request, sent with a short timeout,
  and swallowed.
- **A retired turn is never finalized twice.** `retired_turns` is checked by both
  `_schedule_persistence` and `_finalize_retired`.
- **Offsets require a hook anchor.** `_record_offset` writes nothing without `turn_anchor`. A
  typed-input turn lacks one because `turn_anchor_pending` is set only by
  `on_user_turn_completed`. An early turn whose snapshot the early compile created also lacks one:
  `_bind_turn_anchor` runs only when `compile` creates the snapshot, so the hook's later compile of
  the same message never binds one. Both keep absolute stages such as `turn_start_ms` and
  `model_first_chunk_ms`.
- **The early gate is shielded.** `_serve` and `_adopt_preempt` wait with `asyncio.shield`, so
  cancelling one waiter does not cancel the future the other needs.

## Tests

- `tests/test_worker_early_reply.py`, `tests/test_preempt.py`: early turn opening, gated serve,
  adoption, retirement, state restore, cancelled open, late orphan close.
- `tests/test_worker_timing_stages.py`: stage schema, header parsing, request bytes, cache token
  naming, loop lag, offsets.
- `tests/test_worker_turn_metrics.py`: metrics round trip, one send after finalize, metrics failure
  isolation, TTS turn binding, first assistant metric.
- `tests/test_worker_commands.py`, `tests/test_worker_command_followups.py`: command line,
  publication, retry, resync, consent blocking.
- `tests/test_worker_memory_tools.py`, `tests/test_memory_capture.py`: compile-time decisions,
  double compile, tool-armed turns, decision turns.
- `tests/test_worker_callbacks.py`: turn retry snapshots and finalization at the API.

## Context-change tracking (#264)

The shadow prediction (and a later speculative start) must never be built from a context compiled before
something changed outside the turn path. `compile` records when each turn's `/turn/start` was sent
(`compiled_at`). `note_context_changed` sets `context_changed_at` and drops `predicted_request`; it is called
by `apply_context_notice` for a server-sent `sarjy.context` packet (registered on the room's `data_received`;
a packet from any participant is ignored) and by `_publish_command`, so every command or memory change this
worker publishes counts. After a finalize, `persist_playout` predicts the next request only when
`_compiled_after_last_change` holds for the turn, and not for the two turns after one whose data tool
(`get_current_weather`, `recall`) returned a result (`data_tool_turns`, `data_tool_cooldown`): the API renders
those tool records into history, sometimes a turn late, so the worker cannot predict them.

Tests: `tests/test_worker_context_notice.py`.

