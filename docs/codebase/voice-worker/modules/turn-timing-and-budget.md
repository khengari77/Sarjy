# Turn timing and budget

This area covers the helpers that decide when the worker speaks and what it may spend:
[`speech_budget.py`](../../../../services/voice-agent/speech_budget.py) hands out prepaid TTS
characters, [`endpointing.py`](../../../../services/voice-agent/endpointing.py) builds the single
`turn_handling` mapping, [`warm.py`](../../../../services/voice-agent/warm.py) warms the backend and
provider connections when the user starts speaking,
[`loop_lag.py`](../../../../services/voice-agent/loop_lag.py) measures how late the shared event
loop wakes up, [`turn_metrics.py`](../../../../services/voice-agent/turn_metrics.py) converts SDK
timings into the metrics payload, and
[`reassurance.py`](../../../../services/voice-agent/reassurance.py) inserts at most one short
filler while a reply is slow. `speech_budget.py` and `reassurance.py` run on the per-turn path,
`endpointing.py` and `warm.py` run on the call-start path, and `turn_metrics.py` and `loop_lag.py`
feed diagnostics around the turn. None of them opens a database connection.

## `speech_budget.py`

### Purpose

`SpeechBudget` hands out prepaid TTS characters for one call. It grants characters in blocks ahead
of use, hands out only characters the durable ledger has already granted, and halves its block
size after the ledger refuses a grant because the daily allowance is exhausted.

The module docstring states the invariant: "characters handed out by `take` never exceed characters
the durable ledger has already granted. Grants are charged before use and never refunded; what one
reply does not use stays available to the next reply of the same call."

### Where it sits

`SarjyAgent.__init__` constructs one `SpeechBudget` per call with three callbacks:
`_reserve_speech` posts a reservation to the API, `_report_reservation` publishes a budget error
to the room, and `_spawn_refill` tracks the task and refuses to start after shutdown.
`entrypoint` calls `prefill()` before the greeting so the first words do not wait for a reservation
round trip. `tts_node` calls `take` for every text part before forwarding it to the TTS provider.
The module itself performs no I/O; the callbacks do.

### Walkthrough

`prefill` starts a first full-block grant only when nothing is available, the block size is not
zero, and no refill is running. Characters it grants and the reply does not use stay for the next
reply of the same call.

`take(wanted, report=True)` rejects `wanted < 1` with `ValueError("SPEECH_CHARACTERS_REQUIRED")`.
It computes `needed = min(wanted, SMALLEST_BLOCK)`, then blocks only while `_available` is zero:
it starts or joins one refill and uses `await asyncio.wait({refill})` rather than `await refill`.
The comment explains the choice: an interrupted reply leaves the charged refill running, and the
next reply can use its grant. A cancelled refill raises
`RuntimeError("SPEECH_REFILL_CANCELLED")`; a successful refill loops again; a 429 is retried while
`_refused > needed`, because a smaller request may still fit the tail of the allowance. Any other
failure is reported once (only when `report` is true and the error is an `httpx.HTTPStatusError`)
and re-raised. When characters are available, `take` spends `min(wanted, _available)`, decrements,
and returns the count; below `LOW_WATER` with a still-full `BLOCK` it speculatively starts another
full-block grant.

`_start_refill(size)` returns the live refill when one exists, otherwise spawns `_grant(size)`
through the injected `spawn` callback. `_grant` awaits the reservation; on a 429 it records the
refused size, halves `_block` (setting it to 0 when the half is below `SMALLEST_BLOCK`), and
re-raises; on success it adds the size to `_available`.

