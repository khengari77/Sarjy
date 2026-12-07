# Voice worker: `services/voice-agent/main.py`

`main.py` is the LiveKit Agents worker for Sarjy voice calls. Each job it accepts is one call, and
the module is the imperative shell around that call: it loads the voice activity detector,
bootstraps the call over the internal API, connects the room, builds providers, runs the
`AgentSession`, and then owns the per-turn I/O, ordering, budget reservations, the honest
failure line, deterministic speech and persistence. All pure policy (endpointing ranges,
reassurance timing, preemption matching, speech bookkeeping, turn-metric conversion, Wordle
grammar) lives in sibling modules, and all durable state lives behind the internal HTTP API: this
module never opens a database connection.

Source: [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py).

## Where it sits

- **Started by** the LiveKit Agents CLI: the module builds an `AgentServer` at import and, when run
  as a script, calls `cli.run_app(server)`. The server registers `prewarm` as its setup hook and
  `entrypoint` as the `rtc_session` handler for the agent name in `LIVEKIT_AGENT_NAME`.
- **Calls** the API routes under `/internal/agent/*` and `/internal/development/reserve`, the LiveKit
  data/RPC surface (`sarjy.command`, `sarjy.error`, `sarjy.wordle`, `sarjy.control`, `sarjy.say`,
  `sarjy.interrupt`), and the native provider plugins built by `provider_factory`.
- **Calls into** the sibling modules `config`, `endpointing`, `generation`,
  `held_stream`, `loop_lag`, `preempt`, `prefix_stability`, `provider_factory`, `reassurance`,
  `snapshot_request`, `speech_budget`, `stream_completion`, `turn_metrics`, `warm`,
  `wordle_commands` and `wordle_tools`. Their own documentation is in
  `docs/codebase/voice-worker/modules/`.
- **Critical path to first audio**: `prewarm` (process start) → `entrypoint` →
  `bootstrap_with_connection` + `ctx.connect()` → `build_providers` → `session.start` →
  `play_greeting` (call start), then per turn `on_user_turn_completed` → `compile`
  (`/turn/start`) → `llm_node` → `_serve` → `_reply` → `_stream_reply` →
  `_stream_attempt` → provider → `tts_node` → speaker.
- **Tables**: none directly. Durable effects are HTTP requests that the API applies to its own
  storage: turns, turn metrics, development budgets, tool operations, voice sessions, memory and
  user settings. The API contract is the source of truth for those names; this module only names
  routes and payload fields.

## Reading order

| File | Covers |
|---|---|
| [`call-lifecycle.md`](call-lifecycle.md) | module import, `prewarm`, `entrypoint`, bootstrap and room connect, provider and session construction, greeting, watchdog, expiry and shutdown. |
| [`turn-lifecycle.md`](turn-lifecycle.md) | the ordered per-turn path: transcript notes, the turn hook, `compile` and `/turn/start`, command lookup, reply selection, playout persistence, finalize and metrics. |
| [`reply-pipeline.md`](reply-pipeline.md) | `llm_node`, preemptive early turns, `_serve`, `_start_reply_early`, `_reply`, request bounds, `_stream_attempt`, the failure line, `tts_node`, speech budget reservations and reassurance. |
| [`tools-memory-and-commands.md`](tools-memory-and-commands.md) | model tools (weather, memory, Wordle), the memory consent state machine, command lookup and publication, Wordle hooks, `WordleClientState`, control data and the RPC handlers. |

The four files split the module along the questions a reader asks. Start with the call lifecycle
for "how does a call exist?", then the turn lifecycle for "what runs when the user stops
speaking?", then the reply pipeline for "where does the answer come from and how is it paid for?".
The tools file covers everything the model or the web client can trigger out of band.

Sibling source files in `services/voice-agent/`: `config.py`, `endpointing.py`,
`generation.py`, `held_stream.py`, `loop_lag.py`, `preempt.py`, `prefix_stability.py`,
`provider_factory.py`, `reassurance.py`, `snapshot_request.py`, `speech_budget.py`,
`stream_completion.py`, `turn_metrics.py`, `warm.py`, `wordle_commands.py`, `wordle_tools.py`.

## The shape of the module

