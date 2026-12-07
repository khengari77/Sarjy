# Providers and configuration

This area covers the modules that turn environment values and a bootstrap pipeline into provider
objects and a replayable request:
[`config.py`](../../../../services/voice-agent/config.py) reads the worker's environment without
mutating the process, [`provider_factory.py`](../../../../services/voice-agent/provider_factory.py)
constructs the native Deepgram and LLM plugins, and
[`snapshot_request.py`](../../../../services/voice-agent/snapshot_request.py) rebuilds a frozen turn
snapshot into a validated `ModelRequest`. `config.py` and `provider_factory.py` run on the
call-start path; `snapshot_request.py` runs for model and
held replies only — the command, fixed-reply and memory-question branches return before it. None of
these modules reads or writes a database table.

## `config.py`

### Purpose

`config.py` loads the worker's small set of environment values lazily, without changing
`os.environ`, and parses the three values whose bad input must either be ignored or fail a worker
before it accepts a call.

### Where it sits

`main.prewarm` reads `vad_load_options(read_worker_environment())` before the first call;
`main.entrypoint` reads the full mapping, validates the required names, parses the first-event
deadline, builds credentials, and passes the reassurance, preemptive-generation and VAD values into
the agent and session. `endpointing.endpointing_kwargs` calls `preemptive_generation`. The module's
only I/O is an optional read of the repository `.env` file.

### Environment variables

The worker reads thirteen environment names. Twelve are listed in `WORKER_KEYS` and returned by
`read_worker_environment`; `LIVEKIT_AGENT_NAME` is read directly from `os.environ` by the
`rtc_session` decorator in `main.py` and is not part of the worker mapping. For the twelve mapping
values every value is handled as a string, and an unset key is returned as `""`.

| Variable | Default when unset | Effect and parsing |
|---|---|---|
| `API_INTERNAL_URL` | none (required) | Base URL of the worker's `httpx.AsyncClient`. `require_values` raises `ValueError` at `entrypoint` when it is empty, so the job fails before a call. |
| `AGENT_SERVICE_SECRET` | none (required) | Sent as `x-agent-secret` on every backend request. `require_values` raises when it is empty. |
| `DEEPGRAM_API_KEY` | none (required) | Passed to `deepgram.STT` and `deepgram.TTS`; `provider_credentials` requires it. |
| `DEEPSEEK_API_KEY` | none | Required by `provider_credentials`; DeepSeek is the only generation provider. |
| `ENDPOINTING_MIN_DELAY_SECONDS` | unset (SDK default) | With the max value, becomes `turn_handling.endpointing.min_delay`. The pair is both-or-neither; each value must parse as a number in 0.05–6.0 seconds and must not exceed the max. |
| `ENDPOINTING_MAX_DELAY_SECONDS` | unset (SDK default) | With the min value, becomes `turn_handling.endpointing.max_delay`; same both-or-neither, range and ordering rules. |
| `GENERATION_FIRST_EVENT_SECONDS` | `2.5` (`FIRST_EVENT_SECONDS_DEFAULT`) | First-event deadline for one model attempt. Must parse as a number in 0.5–30.0; a blank value returns the default, any other unparseable or out-of-range value raises `ValueError`, which fails the job at `entrypoint`. Assigned to the module global `main.FIRST_EVENT_SECONDS` and read by `_stream_attempt`. |
| `PREEMPTIVE_GENERATION` | off (`False`) | Enables the SDK's preemptive-generation turn-handling options and the worker's early-turn adoption path: `note_transcript` records final segments and `llm_node` opens an `EarlyTurn` only while it is on. It does not gate the held-reply stream, which `_start_reply_early` starts on every model turn. Only `1` or `true` after `strip().casefold()` turns it on; every other value leaves it off. |
| `VAD_MIN_SILENCE_SECONDS` | plugin default | Silero `min_silence_duration`. Must parse as a number in 0.15–1.0; a blank, unparseable or out-of-range value returns `{}` and is silently ignored. |
| `REASSURANCE_AFTER_SECONDS` | `1.6` (`REASSURANCE_SECONDS_DEFAULT`) | Slow-reply filler threshold. Must parse as a number in 0.0–10.0; a non-numeric or out-of-range value returns `0.0`, which disables the filler. An explicit `0` is also passed through and disables it. |
| `MEMORY_BACKGROUND_SAVE` | off (`False`) | `background_memory_save`. When on, `propose_memory` sends `background_save: true`; an Automatic-mode save that passes the server's checks answers `saving`, the turn speaks the server's fixed line, and `_finish_memory_save` commits through `/internal/agent/memory/save` after the reply. Only `1` or `true` after `strip().casefold()` turns it on. |
| `DEEPGRAM_API_HOST` | unset (plugin default `api.deepgram.com`) | `deepgram_host`: `api.deepgram.com` or `api.eu.deepgram.com` (case-insensitive, trimmed); any other value raises `ValueError` and fails the job. `provider_credentials` carries it as `DEEPGRAM_API_HOST`, and `deepgram_endpoint` in `provider_factory.py` turns it into the STT (`/v1/listen`) and TTS (`/v1/speak`) `base_url`. Unset passes no `base_url` at all. |
| `SPECULATIVE_START` | off (`False`) | `speculative_start`. When on, the worker starts the model from the predicted request while `/turn/start` runs and keeps it only if the compiled request is identical (see `generation-and-streaming.md`, `speculation.py`). Only `1` or `true` turns it on. |
| `EARLY_MEMORY_TOOL` | off (`False`) | `early_memory_tool`. When on, an early turn peeks at Jev's memory choice and holds the forced memory call during the end-of-turn wait (see `reply-pipeline.md`). Only `1` or `true` turns it on. |
| `LIVEKIT_AGENT_NAME` | `"sarjy"` | Registers the RTC session under that agent name. Read with `os.environ.get` by the `rtc_session` decorator at import; it is not in `WORKER_KEYS` and is not read from `.env` by `read_worker_environment`. |