```mermaid
flowchart TD
    A["take(wanted)"] --> B{"wanted below one?"}
    B -- yes --> B1["ValueError SPEECH_CHARACTERS_REQUIRED"]
    B -- no --> C{"_available above zero?"}
    C -- no --> D["_start_refill(_block or needed)"]
    D --> E["await asyncio.wait({refill})"]
    E --> F{"refill cancelled?"}
    F -- yes --> F1["RuntimeError SPEECH_REFILL_CANCELLED"]
    F -- no --> G{"refill error?"}
    G -- no --> C
    G -- yes --> H{"429 and _refused exceeds needed?"}
    H -- yes --> C
    H -- no --> I{"report and HTTPStatusError?"}
    I -- yes --> J["await report(error)"]
    I -- no --> K["raise error"]
    J --> K
    C -- yes --> L["spend min(wanted, _available)"]
    L --> M{"_available below LOW_WATER and _block equals BLOCK?"}
    M -- yes --> N["_start_refill(BLOCK)"]
    M -- no --> O["return spent"]
    N --> O
```

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `BLOCK` | `Final = 160` | One grant covers most replies. |
| `LOW_WATER` | `Final = 64` | A speculative refill starts while this much is still unspent. |
| `SMALLEST_BLOCK` | `Final = 20` | Below this, the remaining allowance is requested in exactly the size the text needs. |
| `_exhausted` | `(exc: BaseException) -> bool` | True only for an `httpx.HTTPStatusError` with status `429`. |
| `SpeechBudget` | `SpeechBudget(reserve, report, spawn)` | Holds `_available`, one `_refill` task, `_refused`, `_block`; `reserve` is `Callable[[int], Awaitable[None]]`, `report` is `Callable[[httpx.HTTPStatusError], Awaitable[None]]`, `spawn` is `Callable[[Coroutine], asyncio.Task]`. |
| `SpeechBudget.prefill` | `() -> None` | Starts the first grant if nothing is available, the block is non-zero and no live refill exists. |
| `SpeechBudget.take` | `async (wanted: int, *, report: bool = True) -> int` | Returns between 1 and `wanted` granted characters; waits only when none are available. Raises `SPEECH_CHARACTERS_REQUIRED`, `SPEECH_REFILL_CANCELLED`, or the reservation error. |
| `SpeechBudget._start_refill` | `(size: int) -> asyncio.Task` | Spawns `_grant(size)` only when no live refill exists; returns the existing or spawned task. |
| `SpeechBudget._grant` | `async (size: int) -> None` | Awaits `reserve(size)`; on 429 records `_refused`, halves `_block` (0 below `SMALLEST_BLOCK`), and re-raises; on success adds the size to `_available`. |

### Callers in `main.py`

- `SarjyAgent.__init__` creates the object with `self._reserve_speech`,
  `self._report_reservation` and `self._spawn_refill`.
- `entrypoint` calls `agent.speech_budget.prefill()` before the greeting.
- `tts_node` calls `await self.speech_budget.take(len(part), report=not filler)` and forwards
  `part[:covered]`, looping for the remainder. `report=False` for a reassurance filler, so a
  refused filler is dropped silently while the real answer still reports.
- `_reserve_speech` posts the reservation through `_send_reservation` and awaits it; `_report_reservation`
  publishes `DAILY_BUDGET_EXHAUSTED` for a 429 and `BUDGET_SERVICE_UNAVAILABLE` otherwise.
- `_spawn_refill` refuses to start after shutdown with `RuntimeError("SPEECH_STOPPED")` and tracks
  the task; `stop_speech_refills` cancels outstanding refills.

### Invariants and failure handling

- A grant is charged before the text reaches the provider; nothing is refunded. The block only
  shrinks after a refusal and never grows within a call, so the tail of a day's allowance costs a
  few requests rather than one request per streamed piece.
- `take` returns a prefix of the granted characters, so the caller can forward that prefix and ask
  again for the rest. It never returns more than the text asked for.
- `asyncio.wait` isolates the refill from the reply's cancellation. An interrupted reply's refill
  may already be charged and remains usable by the next reply.
- A 429 is retried only while the refused size is larger than `needed`; this lets a smaller tail
  request fit without shrinking the block again. Non-429 errors are reported once and re-raised,
  never retried.
- Only text that was really needed reports a failure: silent refills are retrieved by
  `SarjyAgent._spawn_refill` and ignored until a `take` needs them. A cancelled refill becomes
  `SPEECH_REFILL_CANCELLED` for the waiting `take`.
- `prefill` does not start a grant when `_block` is 0, so an exhausted call does not keep asking.

### Tests

`tests/test_speech_budget.py` pins the invariant as a property (forwarded text is an in-order
prefix of the grant), prefill, silent refusals, the low-water refill, an interrupted wait, a shared
refill, tail requests, shutdown, and no reservation after shutdown.
`tests/test_worker_budget.py` pins that TTS refuses before text reaches the provider.

## `endpointing.py`

### Purpose

