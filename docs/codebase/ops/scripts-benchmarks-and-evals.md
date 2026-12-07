# Benchmark, evaluation and profiling scripts

Manual tools for measuring routing quality, memory policy, greeting
assets and per-turn CPU cost. One of them spends money (`generate_greetings.py --live`),
and the Jev evaluation scripts use a metered/quota API.
None is part of CI.

[Back to the ops index](README.md)

## `scripts/generate_greetings.py`

- **Purpose**: pre-render the English greeting MP3s that the browser plays at call start
  (the worker does not use them). The default run is an offline dry run that prints voices,
  files and exact character count; `--live` sends those texts to Deepgram TTS.
- **Usage**:
  - `uv run python scripts/generate_greetings.py` — dry run;
  - `--live` — call Deepgram TTS;
  - `--force` — regenerate even when the text hash is unchanged;
  - `--voice ID` — repeatable, restricts to that catalog voice (unknown ids fail through
    `parser.error`);
  - `--upgrade-manifest` — offline: add per-clip text/settings fields to an existing
    manifest from the files on disk.
- **What it does**: texts come from `apps/api/app/domain/intro.py` (`INTRO["en"]` for
  `full`, `SHORT_GREETING["en"]` for `short`); voices from
  `apps/api/app/domain/deepgram_voices.py`. Per clip it writes
  `apps/web/static/greetings/<voice_id>/<kind>.mp3` and, after every completed clip, the
  manifest `apps/web/static/greetings/manifest.json` (`MANIFEST_VERSION = 2`,
  `KINDS = ("full", "short")`, MP3 at `bit_rate="48000"`). A clip is skipped when the
  manifest entry matches the current text hash, encoding and bit rate and the file's byte
  count and SHA-256 match. Requests retry `MAX_ATTEMPTS = 3` times: timeouts retried
  immediately, HTTP 429 after `Retry-After` (capped at `MAX_RETRY_WAIT_S = 30`), 5xx
  immediately; the last attempt raises.
- **Writes**: bytes and the manifest are written to a temp file in the target directory and
  renamed, so a partial file or an entry for a file that is not on disk cannot appear.
- **Inputs/outputs**: the intro texts + `DEEPGRAM_API_KEY` -> MP3s and the manifest;
  stdout plan (`Greeting audio plan (dry run|live)`, `Voices:`, per-clip `skip`/`generate`,
  `Files to write:`, `Total characters:`); errors on stderr per voice.
- **Env vars**: `DEEPGRAM_API_KEY` (only needed with `--live`).
- **Money / hosted services**: **spends money** on Deepgram TTS with `--live` and, per the
  docstring, does not reserve against the production daily character ledger (it is
  explicitly a separate development generation).
