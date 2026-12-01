# Call lifecycle

This file follows one voice call from worker start to `ctx.shutdown()`: how the process prepares a
voice activity detector, how `entrypoint` builds the job, how the API bootstrap and the room
connection run together, how providers and the `AgentSession` are constructed, how the greeting is
spoken, and how the call ends. Everything here runs once per call or once per worker process, not
per turn. Per-turn work is in [`turn-lifecycle.md`](turn-lifecycle.md).

Source: [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py).

## Process start

The module docstring describes the file as the LiveKit worker, run from the repository root. At
import time:

1. `prewarm(process)` is defined and registered as the `AgentServer` setup hook through
   `server = AgentServer(setup_fnc=prewarm)`.
2. Constants are fixed: `MODEL_RESERVATION_PROVIDERS` (only `deepseek`), `GENERATION_ATTEMPT_SECONDS`,
   `FIRST_EVENT_SECONDS`, `STALE_CONNECTION_ERRORS`, `DECISION_TURN_NOTE`, `FAILED_NOTE`,
   `MODEL_CONTINUATION_TOOLS`, `PENDING_GRACE_SECONDS` and `INTRO_WAIT_SECONDS`.
3. `wordle_commands` loads its command grammar at import; `wordle_tools` fixes the Wordle tool set
   and the deterministic lines.

`prewarm` calls `silero.VAD.load(**vad_load_options(read_worker_environment()))` and stores the
result in `process.userdata["vad"]`. It catches every exception and logs it: the code comment
says "The call loads it then, and fails alone; a worker that cannot start serves nobody."
`entrypoint` falls back to loading the VAD inside the job when `process.userdata` has none.

When the file is executed as a script, `load_dotenv()` runs and `cli.run_app(server)` starts the
worker. Job configuration itself is read later by `read_worker_environment`, which prefers
`os.environ` over the repository `.env` and does not mutate the process environment.

## Call start, in order

```mermaid
sequenceDiagram
    autonumber
    participant LK as LiveKit runtime
    participant EP as entrypoint
    participant API as Internal API
    participant Room as Room
    participant PF as Provider factory
    participant S as AgentSession
    participant A as SarjyAgent

    LK->>EP: job accepted (ctx)
    EP->>EP: record job_accepted_epoch_ms, call_started
    EP->>EP: read_worker_environment, require API_INTERNAL_URL + AGENT_SERVICE_SECRET
    EP->>EP: parse session_id, build headers, create RevealState
    EP->>EP: backend_client(...)
    EP->>API: POST /internal/agent/bootstrap (task)
    EP->>Room: ctx.connect()
    API-->>EP: pipeline, instructions, intro, expires_at
    Room-->>EP: connected
    EP->>PF: build_providers(pipeline, credentials)
    PF-->>EP: stt, llm, tts
    EP->>A: SarjyAgent(...)
    EP->>A: loop_lag.start(), speech_budget.prefill()
    EP->>S: AgentSession(providers, endpointing, vad, conn_options)
    EP->>S: session.on(...), register sarjy.interrupt/sarjy.say, data_received
    EP->>S: session.start(agent, room, close_on_disconnect=False)
    EP->>S: create greeting task (play_greeting)
    EP->>EP: wait on gone (room closed, empty 60 s, or expires_at)
    EP->>S: session.aclose()
    EP->>A: stop_speech_refills(), drain pending
    EP->>EP: ctx.shutdown()
```

The numbered steps in prose:

1. `entrypoint` is the `@server.rtc_session` handler. Its decorator uses
   `os.environ.get("LIVEKIT_AGENT_NAME", "sarjy")`; the comment explains that a local test worker
   registers under its own name so hosted calls never reach it.
2. It records `job_accepted_epoch_ms` and `call_started`, reads the environment, overwrites the
   module-global `FIRST_EVENT_SECONDS` with `first_event_seconds(values)`, and requires
   `API_INTERNAL_URL` and `AGENT_SERVICE_SECRET` through `require_values`.
3. It parses `session_id` from `ctx.job.metadata` and builds three headers: `x-agent-secret`,
   `x-session-id` and `x-room-name`.
4. It creates `RevealState` before anything can receive a control message, then opens
   `backend_client` as an async context.
5. `bootstrap_with_connection` starts `POST /internal/agent/bootstrap` as a task and awaits
   `ctx.connect()`. Whichever finishes first does not wait for the other; the bootstrap response
   is awaited after the room connect.