`endpointing.py` builds the one `turn_handling` keyword passed to `AgentSession` from the worker's
environment values, including the opt-in preemptive-generation options and the optional endpointing
delay pair.

### Where it sits

`main.entrypoint` splats `endpointing_kwargs(values)` into `AgentSession` next to the provider
objects. It is on the call-start path, not the per-turn path. It calls
`config.preemptive_generation` and has no I/O.

The module docstring records the constraint that shapes the whole module: once `turn_handling` is
passed, the SDK ignores every legacy keyword argument (`preemptive_generation=`,
`min_endpointing_delay=` and similar), so passing a legacy keyword next to `turn_handling` is a
silent no-op. Every turn-handling choice therefore lives in this one mapping.

The mapping sets no `turn_detection`, so the session uses the SDK default, `inference.TurnDetector()`.
On LiveKit Cloud that is the hosted multimodal end-of-turn model.

- **When it is unsure.** If its probability is under the calibrated `unlikely_threshold`, the session
  waits `max_delay` instead of `min_delay`. That maximum wait is what `ENDPOINTING_MAX_DELAY_SECONDS`
  bounds (1.0 s on the hosted worker since 1 Dec).
- **What it reads.** From livekit-agents 1.8.12 the SDK sends the model the agent's last message and the
  user's turn length with the audio. LiveKit's model uses them for short replies. Earlier versions sent
  audio only.

### Walkthrough

`endpointing_kwargs` always returns `{"turn_handling": {"preemptive_generation": ...}}`, choosing
`PREEMPTIVE_ON` when `preemptive_generation(values)` is true and `PREEMPTIVE_OFF` otherwise. It
reads both delay variables; when both are blank it returns the mapping without an `endpointing`
key, leaving the SDK defaults intact. When exactly one is set it raises, because the SDK defaults
depend on the turn detector in use (the comment names 0.3/2.5 with the streaming detector), so a
half-set pair cannot be checked against them. Both values are parsed by `_parse_delay`, checked for
`min_delay <= max_delay`, then range-checked by `_require_range` against 0.05–6.0 seconds.

Preemptive generation stays opt-in. The docstring explains that the worker adopts an early reply
only when the final transcript matches, so a speculative turn cannot create a second user turn per
utterance.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `MIN_DELAY_KEY` | `"ENDPOINTING_MIN_DELAY_SECONDS"` | Environment key for the lower delay. |
| `MAX_DELAY_KEY` | `"ENDPOINTING_MAX_DELAY_SECONDS"` | Environment key for the upper delay. |
| `LOWEST_DELAY_SECONDS` | `0.05` | Smallest accepted delay. |
| `HIGHEST_DELAY_SECONDS` | `6.0` | Largest accepted delay. |
| `EndpointingOptions` | `TypedDict` (`min_delay`, `max_delay`) | The nested `endpointing` mapping. |
| `PreemptiveGenerationOptions` | `TypedDict` (`enabled`, `preemptive_tts`, `max_retries`, `max_speech_duration`) | The nested preemptive-generation mapping. |
| `TurnHandlingOptions` | `TypedDict` (`endpointing`, `preemptive_generation`) | The value under `turn_handling`. |
| `EndpointingKwargs` | `TypedDict` (`turn_handling`) | The keyword mapping returned to `AgentSession`. |
| `PREEMPTIVE_ON` | mapping | `{"enabled": True, "preemptive_tts": False, "max_retries": 1, "max_speech_duration": 8.0}`. |
| `PREEMPTIVE_OFF` | mapping | `{"enabled": False}`. |
| `endpointing_kwargs` | `(values: Mapping[str, str]) -> EndpointingKwargs` | Always returns a `turn_handling` mapping; adds `endpointing` only when both delay variables are set. Raises on a half pair, a non-number, `min_delay > max_delay`, or an out-of-range delay. |
| `_parse_delay` | `(name: str, raw: str) -> float` | `float(raw)`; on `ValueError` raises `ValueError(f"{name} must be a number of seconds, got {raw!r}")`. |
| `_require_range` | `(name: str, value: float) -> None` | Raises when `value` is outside `LOWEST_DELAY_SECONDS`–`HIGHEST_DELAY_SECONDS`. |

### Callers in `main.py`