- **Who runs it**: a human generating assets (`docs/greeting-assets.md`); the offline logic
  is pinned by `tests/test_greeting_assets.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `PlannedClip` | Frozen plan row: voice id, kind, text, target path, skip. |
| `_sha256` / `_text_sha256` | File/text SHA-256 helpers. |
| `_load_manifest` | Reads the manifest object, `{}` when missing, `ValueError` when not an object. |
| `_voice_entries` | The manifest's `voices` object. |
| `_recorded_entry` | One voice/kind entry when it is an object. |
| `_file_matches` | Recorded byte count and SHA-256 match the file on disk. |
| `_settings_match` | Recorded text hash, encoding and bit rate match the current settings. |
| `_plan` | Builds `PlannedClip`s and the skip decision per clip. |
| `_retry_after_seconds` | `Retry-After` as seconds (numeric or HTTP date), clamped to 0-30, default 1. |
| `_post_with_retries` | The retry policy described above. |
| `_synthesize` | One Deepgram speak request; rejects an empty body. |
| `_write_bytes` / `_write_manifest` | Atomic temp-file-then-rename writes. |
| `_display_path` | Repo-relative path for messages. |
| `_describe_error` | `HTTP <status>` or the exception class name. |
| `_current_texts` | Manifest `texts` block: hash and character count per kind. |
| `_entry_for` | Manifest entry for a written file. |
| `_print_plan` | The dry-run/live plan output. |
| `_selected_voice_ids` | Catalog order, or the de-duplicated `--voice` values. |
| `_validate_voice_ids` | Rejects ids that are not in the catalog. |
| `generate` | Plan, print, then (live) synthesize, write, update and re-write the manifest; returns 0, 1 when any voice failed, 2 when the key is missing. |
| `upgrade_manifest` | Offline manifest upgrade from files on disk; 1 for unknown voices or missing files, 2 for a missing/empty manifest. |
| `main` | argparse and dispatch. |

## `scripts/jev_memory_eval.py`

- **Purpose**: live evaluation of the Jev `memory_op` decision over
  `tests/fixtures/jev_memory_live_cases.json`. The docstring states it is manual, never run
  in CI, and makes quota calls.
- **Usage**: `PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_memory_eval.py`
  (no flags).
- **What it does**: for each case, posts `build_ui_request(case["text"])` to
  `JEV_ENDPOINT` with a bearer key, parses the response with `parse_ui_response`, and
  compares the forced memory tool decision (the tool whose `FORCED_MEMORY_THRESHOLDS`
  probability is reached) with the case's `expected` value. Mismatches print
  `MISS ... want=... got=... (choice:probability)`; the summary is
  `correct N/M latency ms: median ... p90 ... max ...`. A missing key exits with
  `JEV_API_KEY is not set`; the key is never printed.
- **Inputs/outputs**: the fixture -> stdout only.
- **Env vars**: `JEV_API_KEY`.
- **Money / hosted services**: **metered/quota** calls to the Jev API.
- **Who runs it**: a human following `docs/jev-ui-eval.md` / `docs/jev-ui-commands.md`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `main` | Key guard, loop over the fixture, accuracy and latency summary. |

## `scripts/jev_observer_eval.py`

- **Purpose**: live evaluation of the background memory observer's Jev questions over
  `tests/fixtures/jev_observer_live_cases.json` (19 turns labelled `save` or `skip`: lasting
  facts about the speaker or someone in their life, against chit-chat, moods, one-off events,
  tasks and questions). Manual, never run in CI, makes quota calls. Jev alone decides; no
  regex or extraction runs.
- **Usage**: `PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_observer_eval.py`.
- **What it does**: posts `build_observer_request(case["text"])` to `JEV_ENDPOINT`, parses it
  with `parse_observer_response` and compares the Automatic-mode `observer_plan` (with the
  keyword floor) with `expected`. Output is the same `MISS ...` lines and
  `correct N/M latency ms: ...` summary as `jev_memory_eval.py`.
- **Results**: 2 Dec, 13/19 with the old fact question (every fact about another person
  missed), 19/19 after it was widened to people in the speaker's life; median 189 ms. Still
  19/19 after R1 narrowed the negation question (a correction that states the new value is
  saved, not skipped); median 252 ms.
- **Env vars**: `JEV_API_KEY`. **Money**: metered/quota Jev calls.

| Symbol | What it does |
|---|---|
| `main` | Key guard, loop over the fixture, accuracy and latency summary. |

## `scripts/jev_answer_eval.py`

- **Purpose**: live evaluation of Jev's `answer` question (yes / no / other to an open question) over
  `tests/fixtures/jev_answer_live_cases.json`; manual, never in CI, paid-quota calls. Results:
  [`docs/jev-answer-eval.md`](../../jev-answer-eval.md).
- **Usage**: `PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_answer_eval.py [--limit N] [--latency N]
  [--out PATH]`.
- **What it does**: validates the fixture before any call, sends the production UI request per reply, and scores
  "before" (the exact word sets) against "after" (exact words, then Jev's confident answer, dropped when Jev heard
  another request) for a call question and a memory question. `--latency N` times N paired requests with and
  without the answer question, alternating order.

| Symbol | What it does |
|---|---|
| `label` | `True`/`False`/`None` → `yes`/`no`/`other`. |
| `exact_labels` | The exact word sets' answer for a call question (`parse_call_confirmation`, asked `EndCall`) and a memory question (`parse_exclusion_confirmation`). |
| `jev_labels` | What the command path decides now: exact words first, then Jev's answer unless Jev heard another request (an end-call request still answers "End the call?"). |
| `percentile` | Nearest-rank percentile of a sorted list. |
| `build_report` | Correct, per-label and wrong-action counts for each of the four scorings, errors and latency. |
| `load_cases` | Reads and validates the fixture before the first paid call. |
| `_post` | One timed Jev request; any transport or JSON error is `None`. |
| `latency` | Paired with/without-answer timings, p50 and p90 each. |
| `main` | Key guard, loop, report file (written even when interrupted) and summary. |

## `scripts/jev_contradiction_eval.py`

- **Purpose**: live evaluation of the background save's contradiction decision over
  `tests/fixtures/jev_contradiction_live_cases.json` (22 labelled pairs of a saved fact and a
  new one: tea/espresso, sister doctor/pregnant, city moves, job changes, name, age, diet,
  allergies, other people). Manual, never run in CI, makes quota calls.
- **Usage**: `PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_contradiction_eval.py`.
- **What it does**: for each pair it reports "before" (the pre-R1 regex subject-slot rule) and
  "after" (Jev's replacement question, `build_replacement_request` with one saved fact), prints
  each pair either gets wrong, and the Jev latency.
- **Results**: 2 Dec, before (subject slots) 11/22, after (Jev) 22/22; Jev median 236 ms, p90
  281 ms. The slots missed every replacement worded as a change ("I moved to Dubai") and
  replaced "My sister is a doctor" with "My sister is pregnant".
- **Env vars**: `JEV_API_KEY`. **Money**: metered/quota Jev calls (22 per run).

| Symbol | What it does |
|---|---|
| `slot_replaces` | The pre-R1 rule: both parse, share `resolve_subject`, and the saved value or negation differs. |
| `jev_replaces` | One Jev replacement request; the verdict (`None` on any error) and the round trip in ms. |
| `main` | Key guard, loop over the fixture, before/after accuracy and latency summary. |

## `scripts/jev_wordle_eval.py`

- **Purpose**: score in-game Wordle intent on `tests/fixtures/jev_wordle_live_cases.json` (utterances said with
  the popup open, labelled guess, reveal, reset, quit, status, history or other). Manual, never in CI.
- **Usage**: `PYTHONPATH=apps/api uv run python scripts/jev_wordle_eval.py --grammar-only` (free), or with
  `JEV_API_KEY=...` and optional `--limit N --out PATH` for the paid run. `--rounds` asks the random-round options
  (`WORDLE_RANDOM_ENABLED`: `another` for a new word, `reset` for the same word) over
  `tests/fixtures/jev_wordle_rounds_game_live_cases.json`.
- **What it does**: scores three predictions per case: `grammar` (the shipped grammar and the worker's guess and
  close parsers alone), `jev` (the confident `wordle_game` answer of the same request the API sends) and
  `combined` (what ships: a grammar hit first, then Jev's game action). Each score reports `correct`,
  `false_actions` (a game action on a guess or other utterance), `actions_right` and `errors`; the JSON report is
  written in a `finally` block. A Jev "guess" counts as a guess in `combined` although the model still makes it.
- **Result, 2 Dec 2026**: grammar on main 21/50 (5/30 actions); grammar with the spoken-letter table 23/50; Jev and
  combined 49/50 (29/30 actions, 0 false actions, 0 errors), p50 268 ms. The one miss: "just tell me the answer"
  (Jev: other).
- **Symbols**:

| Symbol | What it does |
|---|---|
| `load_cases` | Reads and validates the fixture before any paid call. |
| `grammar_label` | The grammar's label for an utterance with the game open. |
| `combined_label` | Grammar hit first, then Jev's answer, else other. |
| `score` | Correct, false actions, actions right and errors for one prediction. |
| `jev_label` | One Jev call: its confident game action or guess/other, and the latency. |
| `main` | Arguments, key guard, the loop and the report. |

## `scripts/jev_ui_eval.py`

- **Purpose**: live evaluation of Jev UI-command classification over
  `tests/fixtures/jev_ui_live_cases.json`, with misses and latency recorded; the docstring
  says manual, never in CI, paid-quota calls.
- **Usage**: `PYTHONPATH=apps/api JEV_API_KEY=... uv run python scripts/jev_ui_eval.py
  [--limit N] [--out PATH] [--tones] [--lessons] [--rounds]`. `--rounds` sends the random-round request and runs
  `tests/fixtures/jev_wordle_rounds_open_live_cases.json`, where naming today's puzzle is `wordle:daily` and any
  other request to play is `wordle:open`. The script imports `app.domain.ui_routing` and
  `app.services.jev` at module level without inserting `apps/api` on `sys.path`, so the
  prefix is required even though the module docstring omits it. `--limit` must be at least
  1; `--out` is created before the first paid call so a bad path cannot discard results.
- **What it does**: validates the fixture before any call (`NONE`, `MULTI` or one of the
  `ACTION_LABEL` forms; a call control is labelled `confirm:<action>` because Jev never applies
  one directly, the application asks first; memory mode is `memory_mode:<off|ask|auto|default>`
  and memory undo `memory:undo`), posts each text to `JEV_ENDPOINT`, labels the decision
  (`parse_ui_response` -> `evaluate_ui_classification` -> `label`), prints each miss with
  route/family/detail gates, and writes a JSON report in a `finally` block so an
  interrupted paid run still saves its evidence. A report write failure exits 1.
- **Report shape** (from `build_report`): `n`, `correct`, `errors` (recorded as `ERR`), 
  `false_triggers` (expected `NONE`, got something), `wrong_action`, `missed`,
  `multi_wrong`, `per_expected` counts, `p50_ms`, `p95_ms` and every `cases` record; `main`
  adds `cases_expected` and `complete`.
- **Inputs/outputs**: the fixture -> stdout summary and optionally a JSON report.
- **Env vars**: `JEV_API_KEY`; `--out` is a path argument, not an env var.
- **Money / hosted services**: **paid/quota** Jev calls.
- **Who runs it**: a human (`docs/jev-ui-eval.md`); the report logic is pinned by
  `tests/test_jev_ui_eval_report.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `percentile` | Nearest-rank percentile over a sorted list. |
