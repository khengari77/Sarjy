# Data, session and reporting scripts

These scripts read or write the application database, the LiveKit control plane, or local
report files: a memory-term backfill, voice-session reconciliation
and three latency-reporting tools. Only `reconcile_voice_sessions.py` calls a hosted API
(the LiveKit control plane); the database tools read or write whichever database
`DATABASE_URL` names, which may be hosted. None of them calls an inference provider.

[Back to the ops index](README.md)

## `scripts/backfill_memory_terms.py`

- **Purpose**: index memories that have no `memory_terms` rows, after the memory-terms
  migration. The docstring explains why a bot is needed: an offline SQL migration
  (`alembic upgrade --sql`) cannot run Python, so the DDL is applied first and this script
  fills existing rows with the same tokenizer the app uses (`terms_of`).
- **Usage**: `DATABASE_URL=postgresql+asyncpg://... uv run python scripts/backfill_memory_terms.py
  [--dry-run]`. `--dry-run` reports the count and writes nothing.
- **What it does**: pages through `Memory` rows with status in `LIVE_STATUSES`
  (`active`, `hidden`, `superseded`), `BATCH = 500` at a time, ordered by id with a
  keyset cursor. Inside each transaction it takes each owner's memory lock
  (`lock_owner_memories`, a no-op outside PostgreSQL), re-reads the batch to drop rows
  deleted since the page was read, skips memories that already have any term, and inserts
  `(memory_id, owner_id, term)` rows in `INSERT_CHUNK = 1000`-row statements
  (`ON CONFLICT DO NOTHING` on PostgreSQL, `INSERT OR IGNORE` on SQLite) so a concurrent
  save cannot abort the batch. `_before_batch_insert` is an empty seam tests use to
  simulate a concurrent write between read and insert.
- **Inputs/outputs**: `DATABASE_URL` -> rows in `memory_terms`; prints
  `would insert N term rows` or `inserted N term rows`.
- **Env vars**: `DATABASE_URL` (read directly with `os.environ[...]`, so it is required).
- **Money / hosted services**: no paid calls; it writes whatever database `DATABASE_URL`
  names, which may be hosted.
- **Who runs it**: an operator once after applying the migration; idempotent, so a repeat
  run only fills what is still missing. Pinned by `tests/test_backfill_memory_terms.py` and
  `tests/test_backfill_memory_terms_postgres.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `_before_batch_insert` | Async no-op seam between reading a batch and inserting it. |
| `_lock_owners` | On PostgreSQL, takes every owner's memory write/erase lock for the rest of the batch; no-op elsewhere. |
| `_insert_ignoring_conflicts` | Builds the dialect-specific insert that keeps an existing `(memory_id, term)` row. |
| `_insert_terms` | Executes the insert in chunks and sums the driver's written-row count (`-1` falls back to the chunk length). |
| `backfill` | The paging loop; returns how many term rows were (or, in a dry run, would be) inserted. |
| `main` | argparse (`--dry-run`), reads `DATABASE_URL`, runs `backfill`, prints the count. |

## `scripts/reconcile_voice_sessions.py`

- **Purpose**: coordinator-only, bounded cleanup/reconciliation of terminal voice sessions;
  the default is a non-mutating dry run (module docstring).
- **Usage**:
  - `uv run python scripts/reconcile_voice_sessions.py` — dry run, at most 20 rows;
  - `--apply` — explicitly delete/reconcile;
  - `--limit N` — `choices=range(1, 101)`, default 20.
- **What it does**: builds `Settings()`, creates an async engine on `settings.database_url`,
  calls `app.services.session_cleanup.reconcile(db, settings, apply=..., limit=...)`,
  prints the result as JSON and exits with `bool(result["errors"])` (1 when errors
  remain, 0 otherwise). Each remote deletion is bounded inside `reconcile`.
- **Inputs/outputs**: the configured database and LiveKit control plane -> JSON on stdout
  with selected/completed/pending/errors; exit status as above.
- **Env vars**: via `Settings`: `DATABASE_URL`, `LIVEKIT_URL`, `LIVEKIT_API_KEY`,
  `LIVEKIT_API_SECRET`.
- **Money / hosted services**: touches the configured database and deletes rooms through
  the LiveKit control plane. No inference spend.
- **Who runs it**: a coordinator during session cleanup; active sessions are skipped, and
  repeated runs retry unfinished work.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `main` | Async argparse front end: parse `--apply`/`--limit`, open one session, call `reconcile`, print JSON, return whether errors remain. |

## `scripts/compare_databases.py`

- **Purpose**: read-only check that a dump-and-restore copied a PostgreSQL schema exactly,
  for the move of the hosted database from Supabase to a CranL Postgres (issue #338 follow-up).
- **Usage**: `SOURCE_DATABASE_URL=… TARGET_DATABASE_URL=… uv run python scripts/compare_databases.py
  [--schema public] [--source-env NAME] [--target-env NAME]`. The URLs come only from the
  environment, so they are never typed on a command line or printed.
- **What it does**: opens one repeatable-read, read-only transaction per database, with
  `row_security = off` (a role that would see fewer rows fails instead) and pinned text settings
  (`TimeZone` UTC, ISO dates, `extra_float_digits` 1). For every table in the schema it takes the
  row count, an md5 over the rows' text sorted in the `C` collation, and a definition fingerprint:
  columns with types, nullability and defaults, indexes, constraints, triggers and row-level
  security, with the schema name stripped. For every sequence it takes `last_value`. It prints one
  line per table, definition and sequence (name, counts or values, `ok`/`DIFFERENT`), then
  `ALL EQUAL` or `DIFFERENCES FOUND`. A restore that loaded every row but lost an index or a
  constraint therefore fails.
- **Inputs/outputs**: two PostgreSQL URLs (`postgresql+asyncpg://`, `postgresql://` or
  `postgres://`; `ssl=` becomes libpq's `sslmode=`) -> the lines above; exit 0 all equal,
  1 any difference, 2 a missing URL.