- `entrypoint` calls `endpointing_kwargs(values)` when constructing `AgentSession`, together with
  the provider objects, the VAD, and `SessionConnectOptions(llm_conn_options=..., tts_conn_options=...)`.
  The VAD options come separately from `config.vad_load_options`.

### Invariants and failure handling

- The delay pair is both-or-neither. A half pair raises with "Set both ... or neither" rather than
  guessing the SDK's detector-dependent defaults.
- `min_delay > max_delay` raises before the range check, so the message names the relationship, not
  a range.
- Both delays share the 0.05–6.0 range; a non-numeric value raises with the variable name.
- Both unset leaves the SDK endpointing defaults untouched while preemptive generation is still
  explicitly enabled or disabled.
- Preemptive options are copied (`dict(PREEMPTIVE_ON if ... else PREEMPTIVE_OFF)`) so the module
  constants are never mutated by the session.

### Tests

`tests/test_endpointing.py` pins the returned mapping, the both-or-neither rule, range and
non-numeric errors, that the default session sees `enabled: False`, and (via AST) that `main.py`
passes no legacy turn keyword next to `turn_handling`. `tests/test_preempt.py` pins the
`PREEMPTIVE_GENERATION=1` mapping.

## `warm.py`

### Purpose

`ConnectionWarmup` is a fire-and-forget warm-up of the backend and the provider connection when the
user starts speaking, rate limited per session. It keeps connection setup off the first-token path
without spending tokens or creating a turn.

The module docstring explains why speech start is the trigger: it is the last moment before a turn,
so touching the backend and the provider connection there keeps their setup off the first-token
path; every attempt is best effort, rate limited per session, spends no tokens and creates no turn.

### Where it sits

`main.entrypoint` constructs `ConnectionWarmup(backend, providers.get("llm"))`, registers
`warmup.aclose` as a shutdown callback, calls `warmup.start()` before the first turn, and attaches
`warmup.user_state_changed` to the LiveKit `user_state_changed` session event. `entrypoint` also
awaits `warmup.aclose()` in its own `finally`. The backend request goes to the API's
`/internal/agent/warm`; provider warm-up is `llm.warm_connection` when the LLM exposes it (the
DeepSeek client built by `provider_factory` does).

### Walkthrough

`user_state_changed` reads `event.new_state` and compares `getattr(state, "value", state) ==
"speaking"`; only then does it call `warm_if_due`. `warm_if_due` compares the injected monotonic
clock with `_last` and returns when the interval has not elapsed; otherwise it records `_last` and
starts a warm-up. `start` warms immediately without touching `_last`, so the startup warm does not
suppress the first speaking warm.

`_start` creates the `_warm` task, tracks it in `tasks`, and discards it on completion. `_warm`
gathers `_warm_backend` and `_warm_provider` with `return_exceptions=True`; each side has its own
`try` and debug log. `_warm_backend` posts `WARM_PATH` and closes the response. `_warm_provider`
returns when the LLM has no `warm_connection`, otherwise awaits it. `aclose` cancels every tracked
task and gathers them with `return_exceptions=True`.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `WARM_INTERVAL_SECONDS` | `20.0` | Default per-session rate limit. |
| `WARM_PATH` | `"/internal/agent/warm"` | Backend route touched by the warm-up. |
| `ConnectionWarmup` | `ConnectionWarmup(backend, llm=None, *, interval=WARM_INTERVAL_SECONDS, clock=time.monotonic)` | Raises `ValueError("interval must be positive")` for `interval <= 0`; exposes `tasks: set[asyncio.Task[None]]`. |
| `ConnectionWarmup.user_state_changed` | `(event: Any) -> None` | Session hook; calls `warm_if_due` only when the user's state is `"speaking"`. |
| `ConnectionWarmup.warm_if_due` | `() -> None` | Skips when `_last` is set and `now - _last < interval`; otherwise records `_last` and starts a warm-up. |
| `ConnectionWarmup.start` | `() -> None` | Warms immediately, without setting `_last`; intended for call start. |
| `ConnectionWarmup._start` | `() -> None` | Creates the `_warm` task, adds it to `tasks`, and discards it on done. |
| `ConnectionWarmup._warm` | `async () -> None` | Gathers both warm-up sides with `return_exceptions=True`; debug-logs an outer failure. |
| `ConnectionWarmup._warm_backend` | `async () -> None` | Posts `WARM_PATH`, closes the response, swallows and debug-logs exceptions. |
| `ConnectionWarmup._warm_provider` | `async () -> None` | Calls `llm.warm_connection()` when present; swallows and debug-logs exceptions. |
| `ConnectionWarmup.aclose` | `async () -> None` | Cancels every tracked task and gathers them with `return_exceptions=True`. |

