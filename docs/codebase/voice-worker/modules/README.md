# Voice worker modules

The worker in [`services/voice-agent/main.py`](../../../../services/voice-agent/main.py) is the
imperative shell for one Sarjy voice call. This area documents the sibling modules it imports:
small, mostly pure helpers for provider construction and credentials, turn-handling options,
streaming and fallback, held streams, end-of-turn timing, speech budgeting, reassurance, turn
metrics, loop-lag measurement and Wordle voice grammar. `main.py` itself is documented in
[`../main/README.md`](../main/README.md).

**The turn pipeline in one paragraph.** A finalized transcript arrives on
`user_input_transcribed` and `note_transcript` stores it in `preempt.RecentFinals`; the turn hook
then calls `compile`, which posts `/internal/agent/turn/start` through `backend_client` and records
the API phases with `stream_completion.CompletionState`/`api_phase_state`, starts the
`reassurance.ReassuranceTimer` clock and prepays the model reservation. `llm_node` enters `_serve`,
which optionally opens a `held_stream.EarlyReply`, rebuilds the frozen prompt with
`snapshot_request.snapshot_request`, and streams the answer: `generation.adapter_for` picks a
provider adapter, `generation.ProviderAdapter.stream` normalizes native chunks into
`GenerationEvent`s, `fallback.fallback_decision` allows at most one fallback attempt,
`reassurance.with_reassurance` inserts one short filler if the first real chunk is late, and
`tts_node` charges every forwarded character to `speech_budget.SpeechBudget` before the TTS
provider sees it. After playout, `turn_metrics.build_payload` converts the collected SDK timings
into the `/internal/agent/turn/metrics` payload, while `loop_lag` and `prefix_stability` supply two
diagnostic values for the same request. Durable state stays behind the API: no module here opens a
database table.

## Reading order

| File | Covers |
|---|---|
| [`generation-and-streaming.md`](generation-and-streaming.md) | `generation.py`, `stream_completion.py`, `held_stream.py`, `preempt.py`, `prefix_stability.py`: the provider stream boundary, terminal-SSE and phase observation, held early replies, interim/final transcript comparison, and prefix-cache prediction. |
| [`turn-timing-and-budget.md`](turn-timing-and-budget.md) | `speech_budget.py`, `endpointing.py`, `warm.py`, `loop_lag.py`, `turn_metrics.py`, `reassurance.py`: prepaid speech characters, turn-handling options, connection warm-up, event-loop lag, metric conversion, and the one-filler rule. |
| [`providers-and-config.md`](providers-and-config.md) | `config.py`, `provider_factory.py`, `fallback.py`, `snapshot_request.py`: the environment table, credential requirements, native provider construction, fallback eligibility, and frozen-snapshot replay. |
| [`wordle.md`](wordle.md) | `wordle_tools.py`, `wordle_commands.py`: the model-facing Wordle tools and the shared voice-command grammar. |

## Source map

Every source file in this area is listed with the document that explains it. All of these modules
are importable as top-level names because `services/voice-agent` is on the project's Python path;
`main.py` imports them without a package prefix.

| Source | Documented in |
|---|---|
| `services/voice-agent/main.py` | [`../main/README.md`](../main/README.md) (the worker shell, documented separately) |
| `services/voice-agent/config.py` | [`providers-and-config.md`](providers-and-config.md) |
| `services/voice-agent/endpointing.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/fallback.py` | [`providers-and-config.md`](providers-and-config.md) |
| `services/voice-agent/generation.py` | [`generation-and-streaming.md`](generation-and-streaming.md) |
| `services/voice-agent/held_stream.py` | [`generation-and-streaming.md`](generation-and-streaming.md) |
| `services/voice-agent/loop_lag.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/preempt.py` | [`generation-and-streaming.md`](generation-and-streaming.md) |
| `services/voice-agent/prefix_stability.py` | [`generation-and-streaming.md`](generation-and-streaming.md) |
| `services/voice-agent/provider_factory.py` | [`providers-and-config.md`](providers-and-config.md) |
| `services/voice-agent/reassurance.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/snapshot_request.py` | [`providers-and-config.md`](providers-and-config.md) |
| `services/voice-agent/speech_budget.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/stream_completion.py` | [`generation-and-streaming.md`](generation-and-streaming.md) |
| `services/voice-agent/turn_metrics.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/warm.py` | [`turn-timing-and-budget.md`](turn-timing-and-budget.md) |
| `services/voice-agent/wordle_commands.py` | [`wordle.md`](wordle.md) |
| `services/voice-agent/wordle_tools.py` | [`wordle.md`](wordle.md) |

## Conventions in these documents

- A symbol is written in plain backticks exactly as the code names it: `command_kind`,
  `SpeechBudget.take`, `GenerationEvent`. Methods are qualified with their class when the short
  name is ambiguous.
- "Call-start path" means work in `entrypoint` before the first turn. "Per-turn path" means work
  that runs for every finalized user turn. "First-audio path" means anything that can delay the
  first spoken word of a reply.
- The modules own no persistence. When a function needs the API it receives an
  `httpx.AsyncClient` (`backend`) or a callback from `main.py`; when it needs provider state it
  receives the native LiveKit plugin object.

## Tests

The worker's pytest files live in the root `tests/` directory:
[`tests/test_generation.py`](../../../../tests/test_generation.py),
[`tests/test_held_stream.py`](../../../../tests/test_held_stream.py),
[`tests/test_preempt.py`](../../../../tests/test_preempt.py),
[`tests/test_provider_factory.py`](../../../../tests/test_provider_factory.py),
[`tests/test_speech_budget.py`](../../../../tests/test_speech_budget.py),
[`tests/test_endpointing.py`](../../../../tests/test_endpointing.py),
[`tests/test_reassurance.py`](../../../../tests/test_reassurance.py),
[`tests/test_fallback.py`](../../../../tests/test_fallback.py),
[`tests/test_wordle_voice_worker.py`](../../../../tests/test_wordle_voice_worker.py) and
[`tests/test_worker_timing_stages.py`](../../../../tests/test_worker_timing_stages.py).