- **Env vars**: `SOURCE_DATABASE_URL`, `TARGET_DATABASE_URL` (names changeable with the flags).
- **Money / hosted services**: reads both databases once, with whole-table scans. No writes.
- **Who runs it**: the coordinator during a database move, after the restore and before
  switching `DATABASE_URL`. Tests: `tests/test_compare_databases_postgres.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `libpq_url` | Turns a SQLAlchemy or platform URL into the form `asyncpg.connect` accepts; refuses non-PostgreSQL URLs. |
| `TEXT_SETTINGS` | Session settings pinned on both connections so equal data renders as equal text. |
| `DEFINITION_SQL` | One sorted line per column, index, constraint, trigger and RLS flag of a table. |
| `Snapshot` | Per-table `(rows, md5)` and definition, and per-sequence `last_value`, of one database. |
| `snapshot` | Reads one `Snapshot` in a repeatable-read, read-only transaction. |
| `_quote` | Quotes an identifier for the per-table query. |
| `compare` | Lines for every table, definition and sequence in either snapshot, and whether all match. |
| `main` | argparse front end; reads the URLs from the environment, snapshots both concurrently, prints, returns the exit status. |

## `scripts/turn_latency_report.py`

- **Purpose**: read-only p50/p95/p99 report from the `turn_metrics` table joined to
  `turns`, windowed by time or by the latest N turns.
- **Usage**:
  - `DATABASE_URL=postgresql+asyncpg://... uv run python scripts/turn_latency_report.py
    [--since ISO] [--until ISO] [--last N] [--against-since ISO] [--against-until ISO] [--json]`;
  - `--against-since`/`--against-until` read a second window and print both side by side with the p50 change
    against it (JSON: the second window under `against`); they cannot be combined with `--last`;
  - `--last` cannot be combined with `--since`/`--until` (`parser.error`);
  - `--since`/`--until` are inclusive, ISO-8601 (a value without an offset is read as
    UTC), compared with `turns.created_at`; exit 2 when `DATABASE_URL` is unset or the
    query fails.
- **What it does**: `COLUMN_METRICS` are `ttfa_ms`, `eot_ms`, `stt_ms`, `tts_ttfb_ms`;
  numeric keys under the metric row's `usage.stages` object are reported as extra metrics,
  plus the derived `prompt_tokens` (cache hit + miss). `COLUMN_METRICS`, `metric_values` and
  `percentile` come from `app.domain.latency_watch`, shared with the daily drift check
  ([latency-watch.md](../api/platform/latency-watch.md)).
  Each metric skips nulls, so every row has its own `n`. Percentiles use linear
  interpolation between ranks (the same definition as `scripts/voice_latency_stats.py`).
  Output is a table (`window: ...`) or, with `--json`, `{since, until, last, metrics:
  [...]}` with sorted keys.
- **Inputs/outputs**: `DATABASE_URL` -> table or JSON on stdout; no writes.
- **Env vars**: `DATABASE_URL`.
- **Money / hosted services**: read-only access to the database it names; no paid calls.
- **Who runs it**: a human taking before/after numbers (`docs/latency-profile.md`). Pinned
  by `tests/test_turn_latency_report.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `MetricStats` | Frozen row: metric name, `n`, p50, p95, p99. |