### Callers in `main.py`

- `entrypoint` constructs the object with the call's `backend` client and the primary LLM.
- `ctx.add_shutdown_callback(warmup.aclose)` and the final `await warmup.aclose()` both close it.
- `warmup.start()` runs once at call start.
- `session.on("user_state_changed", warmup.user_state_changed)` connects the speaking trigger.

### Invariants and failure handling

- No exception escapes a warm-up: backend and provider failures are debug-logged, because a warm-up
  is never a reason to fail or delay a turn.
- The rate limit is per `ConnectionWarmup` instance, i.e. per call; `start` deliberately bypasses
  it without setting `_last`.
- Provider warm-up runs only when the LLM exposes `warm_connection`; `provider_factory` sets it only
  on a DeepSeek LLM that owns its HTTP client.
- The backend warm call is a bare `POST` with no body; it does not create a turn or spend provider
  tokens.
- `aclose` does not re-raise task errors (`return_exceptions=True`), so shutdown is not blocked by a
  failed warm-up.

### Tests

`tests/test_worker_warm.py` pins the backend route, the 20-second limit, the startup warm,
swallowed failures, and provider warm-up state isolation.

## `loop_lag.py`

### Purpose

`LoopLagMonitor` measures how late the worker's event loop wakes up. A turn's audio, provider
streams, TTS and tool calls all share that one loop, so a late wake-up is a latency cause that no
provider metric shows.

### Where it sits

`SarjyAgent.__init__` creates one monitor per call. `entrypoint` starts it after the agent is
built and stops it during shutdown; `compile` calls `take()` to start a turn's measurement window;
`_stream_attempt` reads `worst_ms()` in its `finally`. The module is pure timing and has no I/O.

### Walkthrough

`start` creates `_run` only when there is no live task. `_run` sleeps for `INTERVAL_SECONDS` and,
after waking, records `max(worst, elapsed - INTERVAL_SECONDS)`; the overshoot is the lag. `worst_ms`
returns the current worst lag in whole milliseconds capped at `MAX_LAG_MS`, or `None` when the
monitor is not running; it does not reset. `take` returns the worst lag since the previous `take`
and resets `worst` to `0.0`. `stop` cancels the task without awaiting it.

`worst_ms` is non-destructive because `_stream_attempt` samples it inside a `finally` and must not
consume another caller's window; `take` is the explicit per-turn reset.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `INTERVAL_SECONDS` | `0.02` | Sleep step of the monitor. |
| `MAX_LAG_MS` | `120_000` | Cap because the metrics API rejects larger values. |
| `LoopLagMonitor` | `LoopLagMonitor()` | Holds `worst: float` and `task: asyncio.Task \| None`. |
| `LoopLagMonitor.start` | `() -> None` | Creates `_run` when no live task exists. |
| `LoopLagMonitor._run` | `async () -> None` | Forever: sleep `INTERVAL_SECONDS`, then record the overshoot in `worst`. |
| `LoopLagMonitor.worst_ms` | `() -> int \| None` | Worst lag since the last `take()`, capped, or `None` when not running; does not reset. |
| `LoopLagMonitor.take` | `() -> int` | Worst lag since the previous call in whole milliseconds, capped, then resets `worst` to `0.0`. |
| `LoopLagMonitor.stop` | `() -> None` | Cancels the task; it does not await it. |

### Callers in `main.py`

- `SarjyAgent.__init__` creates `self.loop_lag = LoopLagMonitor()`.
- `entrypoint` calls `agent.loop_lag.start()` before the session starts and
  `agent.loop_lag.stop()` during shutdown.
- `compile` calls `self.loop_lag.take()` with the comment that this turn's window starts there, not
  at the end of the last reply.
- `_stream_attempt` records `loop_lag_ms` from `lag.worst_ms()` in its `finally`.

### Invariants and failure handling

- `worst_ms` returns `None` when there is no live task, so a stopped monitor contributes no metric
  rather than a zero that looks measured.
