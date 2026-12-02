# Generation and streaming

This area covers the five helper modules that sit between `main.py` and a native LiveKit provider
stream: [`generation.py`](../../../../services/voice-agent/generation.py) defines the immutable
event boundary and the adapter that turns native chunks into `GenerationEvent`s,
[`stream_completion.py`](../../../../services/voice-agent/stream_completion.py) observes terminal
SSE metadata and HTTP phase timings without replacing the native parser,
[`held_stream.py`](../../../../services/voice-agent/held_stream.py) runs a stream early and withholds
it until its owner releases it, [`preempt.py`](../../../../services/voice-agent/preempt.py) compares
interim and final transcripts for preemptive replies, and
[`prefix_stability.py`](../../../../services/voice-agent/prefix_stability.py) predicts DeepSeek
prefix-cache hits from the previous prompt. None of these modules opens a database connection:
the provider plugin, an `httpx` client and the frozen requests are supplied by `main.py`.
`generation.py`, `held_stream.py` and `stream_completion.py` are on the hot path for every voice
turn; the other two run only in their described conditions.

## `generation.py`

### Purpose

`generation.py` is the request boundary around the native provider plugins. It normalizes provider
chunks into one frozen `GenerationEvent` type, validates that the live tool schemas match the
request, maps provider exceptions to stable error codes, and delays tool-call delivery until the
response is known to be complete.

### Where it sits

`main.SarjyAgent._stream_attempt` calls `adapter_for` for the one configured model and iterates
`ProviderAdapter.stream` inside `aclosing`. `SarjyAgent._stream_reply` converts each event with
`livekit_chunk` before yielding it to LiveKit. The module calls `provider.chat(...)` on the native
plugin and reads DeepSeek terminal state through `stream_completion.CompletionState` and
`completion_state`. It does not touch the API or the database. It is on the first-audio critical
path.

### Walkthrough

`ProviderAdapter.stream` first calls `_validate_request` and `_build_context`; both run before the
`try` block, so a validation failure propagates as a plain `ValueError`. It then records the
`_Identity` (`turn_id`, `attempt_id`), creates one `CompletionState`, and sets the
`completion_state` ContextVar only for an adapter whose `cap_field` is `"max_tokens"` (the
`DeepSeekAdapter`). The native stream opens with `APIConnectOptions(max_retry=0)` and the tier cap
in `extra_kwargs`; `tool_choice` is passed only when it is not `None`.

The first chunk from the provider invokes `on_first_chunk` once. As the code comment says, "Any
chunk proves the provider is answering, including a tool call it streams before this adapter
releases it at the end." `_chunk_events` turns text into `text` events immediately and appends
tool calls to `buffered_tools`; usage becomes a `usage` event immediately. Text sets `partial` on
the event stream. When the native stream closes, the adapter copies the prompt-cache counters from
the state, checks `_incomplete_response` for DeepSeek, and raises `GenerationFailure` with
`incomplete_response` *before* releasing buffered tools, so an incomplete tool call can never be
executed. Buffered tool events are then yielded while keeping `partial=False`; only the adapter's
local `partial` flag is set before yielding them, so a later error event is the one marked partial.
An entirely empty stream produces `EMPTY_GENERATION_STREAM` (wrapped as `GenerationFailure` with
`invalid_response` because the `ValueError` is raised inside the `try`), and a `completed` event is
emitted. The `finally` block always copies `provider_connect_ms`/`provider_headers_ms` from the
state and resets the ContextVar token.

`GenerationCancelled` exists because `asyncio.timeout` converts only a bare
`CancelledError` into `TimeoutError`. The adapter re-raises the deadline cancellation as this
subclass, and `SarjyAgent._stream_attempt` translates an expired deadline into a timeout failure instead
of ending the turn silently.