Implementation notes:

- The default `.env` path is `Path(__file__).resolve().parents[2] / ".env"`, i.e. the repository
  root. The file is parsed with `dotenv_values` only when it exists.
- Precedence is process environment first, then the `.env` value: the lookup is
  `environment.get(key, local.get(key) or "")`. A key present in the process environment with an
  empty string therefore shadows a non-empty `.env` value.
- `read_worker_environment` returns every key in `WORKER_KEYS`, possibly as `""`. That is why
  `require_values` can fail closed on empty strings.
- The function accepts `env_file` and `environ` injection points. It never assigns to `os.environ`
  and never raises for a missing `.env`.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `WORKER_KEYS` | tuple of 15 names | The only keys `read_worker_environment` returns: `API_INTERNAL_URL`, `AGENT_SERVICE_SECRET`, `DEEPGRAM_API_KEY`, `DEEPSEEK_API_KEY`, `ENDPOINTING_MIN_DELAY_SECONDS`, `ENDPOINTING_MAX_DELAY_SECONDS`, `GENERATION_FIRST_EVENT_SECONDS`, `PREEMPTIVE_GENERATION`, `VAD_MIN_SILENCE_SECONDS`, `REASSURANCE_AFTER_SECONDS`, `GLOBAL_LIMITS_ENABLED`, `MEMORY_BACKGROUND_SAVE`, `DEEPGRAM_API_HOST`, `EARLY_MEMORY_TOOL`, `SPECULATIVE_START`. |