- Values are capped at `MAX_LAG_MS`.
- `stop` cancels synchronously and does not gather; the module does not own an awaitable shutdown
  hook, and shutdown must not wait on the monitor.
- `take` and `worst_ms` read the same `worst` value, so a sample and a reset cannot disagree.

### Tests

`tests/test_worker_timing_stages.py` includes a test that the monitor sees a blocked loop and
resets on `take`.

## `turn_metrics.py`

### Purpose

`turn_metrics.py` converts one turn's SDK timing metrics and the worker's stage map into the exact
payload that `/internal/agent/turn/metrics` accepts. It is pure conversion and collection with no
I/O.

### Where it sits

`main.SarjyAgent._send_turn_metrics` calls `build_payload` and `assistant_metrics` after a reply's
playout is persisted; `_record_stage`, `_record_offset`, `_record_early_chunk` and
`_record_call_stage` use `elapsed_ms` while the turn runs. The module is not on the first-audio
path.

### Walkthrough

`_seconds_to_ms` is the single gate for every timing value. It drops `bool` (because Python `bool`
is an `int`), non-numeric values, non-finite values, negative values, and rounded values above
`MAX_METRIC_MS`; otherwise it returns `round(value * 1000)`. `elapsed_ms` subtracts two
`perf_counter` values and passes the difference through the same gate. `metric_ms` reads one key
from an SDK metrics mapping.

`assistant_metrics` walks the chat items and returns the metrics mapping of the first assistant
item that has a non-empty mapping, because "first audio is what the user waits for" (docstring).
It returns `{}` when none exists.

`build_payload` maps the SDK's names to the API's names: `transcription_delay` -> `stt_ms`,
`end_of_turn_delay` -> `eot_ms`, `llm_node_ttft` -> `llm_ttft_ms`, `tts_node_ttfb` -> `tts_ttfb_ms`,
`e2e_latency` -> `ttfa_ms`. The `stages` field keeps only names in `STAGE_FIELDS` whose value is
not `None`, so an unmeasured stage is omitted rather than sent as null.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `MAX_METRIC_MS` | `120_000` | Values above this are dropped because the metrics API rejects them. |
| `STAGE_FIELDS` | tuple of 34 stage names | Allowlist for the `stages` payload: turn start, command, reserves, model first chunk, release wait, reassurance, first answer, the timestamped `t_*` stages, tool, TTS, prompt-cache counters, request bytes, provider phases, loop lag and prefix prediction. |
| `TurnStages` | `TypedDict`, `total=False` | The same names, each `int \| None`. |
| `TurnMetricsPayload` | `TypedDict` | `turn_id`, `stt_ms`, `eot_ms`, `llm_ttft_ms`, `tts_ttfb_ms`, `ttfa_ms`, `stages: dict[str, int]`, optional `usage_calls: list[dict[str, int]]`. |
| `_seconds_to_ms` | `(value: object) -> int \| None` | Drops `bool`, non-numeric, non-finite, negative and over-cap values; otherwise converts seconds to whole milliseconds. |
| `elapsed_ms` | `(started: float, ended: float) -> int \| None` | `_seconds_to_ms(ended - started)`. |
| `metric_ms` | `(metrics: Mapping[str, object], key: str) -> int \| None` | `_seconds_to_ms(metrics.get(key))`. |
| `assistant_metrics` | `(chat_items: Iterable[object]) -> Mapping[str, object]` | First assistant item with a non-empty mapping `metrics`; otherwise `{}`. |
| `build_payload` | `(turn_id: str, *, user_metrics, assistant_metrics, stages, usage_calls=()) -> TurnMetricsPayload` | Maps the five top-level SDK metrics and filters `stages` through `STAGE_FIELDS`, dropping `None`. Adds `usage_calls` (each reduced to `prompt` and `completion`, at most 16) only when there is at least one. |

### Callers in `main.py`

- `_record_stage` and `_record_offset` call `elapsed_ms` for every stage they record.
- `_record_early_chunk` calls `elapsed_ms(early.started, early.first_item_at)`.
- `_record_call_stage` calls `elapsed_ms(call_started, time.perf_counter())` for call-start stages.
- `_send_turn_metrics` calls `build_payload(turn_id, user_metrics=..., assistant_metrics=assistant_metrics(handle.chat_items), stages=stages)`
  and posts the result to `/internal/agent/turn/metrics` with a two-second timeout.