| `build_report` | The report described above, counting errors separately from clean misses. |
| `_valid_case` | Text is a string and `expected` is `NONE`, `MULTI` or a known action label. |
| `load_cases` | Reads the fixture, applies `--limit`, refuses an empty or malformed set. |
| `_action_label` | The label of a `UiActionDecision`'s action (`theme:...`, `captions:on`, `speed:+`, `tone:...`, `memory_mode:...`, or the class name). |
| `label` | Turns a decision object into the report label (`MULTI`, `voice:...`, `wordle:open` or `wordle:daily`, `theme:...`, `captions:...`, `speed:+` or `speed:-`, or the action class name). |
| `main` | argparse, key guard, paid loop, miss output, report writing. |

## `scripts/memory_policy_baseline.py`

- **Purpose**: offline baseline for the labelled memory-policy set: run the keyword
  sensitivity floor and the deterministic parser on every fixture case, derive the
  auto-mode decision, and report credential recall, false refusals, missed saves, decision
  accuracy and tier confusion. It never touches the database or the network (docstring).
- **Usage**: `uv run python scripts/memory_policy_baseline.py [--cases PATH] [--out PATH]`;
  defaults `tests/fixtures/memory_policy_cases.json` and
  `docs/data/memory-policy-baseline.json`. Exit 2 on a read/validation error.