6. The bootstrap body supplies `pipeline`, `instructions`, `intro` and `expires_at`. `config` is
   `bootstrap["pipeline"]`.
7. `build_providers` builds STT, the one configured LLM and TTS. The session receives that
   mapping; there is no second generation provider.
8. `ConnectionWarmup` starts the API warm route and, when present, the provider connection. The
   comment says to warm before the first turn rather than racing it, and shutdown cancels the
   warm-up with the rest.
9. `SarjyAgent` is built with closures over `reveal` (`wordle_active`), the command classifier
   (`is_command`), `publish_command`, `publish_wordle`, `notify` and the two
   environment-derived options: the reassurance threshold and the preemptive flag.
10. `agent.loop_lag.start()` starts the event-loop lag sampler; `agent.speech_budget.prefill()`
    charges the first speech block so the greeting's first words do not wait for a reservation
    round trip.
11. `AgentSession` receives the providers, the endpointing options, the prewarmed VAD (or a fresh
    load), and `SessionConnectOptions(llm_conn_options=APIConnectOptions(max_retry=0),
    tts_conn_options=APIConnectOptions(max_retry=0))`. The SDK does not retry LLM or TTS
    connections; a failed model attempt is spoken as the honest failure line
    by `SarjyAgent._or_failure_line`.
12. Two session events are bound: `user_input_transcribed` to `agent.note_transcript` and
    `user_state_changed` to `warmup.user_state_changed`.
13. Two RPCs are registered: `sarjy.interrupt`, which awaits `session.interrupt()` and returns
    `"ok"`, and `sarjy.say`, registered by `register_voice_controls` together with the
    `data_received` handler.
14. A `gone` event is created and set by the room's `disconnected` event.
15. `session.start(...)` runs with `record=False` and
    `room_io.RoomOptions(close_on_disconnect=False)`: disconnection does not close the session
    implicitly, the explicit `gone` logic below does. `session_started` is recorded.
16. The greeting task is created and tracked in `agent.pending`.
17. The call waits for `gone`, bounded by the time left before `bootstrap["expires_at"]`.
18. Shutdown closes the session first, then cancels the greeting, stops the loop-lag monitor, stops
    speech refills and prepayments, closes the warm-up, drains `agent.pending`, and calls `ctx.shutdown()`.

### Call-start stages

All stages are milliseconds since the job was accepted, except the first, which is an epoch
timestamp.

| Stage | Recorded when |
|---|---|
| `job_accepted_epoch_ms` | `entrypoint` starts; an absolute epoch in milliseconds. |
| `bootstrap_done` | The bootstrap response was read and raised for status. |
| `session_started` | `session.start(...)` returned. |
| `participant_joined` | `ctx.wait_for_participant()` returned inside `play_greeting`. |
| `greeting_say_called` | `session.say(...)` returned the speech handle. |
| `greeting_done` | The greeting's playout finished. |

`play_greeting` logs the map once through `_log_call_start_stages`, including the `skipped` and
failed paths. `test_intro_greeting.py` pins the one-line log since job accept.

## Call lifetime and shutdown

The `gone` event can be set three ways:

- the room reports `disconnected` (`on_room_disconnected`);
- `watchdog` observes no non-agent remote participant for 60 seconds;
- `asyncio.wait_for(gone.wait(), timeout=remaining)` expires because the bootstrap's session
  `expires_at` has passed.

`watchdog` polls every two seconds. It treats every remote participant whose kind is not
`PARTICIPANT_KIND_AGENT` as a human. When a human appears it clears `empty_since`; when none is
present it starts the clock once and sets `gone` after 60 seconds. The loop awaits
`asyncio.sleep(2)` between checks and exits after setting the event.

Shutdown ordering is deliberate:

1. `session.aclose()` stops the SDK session and its speech.
2. `greeting.cancel()` drops a greeting that is still waiting or playing.
3. `agent.loop_lag.stop()` cancels the sampler.
4. `await agent.stop_speech_refills()` sets `speech_stopped`, clears prepaid state and refusals,
   cancels every speech refill and prepayment, and gathers them. After this point
   `_spawn_refill` refuses to start a new refill and `_prepay_generation` does not start one.