### Invariants and failure handling

- Anything unmeasured becomes `None`; the top-level fields accept null and the stage map omits the
  key entirely.
- Booleans are rejected explicitly because `bool` is a subclass of `int`; without that check a
  `True` would be reported as one millisecond.
- Negative and over-120-second values are dropped rather than sent to an API that rejects them.
- The first assistant item is used because it is the one whose audio the user waited for; later
  continuation items may have different timings.
- The module has no side effects, so a metrics conversion failure cannot alter a turn.

### Tests

`tests/test_worker_turn_metrics.py` pins the payload mapping, invalid values, the route round trip,
deduplication and per-turn isolation; `tests/test_worker_timing_stages.py` pins that the stage names
match the API schema.

## `reassurance.py`

### Purpose

`ReassuranceTimer` and `with_reassurance` speak at most one short deterministic filler per turn
when the first real model chunk is late or is a tool call. A filler never counts as the answer and
is stripped from the persisted turn.

### Where it sits

`SarjyAgent.__init__` creates the timer with `config.reassurance_seconds`. `on_user_turn_completed`
calls `begin` after `compile`; `_serve` calls `begin_if_missing`, `started_at`, and wraps the reply
stream with `with_reassurance`; `_reassurance_allowed` decides whether a filler is allowed at all;
`tts_node` uses `PHRASES` to recognize a filler part so a refused filler is not reported as a real
answer. `finish` is called when a turn ends, and `_without_leading_filler` removes the recorded
filler from the persisted text. The module produces LiveKit chat chunks; it has no API or database
access.

### Walkthrough

`ReassuranceTimer` stores the hook's `perf_counter` start per turn, the set of turns that already
fired a filler, and the set of turns that produced a real chunk. `threshold <= 0` is stored as
`0.0`, which disables the timer because `can_fire` requires `threshold > 0`. `remaining` returns
the seconds left before the threshold, never negative, or `None` for an unknown turn. `fire` marks
the turn when `can_fire` is true and returns the next phrase from `PHRASES` in round-robin order;
`answered` records that a real chunk was yielded; `finish` clears all three per-turn entries.

`with_reassurance` first checks `allowed` and `timer.can_fire`. When either is false it delegates to
`_passthrough`, which forwards the reply, marks `answered` and calls `on_answer` on the first item,
and closes the reply in `finally`. Otherwise it creates a one-slot queue and a `_pump` task. The
docstring explains the pump: "One pump task owns `reply` from its first step to its close, because
an async generator, its ContextVars and its timeouts belong to the task that drives them. The
consumer only waits on a queue, so a late first chunk can be raced against the timer without ever
moving the generator between tasks."

The consumer waits for the first item up to `timer.remaining(turn_id)`. A timeout fires a filler
and then waits for the real item. When the item arrives, `_DONE` ends the turn; a tool call whose
name is not in `WORDLE_TOOL_NAMES` fires a filler before it, so the user hears something while the
tool runs. The consumer marks the turn answered, calls `on_answer`, yields the first item and then
the rest of the queue. Its `finally` cancels the pump and gathers it, which closes the reply in the
pump's own task. `_next` re-raises an error that `_pump` queued.