| `FIRST_EVENT_SECONDS_DEFAULT` | `2.5` | Default first-event deadline. |
| `FIRST_EVENT_SECONDS_MIN` / `FIRST_EVENT_SECONDS_MAX` | `0.5` / `30.0` | Accepted deadline range. |
| `VAD_MIN_SILENCE_MIN` / `VAD_MIN_SILENCE_MAX` | `0.15` / `1.0` | Accepted Silero silence range. |
| `REASSURANCE_SECONDS_DEFAULT` | `1.6` | Default filler threshold. |
| `REASSURANCE_SECONDS_MAX` | `10.0` | Largest accepted filler threshold. |
| `preemptive_generation` | `(values: Mapping[str, str]) -> bool` | `values.get("PREEMPTIVE_GENERATION", "").strip().casefold() in {"1", "true"}`. Missing or anything else -> `False`. |
| `global_limits_enabled` | `(values: Mapping[str, str]) -> bool` | `GLOBAL_LIMITS_ENABLED` stripped and lower-cased; `false`, `0`, `no` or `off` -> `False`, anything else (including missing) -> `True`. |
| `vad_load_options` | `(values: Mapping[str, str]) -> dict[str, float]` | Returns `{}` or `{"min_silence_duration": seconds}`. Blank -> `{}`; unparseable -> `{}`; outside 0.15–1.0 -> `{}`. |
| `reassurance_seconds` | `(values: Mapping[str, str]) -> float` | Blank -> `1.6`; non-numeric or outside 0–10 -> `0.0` (disabled); otherwise the parsed value, including `0.0`. |
| `first_event_seconds` | `(values: Mapping[str, str]) -> float` | Blank -> `2.5`; non-numeric -> `ValueError` mentioning `GENERATION_FIRST_EVENT_SECONDS`; outside 0.5–30 -> `ValueError` with the same name. |
| `read_worker_environment` | `(env_file: Path \| None = None, environ: Mapping[str, str] \| None = None) -> dict[str, str]` | Reads the optional `.env`, overlays `os.environ` (or the injected mapping), and returns exactly the `WORKER_KEYS`. Never raises for a missing file and does not mutate the process. |
| `require_values` | `(values: Mapping[str, str], *names: str) -> dict[str, str]` | Collects every falsey requested name and raises `ValueError("Missing worker configuration: ...")` with the list; returns the requested names otherwise. |
| `provider_credentials` | `(values: Mapping[str, str]) -> dict[str, str]` | Requires `DEEPGRAM_API_KEY` and `DEEPSEEK_API_KEY`; no other model key is added. |

### Callers in `main.py`

- `prewarm` calls `vad_load_options(read_worker_environment())` and stores the loaded VAD; a
  failure is logged and swallowed so the call can load it later.
- `entrypoint` calls `read_worker_environment`, `first_event_seconds`, `require_values` for
  `API_INTERNAL_URL` and `AGENT_SERVICE_SECRET`, `provider_credentials` with
  `config["llm"]["provider"]`, `reassurance_seconds`, `preemptive_generation`, and the
  `vad_load_options(values)` fallback when the prewarmed VAD is absent.
- `endpointing.endpointing_kwargs` calls `preemptive_generation` while building `turn_handling`.
- The `rtc_session` decorator reads `LIVEKIT_AGENT_NAME` at import.

### Invariants and failure handling

- `first_event_seconds` is the only parser that raises. The code treats an invalid deadline as a
  configuration error at job start rather than a silent runtime surprise.
- `vad_load_options` deliberately ignores an unusable value "rather than failing a worker that must
  start, so a typo can never take calls down." Its docstring also notes that the silence the VAD
  waits for is almost all of the measured end-of-turn wait.
- `reassurance_seconds` defaults when unset and disables on anything invalid; an explicit `0`
  disables it as well.
- `provider_credentials` requires `DEEPGRAM_API_KEY` plus exactly one model key, `DEEPSEEK_API_KEY`.
  There is no second generation provider.
- `require_values` reports every missing name in one error, not just the first.
- `read_worker_environment` never adds keys outside `WORKER_KEYS`, so a `.env` entry for anything
  else is not visible through this function.

### Tests

`tests/test_worker_config.py` pins the parsers and the `.env` precedence; `tests/test_endpointing.py`
covers `vad_load_options` parsing and `WORKER_KEYS` membership, and its session tests cover the
turn-handling and preemptive-generation defaults; `tests/test_reassurance.py` covers the threshold;
`tests/test_deepgram_tts.py` imports the config values.

## `provider_factory.py`

### Purpose

`provider_factory.py` constructs the native STT, LLM and TTS plugin objects from the bootstrap
pipeline config and the worker credentials. It owns the lifecycle of the SDK clients it creates,
applies the worker-side speaking-speed clamp.

### Where it sits

`main.entrypoint` calls `build_providers` once per call and passes the mapping to `AgentSession`.
`SarjyAgent.__init__` calls `speed_controller_for(pipeline)`, `voice_controller_for(pipeline)` and
`tts_budget_provider(pipeline)`; `_apply_voice_settings` calls `DeepgramVoiceController.apply` (through
`apply_saved_voice`) and `DeepgramSpeedController.apply` on the TTS object. The module calls
`stream_completion.ObservedTransport`, `KEEPALIVE_LIMITS` and `HttpWarmup` for the DeepSeek client.
It has no API or database access; provider construction is the whole job.

### Walkthrough

