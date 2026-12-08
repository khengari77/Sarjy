# Latency watch: daily per-stage drift check

[`apps/api/app/domain/latency_watch.py`](../../../../apps/api/app/domain/latency_watch.py) (pure samples, percentile
and drift rule) and [`apps/api/app/services/latency_watch.py`](../../../../apps/api/app/services/latency_watch.py)
(the daily read and its log lines). Behind `LATENCY_WATCH_ENABLED`, off by default.

## Purpose

Every voice turn stores its stage timings in `turn_metrics` (columns plus the `usage.stages` object the worker
writes). Without the watch, those rows are read only when someone runs a probe, so a stage that slows down shows up
days later. The watch reads them once a day. It compares yesterday's median of each stage with the median of the
seven days before, and logs one ERROR line per stage that became slower, so the slowdown shows with the platform's
errors on the day after it starts.

`scripts/turn_latency_report.py` uses the same samples and percentile, so a `LATENCY_DRIFT` line can be followed up
with a side-by-side report of the two windows (`--against-since`/`--against-until`, see
[scripts-data-and-operations.md](../../ops/scripts-data-and-operations.md)).

## Where it sits

- `main.py` starts `latency_watch_loop(sessions)` from the lifespan through `_latency_watch_task` when
  `latency_watch_enabled` is true, and stops it on shutdown with `_stop_refresh_task`
  ([composition-and-lifecycle.md](composition-and-lifecycle.md)).
- Not on any request path. One SELECT a day over eight days of `turn_metrics` joined to `turns`; nothing is written.
- Logs through `timing_logger("sarjy.latency_watch")`, a dedicated handler, because uvicorn leaves ordinary app
  loggers at WARNING.

## The rule

A stage in `WATCHED_STAGES` is reported when all of these hold:

- both windows hold at least `MIN_SAMPLES` (30) turns that recorded the stage;
- yesterday's median is at least `MAX_SLOWDOWN_PCT` (25%) above the baseline median;
- and at least `MIN_DELTA_MS` (50 ms) above it, so a 12 ms database stage that became 30 ms is not an alarm.

The windows are UTC days: yesterday is `[00:00, 24:00)` of the day before the check, the baseline is the
`BASELINE_DAYS` (7) days before that. `turns.created_at` is ISO-8601 text written by `database.now()`
(`datetime.now(UTC).isoformat()`), so the bounds are compared as text in the same format.

The check runs at `CHECK_HOUR_UTC` (04:00 UTC). A drifted stage logs:

```
ERROR sarjy.latency_watch LATENCY_DRIFT stage=model_first_chunk_ms now=887 baseline=564 slower=57% n_now=112 n_baseline=800 day=2026-12-07
```

A quiet day logs `INFO sarjy.latency_watch latency watch day=… no stage drifted`, so a day with no line at all means
the check did not run. A failed read logs `latency watch check failed` with the traceback and the loop waits for the
next day.

## Domain symbols (`app/domain/latency_watch.py`)

| Symbol | What it does |
|---|---|
| `COLUMN_METRICS` | The `turn_metrics` columns read as samples: `ttfa_ms`, `eot_ms`, `stt_ms`, `tts_ttfb_ms`. |
| `PROMPT_TOKENS`, `PROMPT_PARTS` | The derived per-turn `prompt_tokens` (cache hit + miss tokens of the first model call), added only when both parts are numbers. |
| `WATCHED_STAGES` | Durations the daily check compares. `t_*` offsets repeat them and token counts are not waits. |
| `MAX_SLOWDOWN_PCT`, `MIN_DELTA_MS`, `MIN_SAMPLES`, `BASELINE_DAYS` | The rule's thresholds: 25%, 50 ms, 30 turns, 7 days. |
| `Drift` | Frozen result: stage, both medians and both sample counts. |
| `Drift.log_line` | The one-line `LATENCY_DRIFT …` text for a day; `slower=new` when the baseline median is 0. |
| `DriftWindows` | Frozen ISO-8601 bounds: baseline `[baseline_start, recent_start)`, recent `[recent_start, end)`; `day` is the recent day's date. |
| `percentile` | Linear interpolation between ranks; rejects an empty sequence or `q` outside 0-100. |
| `metric_values` | Finite non-null values per column, per numeric `usage.stages` key and for `prompt_tokens`. Booleans such as `speculation_used` are skipped although Python counts them as ints. |
| `find_drifts` | Applies the rule to two windows of rows, in `WATCHED_STAGES` order. |
| `drift_windows` | Yesterday in UTC against the `baseline_days` before it. |
| `seconds_until_utc_hour` | Seconds to the next `hour`:00 UTC; a full day when it is that moment exactly. |
| `as_number` | Finite float or `None` (booleans and text rejected). |
| `usage_stages` | The `stages` mapping of a `usage` value, decoding JSON text; `{}` otherwise. |

## Service symbols (`app/services/latency_watch.py`)

| Symbol | What it does |
|---|---|
| `CHECK_HOUR_UTC` | 4: yesterday's turns are all in, and the check runs before most users' day starts. |
| `load_metric_rows` | The read-only SELECT of `created_at`, the four sample columns and `usage` for turns created in `[since, until)`. |
| `check_drift` | One read over the eight days, split by `recent_start`, then `find_drifts`; returns the day and the drifts. |
| `run_check` | `check_drift` plus the log lines; any exception is logged and an empty tuple returned, never raised. |
| `latency_watch_loop` | Sleeps until `CHECK_HOUR_UTC`, runs `run_check`, repeats until cancelled. |

## Tests

`tests/test_latency_watch.py`: booleans, nulls, text and JSON-text usage in the samples, and the derived prompt
tokens; an empty window; 25% slower drifts and 24% does not; the 30-turn floor on either side; the 50 ms floor for
small stages; faster stages and unwatched keys never drift; the log line; the UTC windows against stored
`created_at` text; the wait to the next hour; a seeded SQLite check of yesterday against the week before (rows from
today and from before the week excluded); exactly one ERROR line on a slow day, one INFO line and no error on a
usual day; a failed read logged, not raised; the loop checking once per wake and stopping when cancelled; and the
switch off by default, starting one task when on.