```mermaid
sequenceDiagram
    participant Reply as _stream_reply
    participant Main
    participant Adapter
    participant State
    participant Provider
    Reply->>Main: _stream_attempt(provider, kind, request, tools, choice)
    Main->>Adapter: adapter_for + stream(request, tools, choice)
    Adapter->>Adapter: _validate_request / _build_context
    Adapter->>State: create state; set completion_state (DeepSeek only)
    Adapter->>Provider: chat(max_retry=0, extra_kwargs={cap_field: ...})
    Provider-->>Adapter: first chunk -> on_first_chunk()
    Adapter-->>Main: text and usage events
    Note over Adapter: tool events stay in buffered_tools
    Provider-->>Adapter: stream closes
    Adapter->>State: copy prompt-cache counters
    alt DeepSeek and state is not done with stop/tool_calls
        Adapter-->>Main: GenerationFailure(incomplete_response); tools withheld
    else complete
        Adapter-->>Main: buffered tool events, then completed
    end
    Main-->>Reply: GenerationEvent
    Reply->>Reply: livekit_chunk(event)
    Note over Reply: a GenerationFailure propagates to _or_failure_line
```

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `GenerationEvent` | frozen dataclass: `kind`, `turn_id`, `attempt_id`, `text`, `call_id`, `name`, `arguments`, `usage`, `partial`, `error_code`, `status_code` | The single normalized unit between `main.py` and the provider. `kind` is one of `text`, `tool`, `usage`, `completed`, `error`, `cancelled`. |
| `_Identity` | `TypedDict` with `turn_id`, `attempt_id` | Keyword bundle reused by every event so the two identities are never mismatched. |
| `GenerationFailure` | `GenerationFailure(event: GenerationEvent)` | Exception with `.event`; its message is always `"GENERATION_FAILED"`. |
| `GenerationCancelled` | `GenerationCancelled(event: GenerationEvent)` | Subclass of `asyncio.CancelledError` with `.event`; message `"GENERATION_CANCELLED"`. |
| `ProviderAdapter` | `ProviderAdapter(provider: Any)` | Holds the native plugin and the last attempt's `prompt_cache_hit_tokens`, `prompt_cache_miss_tokens`, `provider_connect_ms`, `provider_headers_ms`, plus the `on_first_chunk` callback. Class attribute `cap_field = "max_output_tokens"`. |
| `ProviderAdapter.stream` | `(request: ModelRequest, tools: Sequence[Any] = (), tool_choice: Any = None) -> AsyncIterator[GenerationEvent]` | Validates, builds the chat context, opens `provider.chat`, emits normalized events, buffers tools, enforces the DeepSeek terminal-state check, and maps failures. |
| `_chunk_events` | `(chunk, identity, buffered_tools) -> Iterator[GenerationEvent]` | Yields a `text` event for `chunk.delta.content`, appends a `tool` event per `chunk.delta.tool_calls` entry, and yields a `usage` event built from `chunk.usage.model_dump().items()`. |
| `_incomplete_response` | `(token, state: CompletionState) -> bool` | True only when the adapter installed a completion-state token and the state is not done with reason `stop` or `tool_calls`. A no-op for an adapter whose `cap_field` is not `max_tokens`. |
| `_validate_request` | `(request: ModelRequest, tools: Sequence[Any]) -> None` | Raises `MODEL_MESSAGES_REQUIRED` when there are no messages; compares `build_legacy_openai_schema(tool)["function"]` for the live tools with `request.tools` dumps and raises `MODEL_TOOL_SCHEMA_MISMATCH` on drift. |
| `_build_context` | `(request: ModelRequest) -> llm.ChatContext` | Adds request messages with `add_message`, maps each `tool_history` item to an assistant message, `llm.FunctionCall`, or `llm.FunctionCallOutput` (including `interrupted` and `is_error`). |
| `_error_code` | `(exc: BaseException) -> tuple[str, int \| None]` | `APITimeoutError` -> `timeout`; `APIStatusError` -> `invalid_request` (400), `authentication` (401/403), `insufficient_balance` (402), `rate_limit` (429), otherwise `provider_error`; `APIConnectionError` -> `connection_error`; anything else -> `invalid_response`. Returns the code and the HTTP status when one exists. |
| `livekit_chunk` | `(event: GenerationEvent) -> llm.ChatChunk \| None` | `text` -> assistant `ChatChunk`; `tool` -> a `FunctionToolCall` chunk; `usage` -> `CompletionUsage`; every other kind -> `None`. |
| `DeepSeekAdapter` | subclass of `ProviderAdapter` | Sets `cap_field = "max_tokens"`, so `stream` installs `completion_state` and applies `_incomplete_response`. |
| `adapter_for` | `(provider: Any, kind: str) -> ProviderAdapter` | `deepseek_direct` -> `DeepSeekAdapter`; anything else raises `UNSUPPORTED_GENERATION_PROVIDER`. |

### Callers in `main.py`

- `_stream_attempt` calls `adapter_for(provider, provider_kind)`, sets `adapter.on_first_chunk`,
  iterates `adapter.stream`, and reads the adapter's cache/phase attributes in its `finally`.
- `_stream_reply` calls `livekit_chunk` for each event of the one attempt. A `GenerationFailure`
  propagates to `_or_failure_line`, which speaks `GENERATION_FAILED_LINE` if no word was out yet.
- `_stream_attempt` constructs `GenerationFailure`/`GenerationEvent` when the first-event or
  whole-attempt deadline expires, and catches `GenerationCancelled` to map an expired deadline to
  the same timeout failure.

### Invariants and failure handling

- No hidden retry: every `provider.chat` call passes `APIConnectOptions(max_retry=0)`. There is one
  attempt per model call; `SarjyAgent._stream_reply` makes it.
- Tool calls are withheld until the response is complete. `_incomplete_response` fires before the
  buffered tools are released, so a truncated DeepSeek tool call can never reach LiveKit.
- `on_first_chunk` runs for any chunk, including a tool call that is still buffered, because the
  provider answering at all is the event that matters for the deadline.
- Validation (`MODEL_MESSAGES_REQUIRED`, `MODEL_TOOL_SCHEMA_MISMATCH`) happens before the `try`;
  those errors are not wrapped in `GenerationFailure`.