**Import time.** `prewarm` loads the Silero VAD and stores it in `process.userdata["vad"]`;
`AgentServer(setup_fnc=prewarm)` is assigned to `server`. The module also fixes the attempt deadlines
(`GENERATION_ATTEMPT_SECONDS`, `FIRST_EVENT_SECONDS`), the retryable transport errors
(`STALE_CONNECTION_ERRORS`), the refusal codes and the daily-budget line (`USAGE_LIMIT_REACHED`,
`DAILY_BUDGET_EXHAUSTED`, `DAILY_BUDGET_LINE`) and two fixed notes returned by memory tools
(`DECISION_TURN_NOTE`, `FAILED_NOTE`). `load_dotenv()` runs only when the file is executed as a
script; job configuration comes from `read_worker_environment`, which reads `os.environ` over the
repository `.env` without mutating the process environment.

**Two classes.** `SarjyAgent` mixes `WordleTools` into the SDK's `Agent` and is the per-call
brain: it overrides `on_user_turn_completed`, `llm_node` and `tts_node`, owns all per-turn maps,
budget state and memory consent state, and exposes the model-facing tools. `WordleClientState` is a
small mutable flag holder shared with the web client through data messages; it decides whether the
client is waiting for a spoken yes/no and whether the Wordle popup is open.

**Module functions.** `entrypoint` assembles the call and defines the call-scoped callbacks
(`notify`, `interrupt`, `on_room_disconnected`, `watchdog`). `play_greeting`,
`bootstrap_with_connection` and `backend_client` are the call-start I/O. `publish_command`,
`register_voice_controls`, `resolve_say_request`, `perform_say` and `apply_control` are the
client-facing real-time surface. The remaining functions are pure helpers shared by the agent:
decision normalization (`_memory_decision`, `_clarify_decision`), request assembly
(`_user_message`, `_continuation`, `_with_continuation`, `_with_memory_note`),
persistence helpers (`_playout_result`, `_header_int`, `_record_value`) and the request-bound
predicate (`deepseek_request_within_bounds`).

### Symbol map

Grouped by where the symbol lives; each row points at the file that explains it.