5. `await warmup.aclose()` cancels warm-up tasks.
6. `gather(*agent.pending, return_exceptions=True)` drains finalize, metrics, confirmation and
   greeting tasks. The gather retrieves and discards their exceptions, so a failed background task
   cannot escape the call.
7. `ctx.shutdown()` reports the job closed.

The session lifetime is wrapped in `try/finally` blocks, so an exception during the wait still
runs the same cleanup. A failure before that `try` (configuration, bootstrap, provider
construction, session start) propagates without running this cleanup. `bootstrap_with_connection`
has its own failure path: if `ctx.connect()` or the bootstrap raises, it cancels the bootstrap
task, gathers it, calls `ctx.shutdown()` and re-raises, so a job that cannot bootstrap never
starts a session.

## Greeting

`play_greeting` speaks the deterministic introduction returned by bootstrap. It never starts a
model turn. Its contract:

- With no intro, a non-string text or an empty text it logs the call stages and returns
  `"skipped"`.
- Otherwise it waits at most `INTRO_WAIT_SECONDS` (15) for `ctx.wait_for_participant()`, records
  `participant_joined`, calls `session.say(text, allow_interruptions=True,
  add_to_chat_ctx=False)`, records `greeting_say_called`, awaits `handle.wait_for_playout()` and
  records `greeting_done`.
- `TimeoutError`, `RuntimeError`, `ValueError` and `httpx.HTTPError` return `"not_played"`; the
  stage log still happens in `finally`.
- If the handle was interrupted or carries an exception, it returns `"interrupted"`.
- Only an intro whose `kind` is `"full"` is marked with `POST /internal/agent/intro-played`. A mark
  HTTP failure returns `"mark_failed"`; a one-line greeting is never marked. So the full intro is
  marked seen only after it played to the end, and an interrupted or failed one plays again on the
  next call.
- Because the text is spoken through the session, it passes through `SarjyAgent.tts_node` and is
  charged to the same speech budget as any reply, and LiveKit exposes it in captions.

The greeting task is added to `agent.pending` and removed by a done callback. Its return string is
used by tests and logs; `entrypoint` does not branch on it.

## Configuration read at call start

`entrypoint` and its helpers read these values through `config.py`:

| Key | Used by | Rule |
|---|---|---|
| `API_INTERNAL_URL`, `AGENT_SERVICE_SECRET` | `entrypoint` | Required; a missing value fails the job before a session exists. |
| `DEEPGRAM_API_KEY` and the primary provider key | `provider_credentials` | Required for the selected LLM provider. |
| `ENDPOINTING_MIN_DELAY_SECONDS`, `ENDPOINTING_MAX_DELAY_SECONDS` | `endpointing_kwargs` | Both or neither; range checked in `endpointing`. |
| `GENERATION_FIRST_EVENT_SECONDS` | `first_event_seconds` | Default 2.5; outside 0.5–30 raises and fails the job. |
| `PREEMPTIVE_GENERATION` | `preemptive_generation` | Only `1` or `true` (casefolded) enables early turns. |
| `VAD_MIN_SILENCE_SECONDS` | `vad_load_options` | Unset or unusable keeps the plugin default. |
| `REASSURANCE_AFTER_SECONDS` | `reassurance_seconds` | Default 1.6; invalid or above 10 disables fillers (0). |
| `DEEPGRAM_API_HOST` | `deepgram_host` via `provider_credentials` | Unset keeps the default host; only the global or EU host is accepted, anything else fails the job. |
| `EARLY_MEMORY_TOOL` | `early_memory_tool` | Off by default; `1` or `true` holds the forced memory call during the end-of-turn wait. |
| `MEMORY_BACKGROUND_SAVE` | `background_memory_save` | Off by default; `1` or `true` finishes Automatic-mode saves after the reply. |
| `SPECULATIVE_START` | `speculative_start` | Off by default; `1` or `true` starts the model from the predicted request while `/turn/start` runs. |
| `LIVEKIT_AGENT_NAME` | the `rtc_session` decorator | Defaults to `sarjy`. |

Pipeline values read later: `pipeline["llm"]["provider"]`, `pipeline["tts"]["voice_id"]` and the
`model_request` block of each turn snapshot.

## Call-start symbol table

### Setup and I/O