- `GenerationFailure` is re-raised unchanged. `asyncio.CancelledError` becomes
  `GenerationCancelled`. Every other exception becomes `GenerationFailure` with the mapped code,
  status and current `partial` flag.

### Tests

`tests/test_generation.py` pins native payloads for both providers, streaming and compressed SSE,
no retry on error/partial/malformed responses, cancellation, tool buffering, incomplete DeepSeek
streams, and concurrent `completion_state` isolation. `tests/test_worker_generation_failure.py`
exercises the adapter through the worker.

## `stream_completion.py`

### Purpose

`stream_completion.py` observes terminal SSE metadata (finish reason and prompt-cache usage) and
HTTP phase timings without taking over payload parsing from the native SDK. It also provides the
one-request HTTP warm-up used by the DeepSeek client and the two `ContextVar` state slots that keep
model and backend timings separate.

### Where it sits

`generation.ProviderAdapter.stream` creates and installs a `CompletionState` through
`completion_state`. `provider_factory.build_llm` builds the DeepSeek `httpx.AsyncClient` with
`ObservedTransport` and installs `HttpWarmup`. `main.backend_client` builds the API client with
`TracedTransport` and `KEEPALIVE_LIMITS`; `SarjyAgent._post_turn_start` and `SarjyAgent.command_for` install a
`CompletionState` in `api_phase_state` around each API attempt. The module has no database access.

### Walkthrough

`ObservedStream` wraps the decoded response body. As bytes pass through `__aiter__`, `feed` splits
them on CR, LF or CRLF and accumulates `data:` lines; a blank line calls `event`, which joins the
data lines, notices `[DONE]`, and otherwise parses JSON to record the first `finish_reason` on
choice index 0 and the `prompt_cache_hit_tokens`/`prompt_cache_miss_tokens` usage fields. Any JSON
or attribute error is ignored because "Native SDK owns payload validation." The observer stops
recording after `done`, so data after `[DONE]` cannot change the state. `DecodedResponseStream`
iterates `response.aiter_bytes()` so HTTPX decompresses gzip/deflate before SSE framing is read.

`KEEPALIVE_LIMITS` keeps eight idle connections for 50 seconds. The comment explains the number:
it is "longer than a gap between turns, shorter than the 60-65 s at which servers and proxies close
an idle one (a socket the other end already closed is a failed request)."

`_PhaseTrace` is an httpcore trace hook. It records TCP/TLS connection time, the wait from sending
request headers to receiving response headers, and the body transfer time. A reused socket has no
`connect_tcp` event, so `send_request_headers.started` records a connect time of 0. Every value is
capped at `MAX_PHASE_MS`; every hook exception is swallowed because "a metrics hook must never
break the request it observes."

`TracedTransport` attaches a `_PhaseTrace` only when `api_phase_state` is set and chains any
pre-existing `request.extensions["trace"]`; the response is passed through untouched.
`ObservedTransport` does the same with `completion_state`, and for a `200` response only it strips
`content-encoding` and `content-length` and returns a response whose stream is
`ObservedStream(DecodedResponseStream(response), state)`. Non-200 responses and requests without a
state pass through natively, so the SDK raises its normal `APIStatusError`.

