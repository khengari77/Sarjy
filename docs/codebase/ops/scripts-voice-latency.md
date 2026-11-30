# Voice latency probe

`scripts/voice_latency_probe.py` drives a real LiveKit call and records per-phrase latency
rows; `scripts/voice_latency_stats.py` holds every decision about those rows so it can be
tested without a network, clock or audio device. `scripts/voice_latency_phrases.json` is
the phrase set both halves use. Only the `synthesize` and `run` subcommands touch the
network, and both refuse to do so without `--live`.

[Back to the ops index](README.md)

## `scripts/voice_latency_phrases.json`

A JSON array of 20 phrase records with `id`, `category` and `text`. Categories are `chat`
(8), `ui_command` (4), `memory` (4), `weather` (2) and `negative` (2). It is loaded by
`load_phrases`; `synthesize` renders one WAV per record and `run` refuses to start when any
phrase WAV is missing. The `memory` phrases modify the identity's stored data, which
`_run_probe` warns about before the first session.

## `scripts/voice_latency_probe.py`

- **Purpose**: the I/O shell of the probe. `synthesize` creates the 20 phrase WAVs once
  through Deepgram TTS; `run` drives a real LiveKit call and streams latency rows to JSONL;
  `report` is always offline and reads only those rows.
- **Usage**:
  - `uv run python scripts/voice_latency_probe.py synthesize [--out PATH] --live`
    (`--out` default `artifacts/voice-probe`);
  - `uv run python scripts/voice_latency_probe.py run --api URL [--rounds 1] [--out PATH]
    [--audio-dir PATH] [--cookie-env NAME] [--cookie-name {sarjy_demo,sarjy_account}]
    --live` (`--out` default `artifacts/voice-latency.jsonl`, `--audio-dir` default
    `artifacts/voice-probe`, `--cookie-name` default `sarjy_demo`);
  - `uv run python scripts/voice_latency_probe.py report FILE [FILE...]` (one or two files;
    two are printed side by side).
  - `synthesize` and `run` print `<command> requires --live; refusing to touch the network
    or provider key.` and exit 2 without it.
- **How a run works**: authenticate (explicit cookie from `--cookie-env`, or a demo-session
  POST), create a conversation, then per round up to `MAX_SESSIONS_PER_ROUND = 3` sessions.
  Per session it starts a voice session, connects an `rtc.Room`, publishes a synthetic
  microphone track, waits for the agent participant (`AGENT_JOIN_TIMEOUT_S = 20`), records
  the connect latency, waits for the greeting to finish, then plays each phrase WAV.
- **Timing convention**: onsets are stamped when agent audio arrives at the probe, so every
  reported latency includes the downlink delay (docstring). `t=0` for a phrase turn is the
  end of the probe's own playback (`Microphone.reference_s` is taken after the last frame is
  queued plus `source.queued_duration`).
- **Bounds and stop conditions**: a session stops at `SESSION_LIMIT_S = 480` (the API gives
  sessions ten minutes), `MAX_CONSECUTIVE_TIMEOUTS = 5` timeouts abort the round with an
  `aborted` row, room/agent waits time out at 20 s (greeting wait 60 s), teardown has
  `TEARDOWN_TIMEOUT_S = 10` per step, and SIGTERM/SIGINT cancel the probe task once so
  cleanup still runs. An existing `--out` file is refused (`FileExistsError`), and every row
  is written immediately so an interrupted run keeps its evidence.
- **Rows** (JSONL, each with its own `type`): `meta` (`utc`, `git_head`, `api_host_kind`,
  `rounds`, `phrase_count`, `cookie_name`), `connect` (`connect_ms`), `phrase` (`round`,
  `id`, `category`, `outcome`, `late_reply`, `latency_ms` when answered), plus `incomplete`,
  `session_failed`, `aborted` and `end_failed`.
- **Report**: one file prints a category table (n, answered, timeouts, invalid, p50, p95,
  max; p95 shows `n<20` below `MIN_P95_ANSWERS`) and the connect summary. Two files print
  both git heads, refuse to compare when the meta rows differ in `rounds`,
  `phrase_count`, `api_host_kind` or `cookie_name` (exit 2), warn when answered/timeout
  counts differ per phrase id, and print the two tables side by side.
- **Exit codes**: 0 success; 2 refusal, missing `DEEPGRAM_API_KEY`, missing phrase audio,
  existing output file, authentication failure, or a failed comparison; 3 aborted by
  consecutive timeouts; 130 cancelled by a signal or `KeyboardInterrupt`.
- **Env vars**: `DEEPGRAM_API_KEY` (synthesize), plus the env var named by `--cookie-env`
  whose value is used as the cookie. The API URL itself is a flag.
- **Money / hosted services**: **spends money**. `synthesize --live` calls Deepgram TTS.
  `run --live` creates real API sessions and a real LiveKit room, so STT/TTS/LLM providers
  are used for every phrase. `report` is offline.