| Symbol | Kind | One line | Detail |
|---|---|---|---|
| `prewarm` | function | Load the VAD into `process.userdata` before any call needs it. | [`call-lifecycle.md`](call-lifecycle.md) |
| `server` | module value | The `AgentServer` the CLI runs. | [`call-lifecycle.md`](call-lifecycle.md) |
| `deepseek_request_within_bounds` | function | Pure 192,000-byte check on the serialized request. | [`reply-pipeline.md`](reply-pipeline.md) |
| `GENERATION_FAILED_LINE` | constant | The line spoken when the model fails before any word. | [`reply-pipeline.md`](reply-pipeline.md) |
| `_memory_decision` | function | Exact-match save/discard answer for a pending save question. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `_clarify_decision` | function | Exact-match replace/discard answer for a replacement question. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `_jev_memory_decision` | function | Jev's confident yes/no (from the peek) as save/replace/discard; else `None`. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `SarjyAgent._decide_memory` | method | Answers the pending memory question once per message: exact words, then Jev. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent._drop_memory_question` | method | Disarms the one-shot memory question with `not_saved`. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent._jev_memory_answer` | method | Reads Jev's answer for the turn from `/internal/agent/command/peek`. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `_user_message` | function | Last user `ChatMessage` in a chat context, or `None`. | [`reply-pipeline.md`](reply-pipeline.md) |
| `_without_leading_filler` | function | Strip the turn's reassurance phrase from assistant text. | [`reply-pipeline.md`](reply-pipeline.md) |
| `_continuation` | function | Rebuild the tool/assistant history after the user message. | [`reply-pipeline.md`](reply-pipeline.md) |
| `_with_continuation` | function | Validate a request with a fresh attempt id, tool history and schemas. | [`reply-pipeline.md`](reply-pipeline.md) |
| `_with_memory_note` | function | Append a trailing system note instead of editing `instructions`. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `_playout_result` | function | Wait for a speech handle, return its assistant text and final status. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `_header_int` | function | Parse an integer response header, or `None`. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `_record_value` | function | Write one metric into a turn's stage map, optionally first-only or second-attempt. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `UsageLimitReached` | class | Exception carrying the fixed spoken `line` when the API refuses turn start with `USAGE_LIMIT_REACHED`. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `usage_limit_line` | function | The fixed notice; says how long to wait (minutes, then hours, rounded up), never a clock time. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `_usage_refusal` | function | Map a 429 `USAGE_LIMIT_REACHED` `HTTPStatusError` to `UsageLimitReached`, else `None`. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `model_usage` | function | One model call's `{prompt, completion}` from its usage event, or `None` when unreported. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent` | class | The per-call agent: turn hook, model node, TTS node, tools, budgets, memory consent. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent.on_user_turn_completed` | method | LiveKit turn hook: adopt/cancel an early turn, suppress commands, compile. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent.compile` | method | Idempotently obtain the turn snapshot and update all per-turn state. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent.llm_node` | method | Choose the direct, early or normal reply path for the last user message. | [`reply-pipeline.md`](reply-pipeline.md) |
| `SarjyAgent.tts_node` | method | Charge speech characters before any text reaches the TTS provider. | [`reply-pipeline.md`](reply-pipeline.md) |
| `SarjyAgent.command_for` | method | One `/command` lookup per turn, with a single transient retry. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `SarjyAgent._schedule_persistence` | method | Start the background finalize and metrics task for one speech handle. | [`turn-lifecycle.md`](turn-lifecycle.md) |
| `SarjyAgent.get_current_weather` | method | Model tool that proxies the weather route. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `SarjyAgent.web_search` | method | Model tool that proxies the web search route (`WEB_SEARCH_ENABLED`). | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `LessonTools.start_lesson` | method | Model tool that starts a teach-me lesson through the lesson route (`LESSONS_ENABLED`); mixed in from `lessons.py`. | [`../../api/platform/lessons.md`](../../api/platform/lessons.md) |
| `SarjyAgent.propose_memory` | method | Model tool that proposes a memory: arms its confirmation question, or publishes the change when `auto` mode saved it at once. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `SarjyAgent.propose_forget` | method | Model tool that previews a forget and arms the server's spoken question. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `SarjyAgent.recall` | method | Model tool that returns saved facts as JSON. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `publish_command` | function | Publish one committed command result on `sarjy.command`. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `WordleClientState` | class | Popup-open flag plus the pending spoken yes/no and its grace window. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `resolve_say_request` | function | Authenticate the `sarjy.say` caller and validate its payload. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `perform_say` | function | Speak validated client-owned text without adding it to chat history. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `register_voice_controls` | function | Register the `sarjy.say` RPC and the control data callback. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `apply_control` | function | Accept supported Wordle flags, and the `wordle.guessed` notice, only from non-agent participants. | [`tools-memory-and-commands.md`](tools-memory-and-commands.md) |
| `_record_call_stage` | function | Add one call-start timing relative to the accepted job. | [`call-lifecycle.md`](call-lifecycle.md) |
| `_log_call_start_stages` | function | Emit the one structured call-start stage line. | [`call-lifecycle.md`](call-lifecycle.md) |
| `play_greeting` | function | Wait for a participant, speak the intro, mark a full intro only if it played out. | [`call-lifecycle.md`](call-lifecycle.md) |
| `backend_client` | function | Build the keep-alive HTTP client used for every API call of the job. | [`call-lifecycle.md`](call-lifecycle.md) |
| `bootstrap_with_connection` | function | Run `/bootstrap` and `ctx.connect()` concurrently. | [`call-lifecycle.md`](call-lifecycle.md) |
| `entrypoint` | function | The `rtc_session` handler: config, bootstrap, providers, session, greeting, lifetime, shutdown. | [`call-lifecycle.md`](call-lifecycle.md) |

## Cross-cutting invariants

These hold across the whole module; the detail files explain and cite each one.

1. **One `/turn/start` per user message id.** `compile` caches the snapshot in `prepared`; the SDK
   can ask twice (hook and model node) and the second call updates state without a second POST.
2. **Commands bypass the API turn path.** An utterance accepted by `is_command` is added to
   `suppressed` at the hook; `llm_node` discards it. The web client answers exact Wordle commands
   through `sarjy.say`.
