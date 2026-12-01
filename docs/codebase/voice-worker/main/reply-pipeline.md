# Reply pipeline

This file follows the answer itself: how `llm_node` chooses a path, how `_serve` and `_reply`
order the deterministic and model branches, how the request is assembled and bounded, how the
one provider stream is attempted and a failure is spoken honestly, how speech characters are
reserved before text reaches TTS, and how a slow reply gets one reassurance filler. Memory consent
and command/Wordle policy are in [`tools-memory-and-commands.md`](tools-memory-and-commands.md).

Source: [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py).

## The LLM node

`llm_node(chat_ctx, tools, model_settings)` is an async generator the SDK drives for a new
inference. The comment names its three callers: typed input, repeated inference after a tool call,
and an early (preemptive) reply.

A message refused for usage comes first: when `usage_refusals` holds a line for the user
message id, `llm_node` pops it, yields it as one `ChatChunk` and returns with no model call.
Typed input and early (preemptive) replies open their turn inside `llm_node`, not in the turn hook, so
`llm_node` also wraps `_turn_reply` (early-turn opening plus `_serve`) in `aclosing` and catches
`UsageLimitReached`: it calls `_refuse_for_usage` and yields `refusal.line` the same way. `_refuse_for_usage`
keeps at most one pending notice, so an early reply that already spoke it leaves nothing for later turns.

| Symbol | Role |
|---|---|
| `_turn_reply` | Opens the turn (early when the final transcript is already covered, via `_open_early_turn`) and serves its reply through `_serve`; retires an unadopted early entry in `finally`. |

```mermaid
flowchart TD
    U[_user_message] -->|None| N[yield nothing]
    U -->|suppressed| S[discard id, yield nothing]
    U -->|preemptive and final segment covers text and not prepared| O[_open_early_turn]
    O -->|mode wait or retired| N
    O -->|opened| V[_serve with gate=entry]
    U -->|otherwise| V2[_serve with gate=None]
    V --> R[reply chunks]
    V2 --> R
```

1. `_user_message(chat_ctx)` returns the last `llm.ChatMessage` with role `user`, or `None`.
2. A `None` returns nothing. A message id in `suppressed` is removed and returns nothing: the web
   client already answered that exact command.
3. When preemptive generation is enabled, the message is not yet prepared, and
   `recent_finals.covers(text)` is true, `_open_early_turn(user)` may open the turn before the
   hook. If the returned entry is in mode `"wait"` or already retired, the node yields nothing
   without entering `_serve`; the hook then retires the waiting entry and answers afresh.
4. Otherwise it builds `_serve`; `gate` is the early entry when one exists. An early reply yields
   nothing until the turn adopts it, and from then on it gets the reassurance filler like any other
   reply (the turn hook restarts the filler clock at adoption).
5. On the opened path, the `finally` retires the early entry unless it was adopted. `_serve`
   itself returns without yielding when the gate decides false, and the same `finally` then closes
   the entry.

## Serving a turn

`_serve(user, chat_ctx, tools, model_settings, *, gate=None)`:

1. `await self.compile(user)` obtains or re-reads the frozen snapshot. The turn id comes from
   `prepared[user.id]`.
2. `reassurance.begin_if_missing(turn_id, now)` gives a typed-input turn a start time; `started` is
   read back for the first-answer metric.