- **Report**: `schema_version`, `generated_by`, `case_count`, label/language counts,
  Wilson 95% intervals (`Z95`) for credential recall (overall and per language), false
  refusal, missed save and decision accuracy (overall, by category, by language), and a
  tier-confusion matrix over `TIERS`.
- **Definitions the code pins**: a false refusal is a `save` case the parser recognised
  whose sensitivity is `credential` (the floor blocks it); a missed save is a `save` case
  the parser did not recognise at all. Both are explained in comments in `build_report`.
- **Inputs/outputs**: cases JSON -> report JSON plus a plain-text table on stdout.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: a human (`docs/memory-policy-eval.md`); fixture honesty is pinned by
  `tests/test_memory_policy_cases.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `EvaluatedCase` | Frozen case result: label, tier, language, category, sensitivity, decision, captured. |
| `wilson_interval` | `n`, `hits`, `rate`, `low`, `high` for a proportion. |
| `load_cases` | Reads and shape-checks the labelled fixture. |
| `evaluate_case` | One utterance -> `(sensitivity, decision in auto mode, parser captured something)`. |
| `evaluate_cases` | Applies `evaluate_case` to every fixture row. |
| `_accuracy` | Wilson interval of `decision == label`. |
| `build_report` | The JSON report described above. |
| `_metric_line` | One table row for a metric and its interval. |
| `format_table` | The whole terminal table (metrics, by language, by category, confusion). |
| `main` | argparse, load, build, write JSON, print table. |

## `scripts/profile_turn.py`

- **Purpose**: CPU-profile `POST /internal/agent/turn/start` in-process on a throwaway
  SQLite database seeded with a long conversation (many turns, many memories), and measure
  what the worker spends in Python on the same response. Nothing leaves the machine
  (docstring).
- **Usage**: `uv run python scripts/profile_turn.py [--turns 100] [--memories 200]
  [--snapshot-kb 30] [--runs 30] [--top 25] [--no-profile]`; `--runs` must be at least 1.
  `--no-profile` reports the phase timers only.
- **What it does**: creates a demo session and conversation over an in-process ASGI
  transport, seeds `voice_sessions`, `memories` and `turns` (each turn with a large
  `snapshot`), makes two warm-up turn-start calls that are excluded from the numbers, then
  times `--runs` calls and prints p50/p95/max with the response size. Without
  `--no-profile` it enables `cProfile` for those calls and prints the top entries by own
  time and cumulative time, warning in a comment that cProfile inflates many-tiny-call code
  several-fold. It then calls `worker_cost` for the worker-side Python cost.
- **Inputs/outputs**: a throwaway SQLite database under the system temp directory ->
  stdout only.
- **Env vars**: none; settings are explicit with `_env_file=None`.
- **Money / hosted services**: none; no provider or network calls.
- **Who runs it**: a human following `docs/latency-profile.md`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `big_snapshot` | Builds a stored context roughly the size a real turn leaves behind (`snapshot-kb` scaled message count); turn start does not read it. |
| `seed` | Inserts the synthetic session, memories and turns into the throwaway database. |
| `timed` | Wraps one module function (sync or async) so its wall time accumulates in `PHASES` under a label. |
| `instrument` | Installs the phase timers on the turn-start handler functions that exist, on `jsonable_encoder`, and on a `ModelRequest` subclass that times validation. |
| `worker_cost` | Measures, 25 times each, JSON decoding, `snapshot_request` validate-and-hash, and the bounds-check serialisation of the last response. |
| `main` | Async driver: optional instrumentation, temp database, seed, warm-up, timed runs, cProfile tables, worker cost. The argparse block lives under `if __name__ == "__main__"`. |