`has_tool_call` returns true when any tool call name is not in `WORDLE_TOOL_NAMES`; no calls means
false. The application speaks Wordle and memory-consent results itself, so a filler before those
would precede deterministic speech. `filler_chunk` wraps the phrase in an `llm.ChatChunk` with a
trailing space and a fresh UUID.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `PHRASES` | `Final = ("One moment.", "Let me check that.", "Just a second.", "Give me a moment.")` | The filler phrases, rotated in order. |
| `WORDLE_TOOL_NAMES` | `Final` frozenset | Tools whose result the application speaks itself: `play_wordle`, `submit_wordle_guess`, `wordle_status`, `reset_wordle`, `close_wordle`, `propose_memory`, `propose_forget`. |
| `ReassuranceTimer` | `ReassuranceTimer(threshold: float)` | Stores `threshold` (0 when not positive), `_starts`, `_fired`, `_answered`, and the phrase index. |
| `ReassuranceTimer.begin` | `(turn_id: str, started: float) -> None` | Records the turn's clock start, overwriting any previous value. |
| `ReassuranceTimer.begin_if_missing` | `(turn_id: str, started: float) -> None` | `setdefault`, so an existing start is kept. |
| `ReassuranceTimer.started_at` | `(turn_id: str) -> float \| None` | Start time or `None`. |
| `ReassuranceTimer.can_fire` | `(turn_id: str) -> bool` | `threshold > 0` and the turn has started, has not fired and has not been answered. |
| `ReassuranceTimer.remaining` | `(turn_id: str) -> float \| None` | `max(0, threshold - (perf_counter - started))`; `None` when the turn is unknown. |
| `ReassuranceTimer.fire` | `(turn_id: str) -> str \| None` | When allowed, marks the turn fired and returns the next phrase in round-robin order; otherwise `None`. |
| `ReassuranceTimer.answered` | `(turn_id: str) -> None` | A real chunk was yielded; this turn may never receive a filler. |
| `ReassuranceTimer.finish` | `(turn_id: str) -> None` | Clears the start, fired and answered entries for the turn. |
| `filler_chunk` | `(text: str) -> llm.ChatChunk` | `ChatChunk(id=str(uuid4()), delta=ChoiceDelta(content=text + " "))`. |
| `has_tool_call` | `(chunk: Any) -> bool` | True when any `delta.tool_calls[*].name` is not in `WORDLE_TOOL_NAMES`; no calls means False. |
| `_passthrough` | `async (reply, timer, turn_id, on_answer)` | Forwards the reply; on the first item marks answered and calls `on_answer`; closes the reply in `finally`. |
| `_pump` | `async (reply, queue) -> None` | Drains the reply into the queue as `(item, None)`, queues `_DONE` on exhaustion or `(None, error)` on failure, and closes the reply. |
| `_next` | `async (queue) -> Any` | Awaits the next queue entry; re-raises a queued error; returns `_DONE` for exhaustion. |
| `with_reassurance` | `async (reply, timer, turn_id, *, allowed, on_filler, on_answer) -> AsyncGenerator` | Delegates to `_passthrough` when no filler may be used; otherwise pumps the reply, races the first item against the timer, may emit one filler before a late item or a non-Wordle tool call, marks the turn answered, then yields the reply. |

### Callers in `main.py`

- `SarjyAgent.__init__` creates `ReassuranceTimer(reassurance_seconds)` and the
  `reassurance_fillers` map.
- `on_user_turn_completed` calls `begin(turn_id, started)` after `compile`, or after `_adopt_preempt` when the turn
  adopts an early reply.
- `_serve` calls `begin_if_missing`, `started_at`, and `with_reassurance(..., allowed=self._reassurance_allowed(...))`;
  `on_filler` records `reassurance_ms` and stores the phrase; `on_answer` records
  `first_answer_ms`.
- `_reassurance_allowed` requires no command (`command is None`), no blocked command turn, no
  memory decision or outcome, no due question, no forced speech for this turn, and no Wordle mode.
- `tts_node` checks `part.strip() in PHRASES` to suppress budget-error reporting for a filler.
- `compile` clears the previous turn's timer state, and `_finalize_retired` clears it for a retired
  turn; `_without_leading_filler` strips the recorded filler from the persisted turn, and
  `_continuation` also removes it from the next request.

### Invariants and failure handling

- One filler per turn: `fire` only succeeds while the turn is not in `_fired` and not in
  `_answered`, so a slow model call, a tool call and a later tool continuation cannot add a second
  one.
- A filler is never the answer: `on_answer` is called only for the first real item, and the filler
  phrase is removed from the persisted text.
- The pump task owns the reply so ContextVars and timeouts stay in one task; the consumer never
  drives the generator across tasks.
- The queue has `maxsize=1`, so the pump blocks on backpressure instead of buffering an unbounded
  reply.
- A tool call for a Wordle or memory-consent tool does not trigger a filler, because the
  application speaks that result itself.
- The pump is cancelled and gathered in the consumer's `finally`, which closes the reply even when
  the consumer is closed early.

### Tests

`tests/test_reassurance.py` pins fast, slow and tool-call cases, the threshold, phrase rotation,
persistence stripping, barge-in, ContextVar task isolation and app-spoken tools.
`tests/test_worker_early_reply.py` covers the interaction with early replies.