| `MetricStats.as_dict` | JSON form of one row. |
| `percentile`, `metric_values` | Imported from `app.domain.latency_watch` and re-exported (see [latency-watch.md](../api/platform/latency-watch.md)). |
| `summarize` | One `MetricStats` per metric, the four columns first. |
| `collect` | The read-only SELECT with the chosen window and ordering. |
| `render_text` | Fixed-width table. |
| `render_json` | Window fields plus metric rows, indent 2, sorted keys. |
| `render_comparison_text` | Both windows side by side, one line per metric either has, with the p50 change against the second window. |
| `_n`, `_p50`, `_p95` | A row's `n`, p50 or p95, `0`/`None` when the window lacks the metric. |
| `_change` | p50 change as a signed percentage, `-` when either p50 is missing or the second is 0. |
| `_format` | One decimal place, `-` for `None`. |
| `_instant` | argparse type: ISO-8601 -> UTC ISO string, naive treated as UTC. |
| `_positive_int` | argparse type: integer >= 1. |
| `_window_label` | Human description of the selected window. |
| `main` | argparse, `DATABASE_URL` check, `collect`, render, exit status (2 on config/DB error). |

## `scripts/turn_timeline.py`

- **Purpose**: render per-turn latency timelines from turn-metric JSON lines. The module
  is pure: the CLI reads records and both renderers are data in, strings out.
- **Origin convention**: `t=0` is the end of the user's speech; stage offsets captured from
  the hook start are shifted by `eot_ms` because the hook starts that many milliseconds
  after the origin (module docstring and `parse_turn`).
- **Usage**: `uv run python scripts/turn_timeline.py FILE [--html PATH] [--slowest N]`
  (`--slowest` default 3, clamped to >= 0). It prints the median turn by `ttfa_ms` plus the
  slowest turns as ASCII Gantt rows and, with `--html`, writes one self-contained HTML
  document. Exit 1 when no usable turn is found, 2 when the HTML file cannot be written,
  0 otherwise (including records that parse but have no `ttfa_ms`).
- **Input format**: one JSON object per line with `turn_id`, `eot_ms`, `stt_ms`,
  `ttfa_ms`, `tts_ttfb_ms` and a `stages` object whose keys are `t_*_ms`. Lines that are
  invalid JSON, not objects, or have no `t_*_ms` stage keys are skipped with a note on
  stderr; blank lines are ignored.
- **Inputs/outputs**: a JSONL file -> text on stdout and optionally an HTML file.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: a human reading latency evidence; pinned by
  `tests/test_turn_timeline.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `Segment` | Frozen span: name, `start_ms`, `end_ms`, `critical`. |
| `parse_turn` | One record -> absolute-time segments, marking the latest critical segment (`turn start`, `command`, `model first chunk`) as critical. |
| `render_text` | ASCII Gantt for one turn. |
| `render_html` | Whole-document HTML (inline CSS, no external assets). |
| `_add_pair` | Adds a segment from a begin/end stage pair, when both exist. |
| `_stage_ms` | Integer stage value or `None`. |
| `_as_int` | Finite number -> `int`, booleans and non-finite rejected. |
| `_text_bar` | `#` prefix, `=` span, padding to a fixed width. |
| `_bar_index` | Clamped bar index for a millisecond value. |
| `_has_stage_keys` | True when `stages` has a `t_..._ms` key. |
| `_load_turns` | Reads the JSONL file, skipping and reporting unusable lines. |
| `_render_html_turn` | One `<section>` per turn. |
| `_html_bar` | One positioned bar with an escaped label. |
| `_turn_field` | Field lookup for mapping or object input. |
| `main` | argparse, load, optional HTML write, median and slowest text output. |

## `scripts/latency_charts.py`

- **Purpose**: render latency history as self-contained, deterministic SVG files using only
  the standard library: a p50/p95 line chart, a stacked worker-stage chart, and (when the
  history has `worker_runs`) a worker-side TTFA chart.
- **Usage**: `uv run python scripts/latency_charts.py [--data PATH] [--out-dir PATH]`;
  defaults `docs/data/latency-history.json` and `docs/img`. It prints each written path and
  exits 2 on a data or write error.