`HttpWarmup.__call__` sets `completion_state` to `None` for the duration of the warm request and
restores the previous token in `finally`, so a warm-up can never write into a live turn's state.
The request is one `GET` with a Bearer header; every exception is debug-logged and ignored because
a warm-up is never a reason to fail a turn.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `CompletionState` | dataclass: `reason`, `done`, `prompt_cache_hit_tokens`, `prompt_cache_miss_tokens`, `provider_connect_ms`, `provider_headers_ms`, `provider_body_ms` | One attempt's observed terminal metadata and phase timings. `provider_connect_ms` is 0 when a kept-alive socket was reused. |
| `_usage_int` | `(usage: object, name: str) -> int \| None` | Returns the value only for a real `int`; rejects `bool`, missing keys and non-dict usage. |
| `completion_state` | `ContextVar[CompletionState \| None]` (default `None`) | Per-task model-attempt state, set by `ProviderAdapter.stream` for DeepSeek and read by `ObservedTransport`/`ObservedStream`. |
| `ObservedStream` | `ObservedStream(stream: httpx.AsyncByteStream, state: CompletionState)` | Wraps the decoded body; parses SSE as bytes pass and yields the original chunks unchanged. Exposes `prompt_cache_hit_tokens`/`prompt_cache_miss_tokens` properties. |
| `ObservedStream.event` | `() -> None` | Flushes accumulated `data:` lines: `[DONE]` sets `done`; JSON records the first finish reason and usage cache counters; errors are ignored. |
| `ObservedStream.feed` | `(chunk: bytes) -> None` | Buffers bytes and splits complete lines. A trailing bare CR is held because the next transport chunk may begin with LF; a blank line flushes an event. |
| `ObservedStream.finish` | `() -> None` | Feeds a final LF when the buffer ends with a bare CR. |
| `ObservedStream.__aiter__` | async iterator over bytes | Feeds each upstream chunk before yielding it and calls `finish()` at the end. |
| `ObservedStream.aclose` | `async () -> None` | Closes the wrapped stream. |
| `DecodedResponseStream` | `DecodedResponseStream(response: httpx.Response)` | Iterates `response.aiter_bytes()` so HTTPX decodes compression before SSE parsing. |
| `KEEPALIVE_LIMITS` | `httpx.Limits` | `max_keepalive_connections=8`, `keepalive_expiry=50`. |
| `MAX_PHASE_MS` | `int` | `120_000`; the metrics API rejects larger values, so phase values are capped. |
| `HttpWarmup` | `HttpWarmup(client, url, api_key)` | Callable warm-up: one `GET` with `Authorization: Bearer <key>`, response closed, all failures swallowed and debug-logged. |
| `_PhaseTrace` | `_PhaseTrace(state: CompletionState)` | httpcore trace hook recording connect, headers and body phase durations into `CompletionState`. |
| `_PhaseTrace.__call__` | `async (event: str, info: object) -> None` | Calls `_observe` inside a `try` and debug-logs any failure. |
| `_PhaseTrace._observe` | `(event: str) -> None` | On `*.connect_tcp.started` records a start; on `*.connect_tcp.complete`/`*.start_tls.complete` records connect ms; on `*.send_request_headers.started` records the headers start and sets connect ms to 0 if no connection event was seen; on `*.receive_response_headers.complete` records header ms; on `*.receive_response_body.started`/`.complete` records body ms. All values capped at `MAX_PHASE_MS`. |
| `api_phase_state` | `ContextVar[CompletionState \| None]` (default `None`) | Worker-to-API phase state, kept separate from `completion_state` so a backend call can never be traced into a model completion, or the reverse. |
| `TracedTransport` | `TracedTransport(transport: httpx.AsyncBaseTransport)` | Phase timing only; the response is untouched. |
| `TracedTransport.handle_async_request` | `async (request) -> httpx.Response` | When `api_phase_state` is set, attaches a `_PhaseTrace` and chains any existing `request.extensions["trace"]`; then delegates to the wrapped transport. |
| `TracedTransport.aclose` | `async () -> None` | Closes the wrapped transport. |
| `ObservedTransport` | `ObservedTransport(transport: httpx.AsyncBaseTransport \| None = None)` | Wraps a transport, defaulting to `AsyncHTTPTransport(retries=0, limits=KEEPALIVE_LIMITS)`. |
| `ObservedTransport.handle_async_request` | `async (request) -> httpx.Response` | Attaches a `_PhaseTrace` from `completion_state`; for a `200` response only, strips `content-encoding`/`content-length` and returns a response whose stream is `ObservedStream(DecodedResponseStream(response), state)`. |
| `ObservedTransport.aclose` | `async () -> None` | Closes the wrapped transport. |

### Callers in `main.py`

- `_post_turn_start` and `command_for` create a `CompletionState`, set `api_phase_state`, and reset
  the token in `finally`; `_post_turn_start` retries a stale reused connection once and keeps the
  attempt's phase.
- `backend_client` passes `TracedTransport(httpx.AsyncHTTPTransport(retries=0, limits=KEEPALIVE_LIMITS))`
  to the `httpx.AsyncClient`.
- `compile` copies all three phase values (`provider_connect_ms`, `provider_headers_ms`,
  `provider_body_ms`) into the turn stage map as `api_connect_ms`, `api_headers_ms` and
  `api_body_ms`; `command_for` records only `command_api_headers_ms`.

### Invariants and failure handling

- The observer only rewrites successful (`200`) responses. Error responses keep their native body
  and headers so the SDK's own error handling is unchanged.
- SSE parsing is defensive: fragmented CRLF, CR or LF line endings, and compressed bodies are
  handled, and malformed JSON is ignored rather than raised.
- Terminal observation stops after `done`; later bytes cannot change the recorded reason or usage.
- The two ContextVars are deliberately separate (the comment on `api_phase_state` says so). A task
  that inherits one does not inherit the other's meaning.
- Phase values are capped and hook failures are swallowed. A warm-up explicitly clears
  `completion_state` so it cannot pollute a live turn's cache or timing numbers.

### Tests

`tests/test_generation.py` covers fragmented and compressed SSE and cache usage;
`tests/test_worker_connections.py` pins keepalive expiry; `tests/test_worker_warm.py` pins
`HttpWarmup` state isolation; `tests/test_worker_timing_stages.py` pins connect/headers/body phase
recording; `tests/test_worker_authoritative_context.py` and `tests/test_context_provider_trust.py`
exercise the traced backend client.

## `held_stream.py`

### Purpose

`held_stream.py` starts a model-reply stream early, lets it make progress in its own task, and
reveals nothing — including its failure — until the turn's owner calls `released`. `EarlyReply`
adds deferred reporting of refused budget reservations.

### Where it sits