- **Who runs it**: a human measuring call latency. Guards are pinned by
  `tests/test_voice_latency_probe_guard.py`, the pure logic by
  `tests/test_voice_latency_stats.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `_install_cancel_handlers` | Registers SIGTERM/SIGINT handlers that cancel the task once; returns the installed signals. |
| `Phrase` | Frozen phrase record: id, category, text. |
| `SessionRemaining` | The phrases left for the next session, with an `aborted` flag that stops the round. |
| `load_phrases` | Reads the phrase JSON into `Phrase` records. |
| `_api_url` | Joins the API base and a path, tolerating bases that already end in `/v1` or `/api`. |
| `_require_live` | Returns 2 (after the refusal message) when `--live` is absent. |
| `_check_wav` | Requires 16 kHz mono PCM16; otherwise exits with the observed shape. |
| `load_wav` | Reads a checked WAV into an int16 array. |
| `load_phrase_audio` | Loads a phrase and trims it at the end of the last loud window (`speech_end_index`); exits when no speech is found. |
| `synthesize` | One Deepgram speak request per missing phrase WAV, written via a temp file after a format check; exits 2 without a key. |
| `JsonlSink` | Opens the output in exclusive mode and writes one JSON object per line, unbuffered per line; usable as a context manager. |
| `AgentMonitor` | Merges one `AudioOnset` detector per agent track. |
| `AgentMonitor.feed` | Feeds samples to the track's detector, records the earliest onset and sets the onset event. |
| `AgentMonitor.reset_turn` | Clears every detector and the recorded onset between phrases. |
| `AgentAudio` | Consumes every subscribed agent audio track on the probe loop. |
| `AgentAudio.attach` | Starts one consumer task per track sid, ignoring duplicates. |
| `AgentAudio._consume` | Reads the `rtc.AudioStream`, converts frames to int16, derives the frame timestamp and feeds the monitor. |
| `Microphone` | One real-time 10 ms task that sends silence by default and the phrase when asked. |
| `Microphone.play` | Queues a phrase and waits for playback to finish or the task to die; raises `microphone stalled` / `microphone stopped during playback`. |
| `Microphone._loop` | The frame clock: fills 10 ms frames from the queued phrase or silence, sets `reference_s` at the end of playback. |
| `_json_request` | `httpx` request that raises on non-2xx and returns parsed JSON (or `{}` for an empty body). |
| `_cookie_value` | Reads the cookie value from the named env var; exits when it is unset. |
| `_origin` | The Origin header the web proxy requires. |
| `_authenticate` | Sets the explicit cookie, or creates a demo session and keeps only the cookie value. |
| `_new_conversation` | Creates a conversation and returns its id. |
| `_start_session` | Starts a voice session for the conversation and returns it with the start timestamp. |
| `_end_session` | Ends the session, retrying once after 1 s; returns whether it succeeded. |
| `_is_agent_audio` | Audio track published by an agent participant. |
| `_is_authentication_error` | `httpx.HTTPStatusError` with 401 or 403. |
| `_bind_room` | Subscribes the audio consumer to agent tracks as they appear. |
| `_attach_existing_audio` | Attaches agent tracks that were already published before binding. |
| `_wait_agent` | Waits for the agent participant with the join timeout. |
| `_wait_greeting` | Waits for the greeting to start and then go silent for `GREETING_SILENCE_S`; returns after 20 s if no greeting started, and after 60 s unconditionally. |
| `_write_phrase_row` | Writes one `phrase` row. |
| `_write_incomplete` | Writes an `incomplete` row listing the remaining phrase ids and an optional error. |
| `_write_session_failed` | Writes a `session_failed` row with an exception class name only (text can carry tokens). |
| `_wait_turn_start` | Waits for 1 s of agent silence before the phrase; returns `False` when the 30 s window expires. |
| `_await_turn` | Polls the turn state machine, feeding monitor activity and the first confirmed onset. |
| `_wait_barge_silence` | Waits (bounded by the silence window) for the agent to go quiet after a barge-in. |
| `_play_phrase` | Full phrase flow: wait for silence, reset the monitor, play, record the onset/reference, await the decision, write the row, settle after a barge-in. |
| `_run_session` | One session: connect, publish microphone, wait for agent and greeting, play phrases within the time limit, honour the consecutive-timeout abort, and always tear down and end the session. |
| `_run_round` | Creates the conversation and runs sessions until the phrase list is done or the session cap is hit; maps authentication to exit 2 and writes `incomplete` otherwise. |
| `_git_head` | `git rev-parse HEAD` for the meta row, `unknown` on any failure. |
| `_api_host_kind` | `local` for localhost/`*.local`, else `remote`. |
| `_meta_row` | The `meta` row. |
| `_run_probe` | Validates that every phrase WAV exists, loads them, opens the sink, writes meta, authenticates, installs signal handlers, and runs the rounds; returns the exit code. |
| `_read_rows` | Reads JSONL rows, counting unparsable lines and reporting the count. |
| `_fmt` | One decimal place, `-` for `None`. |
| `_cells` | The seven table cells for a phrase bucket (`n<20` for a missing p95). |
| `_table_line` | Fixed-width row formatter. |
| `_print_connect` | One-line connect summary. |
| `_print_single` | Category table for one file. |
| `_print_side_by_side` | Two-file comparison table over the union of categories. |
| `_read_meta` | The first `meta` row, `{}` when absent. |
| `_meta_mismatch` | Meta keys whose values differ between two runs. |
| `_missing_phrases` | `rounds x phrase_count` minus the phrase rows actually present. |
| `_print_meta` | Prints each file's `git_head`. |
| `_warn_count_difference` | Warns for phrase ids whose answered/timeout counts differ between runs. |
| `report` | The offline report described above; returns 2 for a wrong file count, a meta mismatch, or an incomplete two-file comparison (a single-file run only warns about missing phrases). |
| `_parser` | argparse subparsers and flags. |
| `main` | Dispatch: `report` directly, otherwise the live guard, then synthesize or the async probe. |

## `scripts/voice_latency_stats.py`

- **Purpose**: pure statistics and turn decisions for the probe: percentiles, speech onset
  detection and the per-phrase state machine. No CLI, no I/O, no clock (docstring). Imported
  by `voice_latency_probe.py` (both as a sibling module and as `scripts.voice_latency_stats`)
  and by tests.
- **Usage**: imported as a module (`import voice_latency_stats`); there are no flags and no
  entry point.
- **Timing constants**: `TURN_SILENCE_S = 1.0`, `SILENCE_WINDOW_S = 30.0`,
  `ANSWER_TIMEOUT_S = 20.0`, `LATE_SILENCE_S = 5.0`, `LATE_WINDOW_S = 30.0`,
  `BARGE_SILENCE_S = 1.5`; audio windows are 20 ms with `SPEECH_THRESHOLD = 300` for
  trimming and `DEFAULT_THRESHOLD = 200` for onset detection; p95 is withheld below
  `MIN_P95_ANSWERS = 20` answered rows.
- **Outcomes**: `answered`, `timeout`, `barge_in`, `not_silent`, `stale`; the last three are
  counted as `invalid` in the report.
- **Env vars / money**: none; nothing here can spend money or reach the network.
- **Who runs it**: imported by the probe and the tests; pinned by
  `tests/test_voice_latency_stats.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `Bucket` | TypedDict for one category: `n`, answered, timeouts, invalid, p50/p95/max. |