3. **A consent decision owns its turn.** `command_blocked_turn` stops the command path and
   `decision_turn` stops new proposals and forced memory tools for the turn that answered a
   confirmation.
4. **Consent is bound to the exact proposal revision and to clean playout.** The question key is
   set when the text is yielded; the prompted key only after the speech played out uninterrupted
   and with no exception.
5. **Only speech is reserved, and a reservation is never refunded.** A speech reservation is awaited
   on the TTS path, so a refusal forwards no text. The model is not reserved: each turn reports its
   calls' token counts with its metrics, the API adds the real cost to the day's DeepSeek row, and the
   next `/turn/start` is refused with `DAILY_BUDGET_EXHAUSTED` at the cap, which the worker speaks and
   announces like the usage limit.
6. **The model reservation never delays the first token.** It runs as a background task that the
   model path never awaits; only a refusal stored by an earlier answer can raise there.
7. **Request bounds fail closed before the provider and before the reservation.** An oversized
   request raises a `ValueError` and forwards nothing.
8. **One model attempt, and a failure is spoken honestly.** There is no second provider. A
   `GenerationFailure` before any word makes `_or_failure_line` speak `GENERATION_FAILED_LINE`
   ("I couldn't answer that. Please try again."); after a word nothing more is spoken. Either way
   `GENERATION_FAILED` is published through `notify`.
9. **Persistence is at most once per speech handle.** `speeches` dedupes handles, `persisting` and
   `retired_turns` stop a retired early turn from being finalized twice, and finalize/metrics
   failures never escape their background task.
10. **The command effect is never retried.** If both publications fail, `command_resync_required`
    asks the next turn boundary to publish `{"resync": true}` once.
11. **Wordle prose is guarded.** While the popup is open, model prose that claims marks, attempts
    or an outcome and that made no tool call is replaced by the server's status line.
12. **Every timer and task is owned by the call.** `pending` holds finalize, metrics, confirmation
    and greeting tasks; `entrypoint` gathers them at shutdown.

## HTTP surface used by this module

| Route | Caller | Purpose |
|---|---|---|
| `POST /internal/agent/bootstrap` | `bootstrap_with_connection` | Pipeline, instructions, intro and `expires_at` for the call. |
| `POST /internal/agent/turn/start` | `_post_turn_start` | Frozen turn snapshot, turn id and memory proposal. |
| `POST /internal/agent/command` | `command_for` | Command result and `memory_op` for a finalized turn. |
| `POST /internal/agent/memory/confirm` | `_resolve_memory` | Apply or clarify the user's save/discard/replace decision. |
| `POST /internal/agent/turn/finalize` | `_finalize_turn` | Persist the assistant text and its final status. |
| `POST /internal/agent/turn/metrics` | `_send_turn_metrics` | Upload latencies, stages and provider counters. |
| `POST /internal/agent/memory/observe` | `_observe_memory` | After a completed or interrupted reply: run the background memory observer; publish its change as `MemoryChange`. |
| `POST /internal/development/reserve` | `_send_reservation` | Charge a model or TTS reservation against the shared ledger. |
| `POST /internal/agent/intro-played` | `play_greeting` | Mark a full introduction as heard. |
| `POST /internal/agent/warm` | `ConnectionWarmup` | Best-effort connection warm-up. |
| `POST /internal/agent/tool/weather` | `get_current_weather` | Weather data for the model. |
| `POST /internal/agent/tool/web_search` | `web_search` | Web results for the model (only when switched on). |
| `POST /internal/agent/tool/memory-*` | `_memory_tool` | Propose, forget and recall memory records. |
| `POST /internal/agent/tool/wordle-*` | `WordleTools._wordle_tool` | Play, guess, status, reset and close. |

## LiveKit real-time surface

| Topic or RPC | Direction | Handled by |
|---|---|---|
| `sarjy.command` | worker → clients | `publish_command`, `_publish_command`, `_publish_resync` |
| `sarjy.error` | worker → clients | `notify` (nested in `entrypoint`) |
| `sarjy.wordle` | worker → clients | `publish_wordle` from `wordle_tools`, called through `publish_wordle=partial(...)` |
| `sarjy.control` | clients → worker | `apply_control` |
| `sarjy.say` (RPC) | clients → worker | `perform_say` through the `say` closure in `register_voice_controls` |
| `sarjy.interrupt` (RPC) | clients → worker | the `interrupt` closure in `entrypoint` |