`main.SarjyAgent._start_reply_early` constructs `EarlyReply(lambda report: self._stream_reply(...))`
when a turn may not become a command. `_serve` calls it on every turn that reaches the model path,
independent of `self.preemptive`; it returns `None` when a command was already resolved for the
turn, the turn's command is blocked, a memory outcome or question is pending, forced speech is due
for the current turn, or a Wordle game is open. `_reply` calls `released` when the held reply is
usable and `cancel` when a command or a non-held attempt supersedes it; `_serve` calls `discard` in
its `finally`. `self.preemptive` gates the SDK's own early-turn adoption instead (`note_transcript`
and `llm_node`'s `_open_early_turn`). The module owns no API or database access; the callbacks it
invokes do.

### Walkthrough

`HeldStream.__init__` creates an `asyncio.Task` for `_run` and installs `_retrieve` as its done
callback. The module docstring explains the constraint: the stream is "started, iterated and closed
by one task, because an async generator (and any timeout inside it) belongs to the task that drives
it." `_run` iterates the source, records `first_item_at` on the first item, and queues every item;
its `finally` closes the source and then queues `_END` even if closing fails, so a consumer can
never hang waiting for a sentinel.

`released` yields queued items in order and then awaits the driving task, which re-raises the
source failure after the items that preceded it; its own `finally` calls `discard`. `discard` is
safe to call twice: when the task is done it returns immediately, otherwise it cancels and waits at
most `DISCARD_SECONDS` (0.5 s), logging a warning if the provider still has not closed. It never
raises the source's failure, because a dropped reply is not the next turn's error.

`EarlyReply` starts the held stream immediately and records `started` with `time.perf_counter()`.
Before release, `_report` queues a refused reservation; after release it forwards the refusal to
the announce callback. `released` sets `_announce`, replays queued refusals through it, and then
yields the held stream inside `aclosing`. `discard` clears `_announce` first: "Nothing it still
does is this turn's news."

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `Report` | type alias | `Callable[[httpx.HTTPStatusError], Awaitable[None]]`, the reservation-refusal callback. |
| `_END` | sentinel object | Marks stream exhaustion in the queue. |
| `DISCARD_SECONDS` | `0.5` | How long `discard` waits for a provider to close before warning. |
| `HeldStream` | `HeldStream(stream: AsyncGenerator[T])` | Generic holder that starts `_run` in a task in `__init__`. |
| `HeldStream.task` | property -> `asyncio.Task[None]` | The driving task. |
| `HeldStream._retrieve` | static `(task) -> None` | If the task was not cancelled, calls `task.exception()` to consume it. The comment: a failure nobody follows is not a warning, and `released` still raises it. |
| `HeldStream._run` | `async () -> None` | Iterates the source, records `first_item_at` on the first item, queues items, closes the source, and queues `_END` in a `finally`. |
| `HeldStream.released` | `async () -> AsyncGenerator[T]` | Yields queued items, then awaits the task so a source failure is re-raised in order; `finally` discards. |
| `HeldStream.cancel` | `() -> None` | Cancels the task without waiting. |
| `HeldStream.discard` | `async () -> None` | Returns when done; otherwise cancels, waits `DISCARD_SECONDS`, and warns if still open. Never raises the source's failure. |
| `EarlyReply` | `EarlyReply(start: Callable[[Report], AsyncGenerator[Any]])` | Holds a `HeldStream` created by `start(self._report)` and records `started`. |
| `EarlyReply.first_item_at` | property -> `float \| None` | First-item timestamp from the held stream, used for early-reply metrics. |
| `EarlyReply._report` | `async (refusal: httpx.HTTPStatusError) -> None` | Queues the refusal before release; forwards it afterwards. |
| `EarlyReply.released` | `async (announce: Report) -> AsyncGenerator[Any]` | Sets the announce callback, replays queued refusals, then yields the held stream inside `aclosing`. |
| `EarlyReply.cancel` | `() -> None` | Cancels the held stream. |
| `EarlyReply.discard` | `async () -> None` | Clears the announce callback and discards the held stream. |

### Callers in `main.py`

- `_start_reply_early` returns the `EarlyReply` after checking its own eligibility conditions.
- `_reply` consumes `early.released(self._report_reservation)` when the early reply is usable and
  calls `early.cancel()` when a command or a non-held attempt supersedes it.
- `_serve` calls `await early.discard()` in its `finally`.
- `_record_early_chunk` records `model_first_chunk_ms` as the elapsed time from `early.started` to
  `early.first_item_at`, and the offset `t_model_first_chunk_ms` at `first_item_at`. The offset
  `t_model_request_ms` is recorded in `_reply` from `early.started` when the held reply is used.

### Invariants and failure handling

- A held stream produces no side effect until release; its failure stays in the driving task until
  `released` awaits it. `discard` hides both output and failure.
- `discard` must not hold up the next turn if a provider refuses to close, so it waits a bounded
  0.5 s and warns instead of blocking.