| Symbol | What it does | Inputs → outputs | Invariants and failure handling |
|---|---|---|---|
| `prewarm` | Loads the Silero VAD for the worker process. | `process` → `None` | Sync setup hook; writes `process.userdata["vad"]`; every exception is logged and swallowed so a VAD load failure cannot stop the worker. |
| `backend_client` | Builds the HTTP client for the internal API. | base URL, headers → `httpx.AsyncClient` | Timeout 15 s with 5 s connect; `TracedTransport` around `AsyncHTTPTransport(retries=0, limits=KEEPALIVE_LIMITS)`; keep-alive is 50 s, longer than between turns and shorter than a server idle close. |
| `bootstrap_with_connection` | Runs the API bootstrap and the room connect concurrently. | `ctx`, client, stages, call start → bootstrap `Response` | Starts the POST as a task, awaits `ctx.connect()`, then awaits the response; on `BaseException` cancels the task, gathers it, calls `ctx.shutdown()` and re-raises. |
| `_record_call_stage` | Stores one elapsed call-start stage. | stages map, name, call start → `None` | No-op when either the map or the start is `None`; value is `elapsed_ms(call_started, perf_counter())`. |
| `_log_call_start_stages` | Emits the call-start log line. | stages map → `None` | No-op on `None`; logs `call_start_stages <sorted json>` with the stages as `extra` fields. |
| `play_greeting` | Speaks the intro and marks a full intro seen. | session, client, intro, `wait_for_user`, optional stages and call start → status string | Waits at most 15 s for a participant; never raises for speech, timeout or mark failures; logs stages once in `finally`; the text is budgeted through `tts_node`. |

### `entrypoint` and its nested callbacks

| Symbol | What it does | Inputs → outputs | Invariants and side effects |
|---|---|---|---|
| `entrypoint` | Assembles and runs one call. | `JobContext` → `None` | Sets the module-global `FIRST_EVENT_SECONDS`; client I/O lives inside `async with backend_client(...)`; the session lifetime is wrapped in `finally`. |
| `notify` (nested) | Publishes a user-visible error code. | code string → `None` | Reliable data on `sarjy.error`, payload `{"code": code}`. Called for memory-save and budget failures. |
| `interrupt` (nested) | RPC `sarjy.interrupt`. | `RpcInvocationData` → `"ok"` | Awaits `session.interrupt()`; the handler performs no caller-identity check. |
| `on_room_disconnected` (nested) | Room `disconnected` handler. | any args → `None` | Sets `gone`; ignores its arguments. |
| `watchdog` (nested) | Closes a room that has no humans. | none → `None` | Polls every 2 s; ignores agent participants; 60 s empty before `gone.set()`; returns after setting it. |
| `bootstrap_call` (nested in `bootstrap_with_connection`) | Performs the bootstrap POST. | none → `Response` | Raises on a non-2xx response; records `bootstrap_done` before returning. |

## Call-start gotchas

- **Bootstrap and connect share a failure.** A failed bootstrap after a successful connect still
  shuts the job down; the room is never left half-open.
- **The room event does not close the session.** `close_on_disconnect=False` leaves closing to the
  explicit `gone` wait and the shutdown sequence.
- **The greeting is not a turn.** It uses `session.say` with `add_to_chat_ctx=False`, so it never
  appears in the model context. It is still budgeted and captioned.
- **A call can outlive its last human participant by 60 seconds and no longer.** The watchdog is the
  only empty-room rule; the bootstrap `expires_at` is an independent upper bound.
- **The VAD can load inside the job.** `prewarm` may have failed, in which case `entrypoint` loads
  it inline. The inline load raises into the job if it fails there.
- **`entrypoint` mutates a module global.** `FIRST_EVENT_SECONDS` is overwritten per job because the
  deadline is configuration, and tests monkeypatch it. Readers of the value in `_stream_attempt`
  see the value set by the job that is running.

## Tests

`tests/test_worker_lifecycle.py` pins the import-time server and setup hook, the ordering of
connect before RPC registration, session start and close, the concurrent bootstrap and connect,
and the failed-bootstrap shutdown. `tests/test_intro_greeting.py` pins the greeting and the
call-start stage log; `tests/test_intro_delivery.py` pins the API's intro-delivery contract that
shapes the bootstrap `intro`. `tests/test_worker_connections.py` pins the HTTP client's keep-alive
and retry boundary. `tests/test_worker_config.py` pins the environment rules.
`tests/test_worker_warm.py` pins the warm-up behaviour. `tests/test_worker_callbacks.py` pins API
idempotency for turn retries and finalization.