The data topics and RPC names are wire contracts shared with the web client; see
`apps/web/src/lib/voice/` for the client side.

## Tests

| Test file | Pins |
|---|---|
| `tests/test_worker_lifecycle.py` | Import-time `prewarm`, server setup hook, connect before RPC, session start and close, bootstrap/connect concurrency, failed bootstrap shutdown. |
| `tests/test_worker_connections.py` | `/turn/start` retry policy, keep-alive, a timeout is not retried, an unreachable backend is not retried. |
| `tests/test_worker_callbacks.py` | API idempotency for turn retry snapshots and finalization. |
| `tests/test_worker_config.py` | Environment defaults and validation, `.env` reads, injected environment precedence, provider credentials. |
| `tests/test_intro_greeting.py` | Full versus short intro marking, interrupted or failed speech, call-start stage logging, greeting ordering. |
| `tests/test_intro_delivery.py` | The API side of intro delivery: bootstrap `intro` shaping and the completed-intro route, not worker speech. |
| `tests/test_worker_budget.py` | Speech reserve before TTS, exhausted budget forwards nothing, tier caps, DeepSeek bound, oversized request stops before reserve. |
| `tests/test_worker_early_reply.py`, `tests/test_preempt.py` | Early reply opening, adoption, retirement, memory-state restore, gated serve, command precedence. |
| `tests/test_worker_commands.py`, `tests/test_worker_command_followups.py` | Command speech and publication, retry, fallback to conversation, resync. |
| `tests/test_worker_timing_stages.py`, `tests/test_worker_turn_metrics.py` | Stage recording, header parsing, request bytes, cache tokens, loop lag, finalize/metrics order and failure isolation. |
| `tests/test_worker_memory_tools.py`, `tests/test_memory_capture.py`, `tests/test_memory_forced_tool.py` | Memory tools, consent arming and resolution, forced memory choice, no save before confirmation. |
| `tests/test_worker_speaking_speed.py` | Snapshot pace reaches TTS. |
| `tests/test_worker_warm.py` | Warm route, rate limit, silent failures, no live metric pollution. |
| `tests/test_worker_authoritative_context.py`, `tests/test_legacy_request.py` | Frozen snapshot replay and legacy snapshot handling. |
| `tests/test_worker_generation_failure.py` | The failure line before any word, no second voice after a word, pass-through on success, stream closing in the opening task (#236). |
| `tests/test_reassurance.py`, `tests/test_speech_budget.py` | Filler timing and stripping, owned turns, budget grants, refusals, carry-over, shutdown. |
| `tests/test_wordle_voice_worker.py`, `tests/test_wordle_worker_tools.py` | Suppression, pending flags and grace, RPC `say`, control messages, tool guards, prose guard, popup state. |
| `tests/test_worker_packaging.py` | Deployment source packaging, not runtime behaviour. |

## Terminology

Plain terms are used in this directory as follows:

- **turn** — one user utterance and its answer. A turn normally starts at the SDK turn hook; an
  early turn can be opened from a final STT segment before it, and ends when the speech handle's
  playout is persisted.
- **turn snapshot** — the frozen request context and policy returned by `/turn/start`, valid for
  one `turn_id`.
- **early turn** — a speculative turn opened from a final STT segment before the SDK turn hook
  runs, so the model can start sooner. It is either adopted by the hook or retired as failed.
- **held reply** — an `EarlyReply` whose provider stream runs immediately but whose output stays
  hidden until the command answer is known and the reply is released.
- **reservation** — one request to charge the shared development-budget ledger for speech
  characters; it is never refunded, it is awaited on the TTS path, and a refusal forwards no text.
  The model is not reserved; its real spend is counted by the API from each turn's usage.
- **reassurance filler** — one of `PHRASES`, spoken once per turn while the reply is slow or before
  a tool result.
- **retired turn** — an early turn closed as `failed` and never finalized again.
- **suppressed message** — a user message answered by the web client, never by the model.