- `EarlyReply` defers reservation refusals: a held reply that is thrown away never tells the user
  about a budget refusal; the next real reply reports it through `SarjyAgent._report_reservation`.
- Calling `discard` twice is safe, and a cancelled task does not emit an un-retrieved-exception
  warning because `_retrieve` calls `task.exception()`.

### Tests

`tests/test_held_stream.py` pins ordering, a failure after items, discard hiding a failure, an
abandoned consumer closing the source, a stuck close, and task leaks.
`tests/test_worker_early_reply.py` covers `EarlyReply` through `main.py`.

## `preempt.py`

### Purpose

`preempt.py` holds the pure comparison used to decide whether the SDK's early (preemptive) reply
still matches the finalized transcript, records the final transcript segments seen at a turn
boundary, and carries the mutable state of the one early turn the worker may adopt or retire.

### Where it sits

`main.SarjyAgent` creates `RecentFinals` and `EarlyTurn` objects. `note_transcript` adds final
segments, `llm_node` uses `RecentFinals.covers` to tell a spoken preemptive request from typed
input or a repeated inference, `_adopt_preempt` calls `transcripts_equivalent`, and `_serve` uses
`EarlyTurn.decided` as a gate before acting on a command. The module is pure apart from
`EarlyTurn` creating a future on the running loop; it has no API or database access.

### Walkthrough

`_normalized` casefolds the text, removes punctuation, collapses whitespace and strips.
`transcripts_equivalent` returns true only when the normalized left side is non-empty and equals
the normalized right side, which mirrors the SDK's adoption rule: an exact match, or the same
non-empty words.

`RecentFinals` keeps at most `size` normalized final segments. `add` ignores empty transcripts and
trims the oldest; `covers` reports whether normalized text ends with the latest segment. The class
docstring explains why this is enough: a reply request for a message the turn hook has not seen is
either an early reply or typed input, and only a spoken one ends with a final transcript segment.

`EarlyTurn` starts in `mode = "early"`; the worker changes it to `"wait"` when the turn hook must
run first. `ready` is a future resolved once the turn is open (or failed), `decided` is a future
resolved True on adoption and False on retirement, and `saved` holds the memory-related state to
restore if an early compile is retired.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `_PUNCTUATION` | compiled regex | Removes every character that is not a word character or whitespace. |
| `_WHITESPACE` | compiled regex | Collapses runs of whitespace. |
| `_normalized` | `(text: str) -> str` | Casefold, remove punctuation, collapse whitespace, strip. |
| `transcripts_equivalent` | `(first: str, second: str) -> bool` | True only when the normalized `first` is non-empty and equals normalized `second`. |
| `RecentFinals` | `RecentFinals(size: int = 4)` | Keeps the last `size` normalized final segments. |
| `RecentFinals.add` | `(transcript: str) -> None` | Normalizes, ignores empty, appends and trims to the configured size. |
| `RecentFinals.size` | `() -> int` | Number of stored segments. |
| `RecentFinals.clear` | `() -> None` | Empties the list. |
| `RecentFinals.covers` | `(text: str) -> bool` | True when the normalized text ends with the latest stored segment. |
| `EarlyTurn` | `EarlyTurn(message_id: str, text: str, ready)` | Fields: `message_id`, `text`, `ready`, `mode` (initially `"early"`), `turn_id=None`, `adopted=False`, `retired=False`, `decided` (running-loop future), `saved` (dict). |

### Callers in `main.py`

- `SarjyAgent.__init__` creates `recent_finals = RecentFinals()`.
- `note_transcript` calls `add` for every final transcript while preemption is enabled.
- `llm_node` calls `covers` to decide whether an unseen message is a spoken preemptive reply.
- `_adopt_preempt` calls `transcripts_equivalent(entry.text, text)` before adopting.
- `_open_early_turn` constructs `EarlyTurn(user.id, text, asyncio.get_running_loop().create_future())`.
- `_open_early_turn`, `_adopt_preempt`, `_retire_preempt`, `_retire_preempt_entry`, `_close_orphan` and
  `_finalize_retired` read or write `mode`, `retired`, `adopted`, `decided`, `ready`, `saved` and
  `turn_id`.

### Invariants and failure handling

- An empty transcript is never equivalent to anything (`bool(left)`), so an empty early reply
  cannot be adopted.
- `RecentFinals` stores only non-empty normalized segments, so `covers` cannot match on a blank
  segment.
- `EarlyTurn.decided` is the gate the worker awaits before letting a command act: an early reply
  never acts on a transcript the real turn may still replace.
- `saved` exists because an early compile can arm a memory proposal from an interim transcript that
  is later retired; the worker restores that state so it cannot leak into the next real turn.
- Constructing `EarlyTurn` requires a running event loop because `decided` is created with
  `asyncio.get_running_loop().create_future()`.

### Tests

`tests/test_preempt.py` pins equivalence, final-segment storage, adoption and retirement, the
gate, cancelled opens, memory-state restore, and the SDK cancel method.
`tests/test_worker_early_reply.py` covers the integration through the worker.