`build_providers` builds Deepgram STT from `config["stt"]["model"]` and `config["stt"]["language"]`,
the one configured LLM from `build_llm`, and TTS from `build_tts`. The returned mapping has exactly
the three keys `stt`, `llm` and `tts`.

`build_tts` reads `config["tts"]`. If the provider is not `deepgram_direct`, or
`deepgram_voice(voice_id)` does not recognize the voice, it falls back to
`DEFAULT_DEEPGRAM_VOICE_ID` rather than send an unsupported model string to Deepgram. A language
other than `"en"` (the default) raises `ValueError("TTS_LANGUAGE_UNSUPPORTED")`. The result is a
`deepgram.TTS` with `encoding="linear16"`, `sample_rate=24000` and the Deepgram key.

`build_llm` supports exactly one provider/model pair. For `deepseek_direct` + `deepseek-flash` it either uses an
injected client or creates an `httpx.AsyncClient` whose transport is
`ObservedTransport(AsyncHTTPTransport(retries=0, limits=KEEPALIVE_LIMITS))`, wraps it in an
`AsyncOpenAI` pointed at `DEEPSEEK_BASE_URL` with `max_retries=0`, and builds `OwnedDeepSeekLLM`
with `extra_body={"thinking": {"type": "disabled"}}`.
When it owns the HTTP client it also assigns `llm.warm_connection = HttpWarmup(http_client,
f"{DEEPSEEK_BASE_URL}/models", key)`, on the comment that this is the same pool the SDK uses for
completions, so the turn reuses that connection. Any other pair raises
`ValueError("Unsupported LLM configuration")`.

`OwnedClientMixin` gives the LLM wrappers a way to close only the clients the factory created. An
injected client belongs to the caller, so `application_client` stays `None` and `aclose` leaves it
open.