3. `_wordle_turn_speech(user)` may return deterministic Wordle speech. If so, the memory proposal
   is disarmed (the comment: "The application owns Wordle speech; an armed memory question must not
   follow it"), `first_answer_ms` is recorded, one chunk with the exact text is yielded, and
   persistence is scheduled. There is no command lookup and no model call.
4. `_direct_fact` picks out an exact "remember that X" (`MEMORY_BACKGROUND_SAVE` on, a recognised kind
   of fact from `parse_capture`, explicit and not negated, not a memory-mode command, and no consent
   flow, decision, outcome, forced line or Wordle owning the turn). For such a turn no held model reply
   starts. Otherwise `_start_reply_early` may start a held model reply before the command answer is
   known; it returns `None` for a turn the application or a command owns.
5. With `EARLY_MEMORY_TOOL` on and a gate present, `_start_forced_peek` asks
   `/internal/agent/command/peek` for Jev's memory choice while the end of turn is still being decided. A confident
   choice (`forced_tool_choice`, the same thresholds as `_forced_memory_choice`) starts a held forced model call,
   kept in `forced_early`. `_held_reply` later releases it only when `/command` forces that same tool, and cancels
   every held call it does not use; `_end_serve` stops the peek and discards anything left. If a gate is present,
   `await asyncio.shield(gate.decided)` decides whether this early attempt is adopted. A false gate returns; an early reply never acts on a transcript the turn may replace.
6. `_command_or_direct` runs `command_for(user)` unless `command_blocked_turn == user.id` (then
   `command` is `None`). For a direct fact it posts the memory tool (`_direct_propose`, synthetic call id
   `direct-remember`, `background_save: true`) beside the command lookup, after adoption; when no
   command wins it applies the answer through `_take_propose_result` exactly as the model's own tool
   call would: `saving` speaks the fixed line, `proposed` asks the question, `MEMORY_ALREADY_SAVED`
   speaks the server's line, and anything else falls back to the model.
7. `on_filler` records `reassurance_ms` and stores the phrase in
   `reassurance_fillers[turn_id]`; `on_answer` records `first_answer_ms`.
8. `_reply(...)` is wrapped in `with_reassurance(reply, timer, turn_id, allowed=..., ...)`. The
   wrapper may yield one filler when the first real chunk is late or is a tool call outside the
   excluded Wordle/memory-proposal names.
9. The `finally` awaits `early.discard()`, so a held stream is stopped even when the reply path
   never used it.

## Starting a held reply

`_start_reply_early(user, snapshot, chat_ctx, tools, model_settings)` returns an `EarlyReply` or
`None`. It refuses when any of these is true:

- the command answer is already cached for this message (`user.id in self.commands`);
- the turn is a consent decision (`command_blocked_turn == user.id`);
- a memory outcome is waiting to be spoken (`memory_outcome is not None`);
- a forced deterministic line exists for the current turn;
- a memory question is due;
- the Wordle popup is open.

Otherwise it builds the request with `_reply_request`, reads `tool_choice` from `model_settings`,
and returns `EarlyReply(lambda report: self._stream_reply(request, tools, choice, report))`.
The docstring says the request must be one the command answer cannot change, except by forcing a
memory tool; in that case the held reply is thrown away and asked for again.

`EarlyReply` (in `services/voice-agent/held_stream.py`) starts the stream in its own task at
construction. `HeldStream` queues every item, records `first_item_at`, and exposes `released`,
`cancel` and `discard`. `EarlyReply` queues a refusal raised by its reservation step until
`released`, which then announces each refusal through the supplied report callback before yielding.
`discard` gives a provider that will not close 0.5 seconds, then logs a warning. The early reply is
deliberately not added to `agent.pending`: its owner stops it, and shutdown must not wait for a
provider that will not close.

This is what "held stream use" means in `_reply`: when the reply is usable early, the buffered
stream is released instead of making a new provider call. Otherwise the held stream is cancelled
and a fresh `_stream_reply` starts.

## The reply decision

`_reply(user, snapshot, chat_ctx, tools, model_settings, command, early)` applies policy in order.
The turn id is always `prepared[user.id]["turn_id"]`, not `current_turn`, because a later utterance
may already have moved the agent.

```mermaid
flowchart TD
    A[_reply] --> C{command?}
    C -->|yes| C1[cancel early, _command_speech, yield line, persist]
    C -->|no| F{fixed line?}
    F -->|yes| F1[yield fixed, persist]
    F -->|no| Q{question due?}
    Q -->|yes| Q1[set question key, yield exact question]
    Q1 --> Q2[watch playout, persist, return]
    Q -->|no| M[schedule persistence, build request]
    M --> N{memory outcome?}
    N -->|yes| N1[pop outcome, append trailing system note]
    N -->|no| T{forced memory tool?}
    N1 --> T
    T -->|yes| T1[set tool_choice]
    T -->|no| E{usable early?}
    T1 --> E
    E -->|yes| E1[release held stream]
    E -->|no| E2[cancel early, reserve and stream fresh]
    E1 --> G[_guard_wordle_prose]
    E2 --> G
    G --> Y[yield chunks]
```

Branch by branch:

1. **Command.** Cancel the held reply, apply the command with `_command_speech`, record
   `release_wait_ms`, yield the deterministic line, and schedule persistence. Nothing the model
   says is heard on a command turn; TTS remains budgeted and the deterministic spoken line is the
   whole assistant turn.
2. **Fixed reply.** `_fixed_reply` can return a forced question once, or the Wordle-mode nudge.
   Record `release_wait_ms`, yield it, persist.
3. **Memory question.** When a proposal exists and `_question_due()` is true, the exact question is
   `proposal["question"]` or `Should I remember this: <text>?`. Set `memory_question_key`
   immediately before the text is yielded, record `release_wait_ms`, yield it, then (when a speech
   handle exists) arm `_schedule_prompt_confirmation` and schedule persistence. Merely yielding
   proves nothing; consent is armed only after the speech plays out.
4. **Model.** Get `handle = _speech_handle()` and schedule persistence before the request. Build
   `request, tools, schemas` with `_reply_request`.
   - `usable = self.memory_outcome is None and not self.wordle_active()`: the held reply was asked
     for before either could be known.
   - If `memory_outcome` is set, pop it, map it to a note and append it with `_with_memory_note`.
     The map is: `save`, `failed`, `discard`, `clarify`, `replace`, `not_saved`.
   - `tool_choice` comes from `model_settings`; `_forced_memory_choice` may replace it.
   - `used_early = early is not None and usable and forced is None`. When used, record
     `t_model_request_ms` from the early start and take `stream = early.released(...)`. Otherwise
     cancel the early reply, record the fresh model start, and call `_stream_reply`.
   - `_delivered` wraps the stream in `_guard_wordle_prose` (see
     [`tools-memory-and-commands.md`](tools-memory-and-commands.md)). Each released chunk records
     `release_wait_ms` once, the first-fresh-chunk stages when the model started here, and the
     early-chunk stages when the buffered stream was used.
   - `_or_failure_line` wraps `_delivered`. It passes chunks through; on a `GenerationFailure` it
     logs the code, publishes `GENERATION_FAILED` through `notify`, and, when no chunk was yielded
     yet, yields `GENERATION_FAILED_LINE` ("I couldn't answer that. Please try again.") instead of
     silence. `_reply` iterates it inside `aclosing`.

`_record_early_chunk` records `model_first_chunk_ms` as the elapsed time from `early.started` to
`early.first_item_at`, and requests the anchor-relative `t_model_first_chunk_ms` for that instant.
It does nothing unless the held reply was used and its first item time exists.

## Request assembly

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `_user_message` | Finds the last user message. | chat context → message or `None` | Iterates `chat_ctx.items` in reverse and checks `llm.ChatMessage` with role `user`. |
| `_continuation` | Rebuilds what followed the user message. | chat context, user message, optional filler → list of `AssistantContinuation` / `ModelToolItem` | Assistant text is stripped of the filler; `interrupted` is preserved; function calls become `kind="call"` and outputs `kind="result"` with `is_error`. |
| `_with_continuation` | Produces the validated provider request. | request, continuation, schemas → `ModelRequest` | Fresh `uuid4` attempt id; replaces `tool_history` and `tools` with `ToolSpec` entries; `model_validate` enforces the contract. |
| `_reply_request` | Assembles one turn's request. | user, snapshot, chat context, tools → `(request, filtered tools, schemas)` | Uses the snapshot compiled for `prepared[user.id]`; filters tools with `_wordle_tools`; builds legacy OpenAI schemas; passes the turn's filler to `_continuation`. |
| `_without_leading_filler` | Removes the reassurance phrase from persisted or continued text. | text, filler → text | No filler or no prefix returns the text unchanged; otherwise removes the prefix and left-strips. |
| `_with_memory_note` | Appends a system message with a memory outcome. | request, note → `ModelRequest` | The docstring explains why: `instructions` mirrors `messages[0]`, adapters build the provider request from `messages`, so updating only `instructions` makes the note dead data. A trailing system message keeps the cached prefix intact. |

The `snapshot_request` helper from `services/voice-agent/snapshot_request.py` converts the frozen
snapshot into a `ModelRequest`: it validates the turn identity, revision, canonical hash and
manifest, and re-renders legacy memory/tool messages through the lower-trust envelope rather than
trusting privileged stored system messages.

## Request bounds

| Symbol | What it does | Inputs → outputs | Notes |
|---|---|---|---|
| `deepseek_request_within_bounds` | Pure byte check. | serialized bytes → `bool` | `len <= DEEPSEEK_MAX_REQUEST_BYTES` (192,000, from `app.domain.budget`). |
| `_require_deepseek_bounds` | Enforces the DeepSeek bound. | request → `None` | Serializes only `messages`, `tool_history` and `tools` with `ensure_ascii=False`; records `request_bytes` first-only; raises `ValueError("DEEPSEEK_REQUEST_EXCEEDS_DEVELOPMENT_BOUNDS")`. |

The bound runs before a reservation and before the provider call, so an oversized request fails
closed with nothing charged.

## Streaming one attempt

`_stream_attempt(provider, provider_kind, request, tools, tool_choice)` is the only place a
provider stream is read.

1. `adapter_for(provider, provider_kind)` selects the DeepSeek adapter.
2. `buffered_usage = None`, `emitted = False`, `continuation_prepaid = False`.
3. `overall_deadline = loop.time() + GENERATION_ATTEMPT_SECONDS` (30 s).
4. `asyncio.timeout(min(FIRST_EVENT_SECONDS, 30))` opens the first-event window. The local
   `answering()` reschedules the timeout to `overall_deadline`; it is installed as
   `adapter.on_first_chunk` before iteration, so any provider chunk (including a tool call the
   adapter releases later) earns the full attempt.
5. Each event:
   - `text` or `tool` sets `emitted = True` and calls `answering()` again for adapters that do not
     report their first chunk.
   - A `tool` whose name is in `MODEL_CONTINUATION_TOOLS` calls `_prepay_continuation(provider_kind)`
     once. The next inference is now certain, so the reservation runs while the tool does.
   - `usage` is buffered and not yielded yet.
   - `completed` yields the buffered usage first, then the completion event.
6. After the loop, `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens` are recorded with
   `first_only=True` and second names `..._2`. A failed attempt never reaches this block.
7. `TimeoutError` becomes `GenerationFailure` with `error_code="timeout"` and `partial=emitted`.
8. `GenerationCancelled` is re-raised unless the asyncio deadline expired; then it becomes the same
   timeout failure. The comment explains that Python 3.12's `asyncio.timeout` converts only a bare
   `CancelledError`, while the adapter re-raises the deadline cancellation as this subclass, which
   would otherwise end the turn silently.
9. The `finally` records `provider_connect_ms`, `provider_headers_ms` and `loop_lag_ms` even on
   failure; a timed-out attempt is where those numbers explain the most. It then computes the
   prefix prediction **after** the attempt so it cannot delay the request:
   `canonical_prompt(request, request.tools)` then `predicted_prefix_hit_pct(previous_prompt,
   prompt)`, storing the prompt for the next turn. Any exception in prediction only debug-logs and
   does not replace the attempt's own outcome.

`livekit_chunk` converts each `GenerationEvent` into an SDK `ChatChunk`; events with no chunk
(`completed`, `error`, `cancelled`) yield nothing.

## The one model call

`_stream_reply(request, tools, tool_choice, report=None)` reserves and streams the one configured
model. There is no second provider.

```mermaid
sequenceDiagram
    participant R as _reply
    participant O as _or_failure_line
    participant F as _stream_reply
    participant API as Reservation ledger
    participant P as Adapter

    R->>O: _delivered(_stream_reply(...))
    O->>F: iterate
    F->>F: bounds for the configured kind
    F-)API: reserve(provider, report), not awaited
    F->>P: _stream_attempt inside aclosing
    P-->>F: events
    F-->>O: livekit_chunk(event)
    alt GenerationFailure before any chunk
        O->>O: notify("GENERATION_FAILED")
        O-->>R: GENERATION_FAILED_LINE
    else GenerationFailure after a chunk
        O->>O: notify("GENERATION_FAILED"), nothing more spoken
    end
```

- The kind is `pipeline["llm"]["provider"]`. `deepseek_direct` enforces the DeepSeek bound and
  reserves `deepseek`; any other value raises `ValueError("UNSUPPORTED_GENERATION_PROVIDER")` before any I/O.
- The attempt is wrapped in `aclosing`, and `_stream_attempt` wraps `adapter.stream` the same way,
  so a reply closed mid-stream closes the provider stream in the task that set its context (#236).
- A model `reserve` blocks delivery only when a refusal is already stored (raised once, then
  cleared). A new 429 is stored by `_settle_reservation` for the next model call. The 500-character
  guard and a synchronous TTS refusal belong to the speech path.
- A `GenerationFailure` propagates out of `_stream_reply`; `_or_failure_line` turns it into the
  honest line or, after a word, ends the reply.

| Symbol | What it does | Inputs → outputs | Invariants and failure handling |
|---|---|---|---|
| `GENERATION_FAILED_LINE` | The line spoken when the model fails before any word. | constant | "I couldn't answer that. Please try again." |
| `_stream_reply` | Reserves and streams the one configured model. | request, tools, tool choice, optional report → `ChatChunk`s | Bounds and reservation before the provider; the attempt runs inside `aclosing`; failures propagate. |
| `_delivered` | The Wordle guard plus first-chunk timing. | stream, turn id, reply start, model start, early, used early → chunks | Records `release_wait_ms`, `model_first_chunk_ms` and early-chunk stages once. |
| `_or_failure_line` | Speaks the honest failure line instead of silence. | chunks → chunks | Always publishes `GENERATION_FAILED` through `notify` on a failure; yields the line only when nothing was yielded. |

`report` replaces the user-visible notice for a refused reservation. `_reply` passes
`_report_reservation` explicitly when releasing a held stream, so a refusal queued by the early
reply is announced only when that reply is used; `_start_reply_early` passes the report down
through `EarlyReply`.

## Budget reservations

The ledger is `/internal/development/reserve`. A reservation is a charge, not a hold; it is never
refunded. A model reservation is posted without being awaited, so it never delays the first token
and its fresh answer cannot block the call it was made for; speech reservations are awaited
synchronously on the TTS path because the text cannot be forwarded without paid characters.

```mermaid
flowchart TD
    H[turn hook] --> PG[_prepay_generation]
    PG --> BG[_start_background_reservation]
    BG --> L[POST /reserve]
    L -->|429| RR[reservation_refusal for the next model call]
    L -->|other failure| W[log warning]
    MC[model call] --> PR[_post_reservation: model provider]
    PR -->|stored refusal| RA[raise it once]
    PR -->|prepaid for this provider and message| TK[consume it, no wait]
    PR -->|none| BG
    TTS[tts_node] --> SB[SpeechBudget.take]
    SB --> RS[_reserve_speech]
    RS --> PR2[_post_reservation: TTS]
    PR2 -->|prepaid| AW[await the prepaid task]
    PR2 -->|none| IL[send inline and await]
```

| Symbol | What it does | Inputs → outputs | Invariants and failure handling |
|---|---|---|---|
| `reserve` | Public reservation entry. | provider, characters, optional report → `None` | A TTS request above 500 characters notifies `DAILY_BUDGET_EXHAUSTED` when a notify callback exists, then raises `ValueError` without a POST. An `HTTPStatusError` is reported through `report` or `_report_reservation`, then re-raised. The only refusals that raise here are a stored model refusal, an inline TTS refusal and the size guard; a fresh model-ledger answer is backgrounded and never reaches this call. |
| `_post_reservation` | Routes a reservation by provider. | provider, characters → `None` | Model providers consume a stored refusal first, then take the prepaid task without waiting for it, else start a background reservation; TTS takes and awaits a prepaid task, else sends inline and awaits it. Always records `llm_reserve_ms` for model providers, first-only. |
| `_send_reservation` | Performs the POST. | provider, characters → `None` | Returns without a request when `global_limits` is off; `raise_for_status`; HTTP errors propagate to the caller or to `_settle_reservation`. |
| `_take_prepaid` | Consumes the turn's prepayment. | provider → task or `None` | Requires both the provider and `reserving_message` to match, and clears the tuple, so it is single-use. A tool round pays for itself. |
| `_prepay_generation` | Starts the turn's first model reservation. | message id → `None` | Maps `deepseek_direct` to `deepseek`; skips an unknown provider or stopped speech; discards another message's prepayment; starts a new one. The docstring accepts that a turn with no model call, and a replaced prepayment, stay charged. |
| `_prepay_continuation` | Starts the reservation for a tool continuation. | provider kind → `None` | Skips unknown providers, stopped speech, a missing `reserving_message`, or an existing prepayment; one per call, so a second tool call is served by the same continuation. |
| `_start_prepayment` | Starts a zero-character reservation and records the tuple. | provider, message id → `None` | The message id binds the prepayment to the turn. |
| `_start_background_reservation` | Creates and tracks the reservation task. | provider, characters → task | Adds to `prepayments` and installs `_settle_reservation`. |
| `_settle_reservation` | Handles a finished background reservation. | task → `None` | Removes the task; on exception clears the matching prepaid tuple; a 429 becomes `reservation_refusal`; any other failure is a warning because "any other failure … must never fail or delay a turn". |
| `_discard_prepaid` | Cancels a prepayment that belongs to another message. | keep message id → `None` | Cancellation before send means no charge; a request already sent stays charged. |
| `_report_reservation` | Tells the user why a reservation failed. | `HTTPStatusError` → `None` | 429 notifies `DAILY_BUDGET_EXHAUSTED`, anything else `BUDGET_SERVICE_UNAVAILABLE`. |
| `_reserve_speech` | Reserves speech characters. | characters → `None` | Calls `_post_reservation` with `tts_budget_provider`, which is `deepgram_tts`. |
| `_spawn_refill` | Starts a speech refill task. | coroutine → task | After `stop_speech_refills`, closes the coroutine and raises `RuntimeError("SPEECH_STOPPED")`; otherwise tracks the task and its `settled` callback retrieves the exception. |
| `stop_speech_refills` | Stops all speech spending. | none → `None` | Sets `speech_stopped`, clears the prepaid tuple and the stored refusal, cancels every prepayment and refill, extends the gather list with the prepayments, and awaits them all with `return_exceptions=True`. |
| `_prepay_generation` / `_prepay_continuation` guard | Stopped speech cannot start a new reservation. | — | Checked at entry, before any task is created. |

`SpeechBudget` itself (in `services/voice-agent/speech_budget.py`) owns the per-call character
pool: block 160, low water 64, smallest block 20. `prefill()` starts the first grant; `take()` waits
only when nothing is available, returns between one and the requested characters, and starts a
refill when the pool drops below low water. A 429 halves the block (never below 20; then zero) so
the tail of a day's allowance costs a few requests rather than one per streamed piece. Grants are
charged before use and unspent characters carry to the next reply in the same call.

## The TTS node

`tts_node(text, model_settings)` charges speech characters before any text reaches the provider.
It captures `turn_id = self.current_turn` at entry, so its timings belong to the turn that started
the synthesis even if a later turn moves `current_turn` while audio is still generated.

```mermaid
flowchart TD
    A[part arrives] --> B{part.strip in PHRASES?}
    B -->|yes, filler| C[take len, report=false]
    B -->|no, real text| D[take len, report=true]
    C -->|refused| X[drop this part silently]
    D -->|refused| E[re-raise, turn reports]
    C -->|granted| F[first take? record tts_reserve_ms and t_tts_first_ms]
    D -->|granted| F
    F --> G[yield part up to covered]
    G --> H{remainder?}
    H -->|yes| A
    H -->|no| I[Agent.default.tts_node]
```

- The nested `budgeted_text` closure loops while a part has characters left. Each pass asks
  `speech_budget.take(len(part), report=not filler)`; the return value is the number of characters
  granted, which may be less than the part.
- The first granted take records `tts_reserve_ms` from the local start and `t_tts_first_ms` from
  the current instant, both first-only.
- A refused filler is dropped silently (`break`); a refused real text re-raises, so the budget
  failure surfaces for the turn that actually needed speech. "Interrupted/failed reservations are
  retained" is the code comment on the charge.
- The charged text is then passed to `Agent.default.tts_node`, so the SDK still owns synthesis,
  frames and captions.

`_speech_handle()` returns the SDK's `_SpeechHandleContextVar` value when that private import is
available and set, otherwise `self.session.current_speech`. Its docstring notes that an early reply
is not scheduled yet, so it is not `current_speech`. `_schedule_persistence` needs a handle; a
`None` means there is nothing to persist yet.

## Reassurance

`with_reassurance` (in `services/voice-agent/reassurance.py`) yields at most one filler per turn.
`ReassuranceTimer` records the turn start, the turn already fired and the turn already answered;
`can_fire` also requires a positive threshold. One pump task owns the reply generator, so the
consumer can race the first chunk against the timer without moving an async generator between
tasks.

- The filler fires when the first item does not arrive within the remaining threshold, or when the
  first item carries a tool call whose name is not one of the Wordle tools or the two memory
  proposal tools. Those tools speak their own result, so a filler would precede that speech.
- `on_filler` records `reassurance_ms` and stores the phrase in `reassurance_fillers[turn_id]`.
  `on_answer` records `first_answer_ms` when the first real chunk is yielded.
- The phrase is deterministic round-robin over `PHRASES`:
  `"One moment."`, `"Let me check that."`, `"Just a second."`, `"Give me a moment."`.
- The stored phrase is stripped from the model continuation (`_continuation`) and from persisted
  text (`_without_leading_filler`), so it never becomes conversation history.

`_reassurance_allowed` returns true only when all of the following hold:
`command is None`, `command_blocked_turn != user.id`, `decision_turn != turn_id`,
`memory_outcome is None`, no question due, no forced speech for this turn, and the Wordle popup is
closed. The docstring: turns the model or application already owns speak deterministically, so
never add a filler.

## Invariants and gotchas

- **The held reply runs before it is trusted.** Its stream starts at `EarlyReply` construction;
  nothing is yielded, including failures, until `released`. A discarded reply may already have
  charged its reservation.
- **One model attempt; a failure is never silent.** Before any word the user hears
  `GENERATION_FAILED_LINE`; the app always gets `GENERATION_FAILED`.
- **Usage never leaks from a failed attempt.** Usage events are buffered and yielded only with
  `completed`.
- **The first-event deadline is per attempt and configurable.** `FIRST_EVENT_SECONDS` is replaced
  per job; the first adapter chunk reschedules to the 30-second whole-attempt deadline.
- **A deadline cancellation mapped by the adapter is still a timeout.** `GenerationCancelled` is
  converted only when the asyncio deadline expired; a user cancellation is re-raised.
- **Prediction never delays the request.** Prefix metrics are computed in `finally`, after the
  attempt, and their exceptions are swallowed.
- **Reservations are single-use per turn and provider.** `_take_prepaid` requires both the provider
  and `reserving_message`.
- **The ledger refusal is reported by the next model call.** A background 429 is stored; the call
  it paid for already went out. Other ledger failures only log.
- **TTS charges before forwarding.** A refused real text is not forwarded; a refused filler is not
  reported.
- **Fillers are not context.** They are stripped from both the continuation and persistence.
- **Speech stops for good at shutdown.** After `stop_speech_refills`, `_spawn_refill` raises
  `RuntimeError("SPEECH_STOPPED")` and no model prepayment starts.

## Tests

- `tests/test_worker_budget.py`: reserve before TTS, exhausted budget forwards nothing, bounds.
- `tests/test_worker_prepaid_generation.py`: prepayment timing, single use, refusal semantics,
  shutdown cancellation.
- `tests/test_worker_early_reply.py`: held reply start, early first words, command wins, refused
  reservation announcement, interruption closes the provider stream.
- `tests/test_worker_tool_reservation.py`: a tool event starts the continuation reservation; text
  does not.
- `tests/test_worker_generation_failure.py`: the failure line before any word, no second voice
  after a word, pass-through on success, and stream closing in the opening task (#236).
- `tests/test_reassurance.py`: filler timing, tool-call filler, owned turns, round-robin,
  contextvar safety, stripping.
- `tests/test_speech_budget.py`: prepaid grants, ordering, low-water refill, refusals, carry-over,
  shutdown.
- `tests/test_worker_timing_stages.py`: stage recording and second-attempt names.
- `tests/test_worker_authoritative_context.py`: the frozen snapshot replaces stale chat history and
  one reservation is made per model call.