## `prefix_stability.py`

### Purpose

`prefix_stability.py` predicts how much of a DeepSeek prompt will be served from the provider's
prefix cache by comparing the previous request's canonical prompt with the current one in
64-token (about 256-character) blocks.

### Where it sits

`main.SarjyAgent._stream_attempt` calls `canonical_prompt` and `predicted_prefix_hit_pct` in the
attempt's `finally` and records `predicted_prefix_hit_pct` for the turn; the prediction is
computed after the attempt so it cannot delay the request. The module is pure and has no API,
database or provider access.

### Walkthrough

`common_prefix_chars` compares whole slices in C for the fast path, then binary-searches the
boundary when the strings differ, which keeps large prompts cheap. `predicted_prefix_hit_pct`
aligns the common prefix down to `PREFIX_BLOCK_CHARS` (256 characters, an approximation of a
64-token block at about four characters per token) and returns
`min(100, aligned * 100 // len(current))`. It returns `None` when there is no previous prompt or
the current prompt is empty, meaning there is nothing to hit.

`canonical_prompt` serializes only the tools and the request messages. The docstring explains why:
"Only the messages: the rest of the request (selection, memories with embeddings) is large." It
also measures the prompt a turn starts with, leaving out `tool_history` (the call/result rounds
appended within a turn), and the prediction is recorded for the turn's first attempt only.
`_tool_document` prefers a Pydantic-style `model_dump(mode="json")`, copies a mapping, or builds a
`name`/`description`/`parameters` document from attributes.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `PREFIX_BLOCK_CHARS` | `256` | Character budget approximating one DeepSeek 64-token block. |
| `common_prefix_chars` | `(previous: str, current: str) -> int` | Number of leading characters both strings share; whole-slice compare plus binary search. |
| `predicted_prefix_hit_pct` | `(previous: str \| None, current: str) -> int \| None` | `None` without a previous prompt or with an empty current prompt; otherwise the block-aligned share of `current`, capped at 100. |
| `canonical_prompt` | `(request: Any, tools: Iterable[Any]) -> str` | JSON of the tool documents and `request.messages` only, with `sort_keys=False` and `ensure_ascii=False`; `tool_history` is deliberately excluded. |
| `_tool_document` | `(tool: Any) -> Any` | `model_dump(mode="json")` when available, a copied mapping when the tool is a mapping, otherwise a `name`/`description`/`parameters` dict from attributes. |

### Callers in `main.py`

- `_stream_attempt` wraps `canonical_prompt` in a `try` that debug-logs and skips the metric on any
  error, then records `predicted_prefix_hit_pct(getattr(self, "previous_prompt", None), prompt)` and
  stores the current prompt as `previous_prompt`.

### Invariants and failure handling

- The estimate is conservative: the common prefix is rounded down to a whole block, so a partial
  block is not counted as a hit.
- A prediction failure is caught by `main.py` and never replaces the attempt's own outcome; the
  comment says a metric must never change that outcome.
- The comparison includes only tools and messages, so changes to selection metadata or embeddings
  do not move the prediction. Provider tools and messages must therefore be stable to score well.
- Block size is a character approximation, not a tokenizer; no provider SDK is called.

### Tests

`tests/test_prefix_stability.py` pins full, partial and no-hit predictions, block alignment, the
no-previous and empty cases, performance on a large prompt, and that the canonical JSON shape
excludes selection.

## `speculation.py`

### Purpose

Starting the model before `/turn/start` answers (#264). The compiled context of the next turn is usually this
turn's context, plus the reply as it was stored, plus the new user message. The module predicts and compares (the
shadow measurement), and with `SPECULATIVE_START` on the worker starts the model from that prediction while
`/turn/start` runs and keeps the reply only when the compiled request is identical.

### Symbols

| Symbol | Signature | Behaviour |
|---|---|---|
| `REQUEST_FIELDS` | tuple | The compiled `model_request` fields that decide the provider request: `messages`, `tools`, `settings`, `response_policy`, `language`. |
| `request_shape` | `(model_request) -> dict` | Those fields only; ids such as `turn_id` and `attempt_id` are left out. |
| `predict_next` | `(previous_request, reply_text, *, completed=True, interrupted=False, app_state=<same>) -> dict \| None` | Mirrors the compiler: removes the previous app-state block ([`../../api/context/app-state.md`](../../api/context/app-state.md)), appends an assistant message holding the stored reply when it completed, or `interrupted_reply(text)` when it was interrupted (never a failed or empty one; see "Which turns are history" in [`../../api/context/context-assembly.md`](../../api/context/context-assembly.md)), then appends `app_state` as the current block (`None` or empty: none; left out: the previous block). `None` for no request or no messages. |
| `PROVIDER_FIELDS` | frozenset | The `ModelRequest` fields the provider is sent: `instructions`, `messages`, `tools`, `tool_history`, `settings`, `response_policy`, `language`. |
| `same_provider_request` | `(speculative, compiled) -> bool` | Whether two `ModelRequest`s send the provider exactly the same thing (`PROVIDER_FIELDS`, JSON dump). |
| `Speculation` | dataclass | `message_id`, placeholder `turn_id` (`spec:<message id>`), the speculative `request` and its `EarlyReply`. |
| `compare` | `(predicted, actual_request, user_text) -> (exact, prefix_pct) \| None` | Appends the user message to the prediction. `exact` is 1 only when every field in `REQUEST_FIELDS` matches; `prefix_pct` is the share of the compiled messages (canonical JSON) before the first difference. `None` when there is nothing to compare. |