`DeepgramSpeedController` applies speaking pace through the plugin's `update_options(speed=...)`.
`supports_speed` accepts only voice ids ending in `-en` or `-es`. `apply` returns `None` and sends
nothing for an unsupported voice; otherwise it clamps the value with `clamp_speaking_speed`. A
default speed on a fresh TTS object is recorded without calling `update_options`, because the
plugin default is already 1.0. Any other speed change calls `update_options` and records the value.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `DEEPSEEK_BASE_URL` | `"https://api.deepseek.com/v1"` | Base URL for the DeepSeek SDK client. |
| `SPEAKING_SPEED_MIN` / `SPEAKING_SPEED_MAX` / `SPEAKING_SPEED_DEFAULT` | `0.8` / `1.2` / `1.0` | Contract interval for speaking speed. |
| `OwnedClientMixin` | `OwnedClientMixin(*, client, owns_client=False, **kwargs)` | Stores `application_client = client if owns_client else None`; `aclose` awaits `super().aclose()` and then closes the application client. |
| `clamp_speaking_speed` | `(value: object) -> float` | A `bool` or non-number -> `1.0`; otherwise clamped to 0.8–1.2. |
| `DeepgramSpeedController` | `DeepgramSpeedController(voice_id: str = "")` | Holds the voice id, the last TTS object and the last applied speed. |
| `DeepgramSpeedController.supports_speed` | static `(voice_id: str) -> bool` | `voice_id.endswith(("-en", "-es"))`. |
| `DeepgramSpeedController.apply` | `(tts: Any, value: object) -> float \| None` | Unsupported voice -> `None` and nothing sent; otherwise clamp and return the speed. Calls `tts.update_options(speed=...)` only when the TTS object or the speed changed; a default speed on a fresh TTS is recorded without the call. |
| `DeepgramVoiceController` | `DeepgramVoiceController(voice_id: str)`; `apply(tts, voice_id) -> str \| None` | Live voice switch (#112). Holds the voice speaking now. `apply` returns `None` for a missing or unknown voice and sends nothing; a known voice different from the current one calls `tts.update_options(model=...)` (audio already being spoken finishes in the old voice; the plugin keeps the speed). Returns the voice speaking. |
| `built_voice_id` | `(pipeline: dict) -> str` | The voice `build_tts` really uses: the configured Aura-2 voice, or `DEFAULT_DEEPGRAM_VOICE_ID` for an unknown one. |
| `voice_controller_for` | `(pipeline: dict) -> DeepgramVoiceController` | Starts the controller from `built_voice_id(pipeline)`. |
| `speed_controller_for` | `(pipeline: dict) -> DeepgramSpeedController` | Builds a controller from `pipeline["tts"]["voice_id"]`, treating a missing or `None` TTS mapping or voice as `""`. |
| `tts_budget_provider` | `(pipeline: dict) -> str` | Always `"deepgram_tts"`, the shared-ledger key. |
| `build_tts` | `(config: dict, credentials: dict[str, str])` | Reads `config["tts"]`; an unknown provider or voice falls back to `DEFAULT_DEEPGRAM_VOICE_ID`; a non-`en` language raises `TTS_LANGUAGE_UNSUPPORTED`; returns `deepgram.TTS(model=voice_id, encoding="linear16", sample_rate=24000, api_key=...)`. |
| `OwnedDeepSeekLLM` | marker class | `OwnedClientMixin` + `openai.LLM`; closes an owned client on `aclose`. |
| `build_llm` | `(config: dict, credentials: dict[str, str], *, client=None)` | Exactly one supported pair, `deepseek_direct` + `deepseek-flash`; anything else raises `ValueError("Unsupported LLM configuration")`. |
| `build_providers` | `(config: dict, credentials: dict[str, str])` | Returns `{"stt", "llm", "tts"}`; there is no fallback model. |

### Callers in `main.py`

- `entrypoint` calls `build_providers(config, provider_credentials(values, config["llm"]["provider"]))`
  and passes the mapping to `AgentSession`.
- `SarjyAgent.__init__` calls `speed_controller_for(pipeline)` and `tts_budget_provider(pipeline)`.
- `_apply_voice_settings` calls `self.speaking_speed_control.apply(tts, speed)` with the compiled
  settings value.
- `main.py` never calls `build_tts`, `build_llm`, `ObservedTransport` or
  `HttpWarmup` directly; it reaches them through `build_providers`.

### Invariants and failure handling

- The speaking-speed clamp is worker-side and independent of the stored settings, so a stale or
  tampered snapshot can never send a value outside the contract interval.
- An unsupported voice is refused honestly: nothing is sent and `None` is returned. The controller
  does not pretend the speed was applied.
- `update_options` is called only on a change because it refreshes the connection pool; a fresh TTS
  with the default speed is recorded without that cost.
- An unknown or previously saved non-Deepgram provider/voice falls back to the default Deepgram
  voice rather than sending an unsupported model string.
- An invalid LLM pair raises at call start rather than constructing a provider silently.
- `OwnedClientMixin` closes only factory-created clients; an injected client remains the caller's
  responsibility.
- The DeepSeek warm-up uses the same `httpx` pool as completions, so the warm connection is the one
  the turn reuses.

### Tests

`tests/test_provider_factory.py` pins provider construction and the client ownership rules;
`tests/test_worker_speaking_speed.py` and `tests/test_deepgram_tts.py` pin the speed controller and
TTS options; `tests/test_worker_connections.py` pins the keepalive limits and warm-up pool;
`tests/test_context_provider_trust.py` checks the provider boundary.

## `snapshot_request.py`

### Purpose

`snapshot_request.py` is the read-only compatibility layer for frozen pre-`ModelRequest` turn
snapshots. It validates a stored record against its identity, order, text, revision and canonical
hash, then re-renders any legacy privileged `system` memory or tool message through the current
lower-trust envelope.

The module docstring gives the reason: older snapshots promoted stored memory and tool output into
provider `system` messages. Replay never restores that privileged projection. A compatible legacy
record is validated against its stored identity, order, text, revision and canonical hash, then
re-rendered through the same lower-trust envelope the compiler uses. The stored snapshot is never
mutated.

### Where it sits

`main.SarjyAgent._reply_request` calls `snapshot_request(snapshot, turn_id)` for every reply that
reaches the model, with the turn the snapshot was compiled for rather than `current_turn`, which a
later utterance may have moved. `scripts/profile_turn.py` calls it for cost measurement. The module
is pure: it calls domain helpers (`prompt_sha256`, `provider_role`, `untrusted_data_message`,
`validate_assembly`, `pipeline_policy`) and performs no HTTP or database work.

### Walkthrough

`snapshot_request` requires a mapping. When the mapping contains `model_request`, it dispatches to
`_model_request_replay`; otherwise to `_metadata_replay`. Every `KeyError`, `ValueError` or
`TypeError` is wrapped in `SnapshotCompatibilityError`, whose code and message are both
`SNAPSHOT_INCOMPATIBLE`, so a caller cannot mistake a corrupt frozen record for a valid prompt.

`_model_request_replay` validates the stored `model_request` with `ModelRequest.model_validate`,
checks that its `turn_id` and `selection.revision` match the stored values, and checks that the
stored `messages` equal the request's message dumps. `_validate_hash` is mandatory here: the
snapshot must carry `canonical_prompt_sha256` and it must equal `prompt_sha256(messages)`. When
`manifest` or `pipeline_config` is present, `_validate_manifest` requires both to be mappings, runs
`validate_assembly`, and cross-checks the manifest's included/excluded ids against the selection;
`_validate_selection_identity` cross-checks optional top-level id lists. `_safe_projection` then
validates the selection entries against the messages. If no entry needed conversion, the original
validated request is returned unchanged (preserving unknown fields); otherwise a `ModelRequest` is
validated from a JSON dump with the safe messages and a rebuilt selection.

`_metadata_replay` handles the older manifest/messages shape. It requires both `manifest` and
`pipeline_config` mappings, calls `validate_assembly`, requires the top-level included/excluded id
lists to equal the manifest lists, requires one message per included id with a non-empty list
starting with `system`, and requires `manifest["turn_id"]` to equal the requested turn. It then
builds `ContextEntry` objects with ids and roles from `_legacy_role`, projects them safely, and
returns a `ModelRequest` with a fresh `attempt_id` (`uuid4`), `instructions` from the first message,
`settings=None`, `settings_revision=None`, `response_policy=pipeline_policy(pipeline)` and
`language=_pipeline_language(pipeline)`.

`_safe_projection` is the trust boundary. It requires equal lengths, at least one entry, and entry 0
and message 0 to be `system`. Every entry text must equal the stored message content. Index 0
stays a privileged system message. For every later system message, content decides provenance:
`_legacy_role` derives `memory` from the `Memory: ` prefix or `tool` from `Tool result (<name>): `,
the derived role must match the stored selection role, and `_legacy_record` extracts the text and
optional tool name; the result is re-rendered as a `user` message built by
`untrusted_data_message(entry.id, entry.role, text, source)`. Non-system messages must have exactly
`provider_role(entry.role)` or the projection fails.

`_rebuilt_selection` and `_metadata_selection` rebuild a `ContextSelection` from the safe messages
and original revision/excluded ids. `_pipeline_language` reads `pipeline.get("llm", {})`: a present
value that is not a mapping raises `INVALID_PIPELINE_LLM`, while an absent `llm` yields the default
`"en"`. A present mapping returns its `language` when that is `"ar"` or `"en"`, and `"en"`
otherwise.

### Symbols

| Symbol | Signature | Behavior |
|---|---|---|
| `INSTRUCTION_ROLES` | `frozenset({"system", "user", "assistant"})` | Roles accepted in a stored message list. |
| `MEMORY_PREFIX` | `"Memory: "` | Legacy memory-message prefix. |
| `TOOL_PREFIX` | `"Tool result ("` | Legacy tool-message prefix. |
| `TOOL_SEPARATOR` | `"): "` | Separates the tool name from its output. |
| `SnapshotCompatibilityError` | subclass of `ValueError` | `code = "SNAPSHOT_INCOMPATIBLE"`; message always `"SNAPSHOT_INCOMPATIBLE"`. |
| `snapshot_request` | `(snapshot, turn_id) -> ModelRequest` | Validates the mapping and dispatches to the `model_request` or metadata replay; wraps `KeyError`/`ValueError`/`TypeError` as `SnapshotCompatibilityError`. |
| `_model_request_replay` | `(snapshot: Mapping, turn_id: str) -> ModelRequest` | Validates the stored request, turn/revision, exact messages, canonical hash, optional manifest and optional selection ids; returns the original request when nothing needed conversion, otherwise a rebuilt request. |
| `_metadata_replay` | `(snapshot: Mapping, turn_id: str) -> ModelRequest` | Rebuilds a `ModelRequest` from the older manifest/messages shape. |
| `_message_list` | `(messages) -> list[dict[str, str]]` | Requires a non-string, non-bytes sequence of mappings with a role in `INSTRUCTION_ROLES` and a string content; returns normalized `{"role", "content"}` dicts. |
| `_validate_hash` | `(snapshot: Mapping, messages) -> None` | Requires `canonical_prompt_sha256`; compares it with `prompt_sha256(messages)`. Errors `MISSING_CANONICAL_HASH`, `HASH_MISMATCH_SNAPSHOT`. |
| `_validate_manifest` | `(snapshot: Mapping, selection: ContextSelection) -> None` | Skips when both `manifest` and `pipeline_config` are absent; otherwise both must be mappings, `validate_assembly` runs, and manifest included/excluded ids, when present, must match the selection (`MANIFEST_SELECTION_MISMATCH`, `MANIFEST_EXCLUSION_MISMATCH`). |
| `_validate_selection_identity` | `(snapshot: Mapping, selection: ContextSelection) -> None` | Optional top-level included/excluded lists must match (`SELECTION_ID_MISMATCH`, `SELECTION_EXCLUSION_MISMATCH`). |
| `_legacy_role` | `(index: int, message: Mapping[str, str]) -> str` | Index 0 must be `system`; later `user`/`assistant` pass through; a later `system` whose text starts with `Memory: ` -> `memory`, or `Tool result (` with `): ` -> `tool`; otherwise `UNATTRIBUTED_SYSTEM_MESSAGE` or `INVALID_LEGACY_MESSAGES`. |
| `_safe_projection` | `(entries, messages) -> tuple[list[dict[str, str]], bool]` | Requires equal lengths, non-empty, entry 0 and message 0 `system`; checks each entry text against the stored content; keeps index 0 as system; re-renders later system messages as `user` with `untrusted_data_message`; requires non-system messages to use `provider_role(entry.role)`. Errors `SELECTION_MESSAGE_MISMATCH`, `INSTRUCTIONS_NOT_SYSTEM`, `SELECTION_TEXT_MISMATCH`, `SELECTION_ROLE_MISMATCH`. |
| `_rebuilt_selection` | `(selection, messages) -> ContextSelection` | Rebuilds the selection with the re-rendered messages' roles and the original revision/excluded ids. |
| `_metadata_selection` | `(revision, entries, messages, excluded_ids) -> ContextSelection` | The same rebuild for the metadata path. |
| `_pipeline_language` | `(pipeline: Mapping) -> str` | Reads `pipeline.get("llm", {})`; a present non-mapping raises `INVALID_PIPELINE_LLM`, an absent `llm` returns `"en"`. Returns the mapping's `language` when it is `"ar"` or `"en"`, otherwise `"en"`. |
| `_legacy_record` | `(entry: ContextEntry) -> tuple[str, str \| None]` | Splits the `Memory: ` or `Tool result (<name>): ` prefix; otherwise `UNATTRIBUTED_SYSTEM_MESSAGE`. |

### Callers in `main.py`

- `_reply_request` calls `snapshot_request(snapshot, turn_id)` with the turn from
  `self.prepared[user.id]["turn_id"]`, then applies Wordle tool filtering and continuation
  assembly to the returned request.

### Invariants and failure handling

- All compatibility failures become one typed exception with code `SNAPSHOT_INCOMPATIBLE`; the
  caller cannot treat a corrupt frozen record as a valid prompt.
- A legacy snapshot is never mutated: conversion produces fresh message dicts and a fresh request.
- For later system messages, stored selection roles are not trusted. Content decides provenance
  through `_legacy_role`, and a mismatch raises `SELECTION_ROLE_MISMATCH`.
- The canonical hash is mandatory for `model_request` replay. The manifest is optional so minimal
  snapshots still replay, but missing identity or hash is never silently trusted beyond the
  top-level fields.
- The metadata path always creates a fresh attempt id and leaves `settings` unset, because the
  older shape did not store them; a minimal snapshot is rejected for missing identity/hash, not
  reconstructed from guesses.
- Untrusted text goes through `untrusted_data_message`, and provider roles come from
  `provider_role(entry.role)`, so replay cannot re-privilege stored memory or tool output.

### Tests

`tests/test_legacy_request.py` covers frozen-request preservation, typed failures for corrupted
messages/revision/turn/manifest, and replay through the API without rewriting history.
`tests/test_context_provider_trust.py` covers the provider-role projection.