- **Input schema and outputs**: the history JSON must provide `probe_runs` (non-empty
  array of `label`, optional `date`, `p50`, `p95`), optional `worker_runs` in the same
  shape, `worker_stages_ms` (an object of label -> exactly the five keys in `STAGE_ORDER`:
  `end of turn`, `turn start`, `command`, `model first chunk`, `tts`), and `targets` with
  `interim_p50`, `interim_p95`, `p50`, `p95`. Outputs are `latency-history.svg`,
  `latency-stages.svg` and optionally `latency-worker.svg`.
- **Guarantees**: `load_history` raises `ValueError` with a readable message for a missing
  file, invalid JSON, a non-object, a bad number (finite non-negative required) or a wrong
  stage set; all text nodes go through `html.escape`; coordinates are formatted
  deterministically.
- **Env vars**: none.
- **Money / hosted services**: none.
- **Who runs it**: a human refreshing the charts under `docs/img`; pinned by
  `tests/test_latency_charts.py`.
- **Symbols**:

| Symbol | What it does |
|---|---|
| `ProbeRun` | Frozen run: label, date, p50, p95. |
| `StageBar` | Frozen bar: label and ordered `(stage, ms)` segments. |
| `StageBar.total` | Sum of the segments. |
| `History` | Validated whole history: runs, worker runs, stage bars, interim and goal targets. |
| `_mapping` / `_number` / `_text_value` | Typed extraction with a `where`-prefixed `ValueError`. |
| `_parse_runs` | Validates a run list into `ProbeRun` tuples. |
| `load_history` | Reads, validates and assembles `History`. |
| `_escape` | `html.escape(..., quote=True)` wrapper. |
| `_coord` | Deterministic SVG number formatting. |
| `_text_on` | Black or white label for a background colour by WCAG relative luminance. |
| `_nice_step` | Axis step from the fixed ladder. |
| `_axis_max` | Axis maximum rounded up to the step with 4% headroom. |
| `_text` | One `<text>` element. |
| `_svg_document` | SVG wrapper with title, background and font group. |
| `_legend_swatch` | Legend line plus label. |
| `render_history_svg` | The p50/p95 chart, with dashed interim target lines and optional labels. |
| `render_stages_svg` | The stacked worker-stage chart with per-stage colours and totals. |
| `write_charts` | Writes the chart files and returns their paths. |
| `main` | argparse (`--data`, `--out-dir`), load, write, print paths. |

## `scripts/build_wordle_round_words.py`

- **Purpose**: build `apps/api/app/data/wordle_round_words.txt`, the answers a random Wordle round may pick
  ([wordle-rounds.md](../api/platform/wordle-rounds.md)): everyday words that read like a puzzle answer.
- **Usage**: `uv run python scripts/build_wordle_round_words.py`. No dependencies; run when the hint list changes.
- **What it does**: `round_word` keeps a hint word unless it is a plural in S (SS, US and IS endings stay: GLASS,
  BONUS), a past tense in ED (EED stays: SPEED), or in `EXCLUDED` (names, places and peoples, brands and titles,
  religion and myth, foreign or rare words, spoken forms such as GONNA, offensive words, other inflections). 1,726
  words on 4 Dec 2026; `tests/test_wordle_rounds.py` checks the file matches the script.

| Symbol | What it does |
|---|---|
| `round_word` | True when a hint word may be a round answer. |
| `EXCLUDED` | The hand-picked words left out, by group. |

## `scripts/build_wordle_hint_words.py`

- **Purpose**: build `apps/api/app/data/wordle_hint_words.txt`, the everyday words of the allowed-guess list, so a
  give-up hint suggests a word people know (BRACE) rather than a rare one the list also accepts (AEGER, KIPPA).
- **Usage**: `uv run --no-project --with wordfreq==3.1.1 python scripts/build_wordle_hint_words.py`. Run once when
  the allowed list changes; the app reads only the text file and does not depend on wordfreq.
- **What it does**: keeps allowed words whose English Zipf frequency in wordfreq is at least `THRESHOLD` (3.0):
  2,846 of 14,855 on 3 Dec 2026. Attribution (wordfreq by Robyn Speer, Apache-2.0 code, CC BY-SA 4.0 data) is in
  `apps/api/app/data/README.md`.

| Symbol | What it does |
|---|---|
| `THRESHOLD` | The minimum Zipf frequency (3.0). |
| `DATA` | `apps/api/app/data`. |
| `main` | Reads the allowed list, filters, writes the sorted file and prints the count. |