### Callers in `main.py`

`SarjyAgent._shadow_speculation` runs in `compile` when `/turn/start` creates a turn. It records
`speculation_exact` and `speculation_prefix_pct` for the turn when a prediction exists, and keeps the turn's
compiled request in `compiled_requests`. After a successful finalize, `persist_playout` sets
`predicted_request = predict_next(compiled, text, completed=status == "completed", interrupted=status ==
"interrupted", app_state=...)` from the stored text
(filler stripped), how the playout ended, and the app-state block rendered by `stored_app_state` from the turn's
stored server part (`compiled_app_states`) and the newest client report (`client_app_state`). The first turn of a
call, a legacy snapshot without `model_request`, and an early turn that was never finalized record nothing.
`predicted_base` keeps the compiled request the prediction came from.

### Speculative start (`SPECULATIVE_START`)

`compile` calls `_start_speculation` before it sends `/turn/start`. With the switch on and a prediction present it
builds a `ModelRequest` from `predicted_base` with the predicted messages plus the new user message, the
placeholder turn id `spec:<message id>`, no tool history and today's tool list, and starts it as an `EarlyReply`
(held: nothing it produces is heard before adoption) with no `tool_choice`. It starts nothing while a memory save
is in flight, in Wordle, during a memory question, outcome or forced line, or for an exact command, a consent
answer, a clarify answer, the yes/no answer to a spoken call-control question (`call_answer`, see
[../main/tools-memory-and-commands.md](../main/tools-memory-and-commands.md)) or an exact "remember that X" the direct path answers (`_explicit_fact`: the text test
of `_direct_fact` alone, a recognised kind of fact, explicit, not negated and not referential). A context change (a
`sarjy.context` notice, a command this worker published, or a `ui.state`/Wordle control change) clears the
prediction first. It also starts nothing
for a provider other than `deepseek_direct` or for a request over the size bound (`_require_deepseek_bounds`).

Nothing is reserved for the call (`_stream_speculation` calls the provider directly). A used speculation's
token counts move to the turn and are counted by the API in the day's DeepSeek spend with the turn's metrics. A
discarded one is cancelled, normally before it reports usage, so it is not counted.

`_start_reply_early` takes the speculation for this message (`_take_speculation`; one for another message is
stopped). If the turn is one the early reply would not start for, it is stopped. Otherwise the turn's own request
is built as before, and the speculation is used only when no `tool_choice` is set and `same_provider_request`
holds; `speculation_used` records 1 or 0. On use, `_adopt_speculation` moves the timings recorded under the
placeholder into the turn's stages (`setdefault`) and the token usage into `turn_usage`, and `speculation_alias`
maps later records to the turn; `persist_playout` removes the alias. A discarded call is cancelled and nothing it
recorded is kept or charged to the user (`_forget_speculation`). A failed `/turn/start` (including the usage limit)
and `_end_serve` drop it too.

A retired early turn (`_finalize_retired`) is finalized with `superseded=True`, so the API drops its fragment from
the history; the finalize runs in `retiring`, and `compile` waits for it (`_settle_retired`, at most
`RETIRE_SETTLE_SECONDS`) after starting the speculation and before `/turn/start`, so the next compiled request never
holds the fragment. When the final transcript arrives while the fragment's own `/turn/start` is still in flight,
the turn id is not known yet: `_close_when_open` waits for that opening and then finalizes it, and `compile` waits
for that close the same way. A turn start waits only for closers whose compile has posted (or finished): a retired compile
that has not posted returns before its `/turn/start`, so no turn exists to close, and no compile waits on its own
closer or on another retired one's. The fragment's turn is never persisted here, so the prediction made before it still holds. A
tool result needs no mirroring: it sits right after its own user message, which later turns never move, and the
data-tool cooldown skips the two turns until it is inside a compiled request.

A memory changed in the app reaches a live call as a `sarjy.context` notice in about 100–300 ms; a turn that starts
inside that window may still send the old context to the provider, and that reply is discarded because the
compiled request differs.

### Tests

`tests/test_speculation_shadow.py`: exact prediction, a changed memory and a changed setting or tool as misses,
the empty cases, and the worker recording the comparison on the next turn.
`tests/test_worker_speculative_start.py`: an identical request uses the speculative reply (one model call, timings
and usage moved to the turn), a different one discards it uncharged, the switch off, turns another path owns, a
save in flight or a context change, a refused `/turn/start`, the two-turn pause after a data tool, and no
reservation for a used speculation.