| `ConnectBucket` | TypedDict for connect rows: `n`, p50, max. |
| `IdCounts` | TypedDict for per-phrase-id answered/timeout counts. |
| `percentile` | Linear interpolation between ranks; rejects an empty sequence or `q` outside 0-100. |
| `speech_end_index` | Exclusive end of the last 20 ms window whose RMS exceeds the threshold; 0 when silent. |
| `_number` | Float value of a numeric field, `None` otherwise. |
| `_bucket` | Summarises phrase rows into a `Bucket`, counting invalid outcomes separately and hiding p95 below 20 answers. |
| `summarize` | Groups phrase rows by category and adds an `overall` bucket; meta/connect/failure rows are ignored. |
| `connect_summary` | `ConnectBucket` over `connect` rows. |
| `turn_counts` | Per-phrase-id answered/timeout counts for before/after comparison. |
| `PhraseTurn` | Pure state machine driven by timestamps: `pre` -> `playing` -> `awaiting` -> `late` -> `done`. |
| `PhraseTurn.begin` | Opens the pre-phrase silence window. |
| `PhraseTurn.observe_agent` | Records the monitor's active flag and latest activity time. |
| `PhraseTurn.silence_ready` | True once the agent has been silent for `TURN_SILENCE_S` in `pre`. |
| `PhraseTurn.silence_expired` | True once the silence window (`SILENCE_WINDOW_S`) is used up. |
| `PhraseTurn.mark_not_silent` | Records `not_silent` when the silence wait failed. |
| `PhraseTurn.phrase_started` | Moves to `playing` (only allowed from `pre`). |
| `PhraseTurn.agent_started` | Records a confirmed onset and decides: in `pre` it only marks activity; before the phrase start -> `stale`; between the phrase start and the reference -> `barge_in`; at or after the reference -> `answered`. |
| `PhraseTurn.reference_reached` | Starts the answer timeout from the playback reference. |
| `PhraseTurn.poll` | Advances the timeout and late-reply windows; the late window is a hard cap that still ends in `timeout`. |
| `PhraseTurn.barge_silence_ready` | True when the agent has been silent long enough after a barge-in. |
| `PhraseTurn.latency_ms` | Answered latency in ms from reference to onset, else `None`. |
| `AudioOnset` | Finds confirmed speech runs in int16 chunks at any frame size. |
| `AudioOnset.fed` | Buffers the tail, scans complete 20 ms windows, marks activity after two loud windows, and returns the first onset once eight consecutive loud windows (160 ms) confirm it. |
| `AudioOnset.reset` | Clears the buffer and all detector state between phrases. |
