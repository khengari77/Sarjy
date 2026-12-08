"""Per-stage latency samples from stored turn metrics, and the rule that calls a stage slower than usual.

Pure: rows come in as plain mappings (a ``turn_metrics`` row joined to its turn), numbers go out. The service in
``app.services.latency_watch`` reads the rows and logs the result; ``scripts/turn_latency_report.py`` prints them.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

# Columns of ``turn_metrics``; every numeric key under ``usage.stages`` is collected next to them.
COLUMN_METRICS = ("ttfa_ms", "eot_ms", "stt_ms", "tts_ttfb_ms")
# Derived per turn: the whole prompt of the first model call, cached and uncached tokens together.
PROMPT_TOKENS = "prompt_tokens"
PROMPT_PARTS = ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens")

# Durations the daily check compares. ``t_*`` offsets repeat these and token counts are not waits, so neither is here.
WATCHED_STAGES = (
    "ttfa_ms",
    "eot_ms",
    "stt_ms",
    "tts_ttfb_ms",
    "turn_start_ms",
    "command_ms",
    "turn_start_db_ms",
    "model_first_chunk_ms",
    "provider_connect_ms",
    "provider_headers_ms",
    "first_answer_ms",
)
# A stage counts as drifted when its median is at least this much slower, in percent and in milliseconds, and
# both windows hold at least MIN_SAMPLES turns that recorded it. The millisecond floor keeps a 10 ms stage that
# became 14 ms from raising an alarm.
MAX_SLOWDOWN_PCT = 25
MIN_DELTA_MS = 50
MIN_SAMPLES = 30
BASELINE_DAYS = 7


@dataclass(frozen=True)
class Drift:
    """One stage whose recent median is slower than its baseline median by the drift rule."""

    stage: str
    now_ms: float
    baseline_ms: float
    now_n: int
    baseline_n: int

    def log_line(self, day: str) -> str:
        slower = f"{self.now_ms / self.baseline_ms - 1:.0%}" if self.baseline_ms > 0 else "new"
        return (
            f"LATENCY_DRIFT stage={self.stage} now={self.now_ms:.0f} baseline={self.baseline_ms:.0f} "
            f"slower={slower} n_now={self.now_n} n_baseline={self.baseline_n} day={day}"
        )


@dataclass(frozen=True)
class DriftWindows:
    """ISO-8601 bounds compared as text with ``turns.created_at``: baseline is [start, recent), recent is [recent, end)."""

    baseline_start: str
    recent_start: str
    end: str

    @property
    def day(self) -> str:
        return self.recent_start[:10]


def percentile(values: Sequence[float], q: float) -> float:
    """Return the ``q`` percentile using linear interpolation between ranks."""
    if len(values) == 0:
        raise ValueError("percentile of an empty sequence")
    if not 0.0 <= q <= 100.0:
        raise ValueError(f"percentile must be between 0 and 100, got {q}")
    ordered = sorted(float(value) for value in values)
    position = (len(ordered) - 1) * q / 100.0
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def metric_values(rows: Iterable[Mapping[str, object]]) -> dict[str, list[float]]:
    """Collect non-null values per column, per numeric ``usage.stages`` key and for ``prompt_tokens``.

    Booleans (``speculation_used``) are not numbers here, though Python counts them as ints.
    """
    values: dict[str, list[float]] = {name: [] for name in COLUMN_METRICS}
    for row in rows:
        for name in COLUMN_METRICS:
            number = as_number(row.get(name))
            if number is not None:
                values[name].append(number)
        stages = usage_stages(row.get("usage"))
        for key, raw in stages.items():
            number = as_number(raw)
            if number is not None:
                values.setdefault(str(key), []).append(number)
        parts = [as_number(stages.get(name)) for name in PROMPT_PARTS]
        if all(part is not None for part in parts):
            values.setdefault(PROMPT_TOKENS, []).append(sum(part for part in parts if part is not None))
    return values


def find_drifts(
    recent_rows: Iterable[Mapping[str, object]],
    baseline_rows: Iterable[Mapping[str, object]],
    *,
    stages: Sequence[str] = WATCHED_STAGES,
    max_slowdown_pct: int = MAX_SLOWDOWN_PCT,
    min_delta_ms: float = MIN_DELTA_MS,
    min_samples: int = MIN_SAMPLES,
) -> tuple[Drift, ...]:
    """Stages whose recent median is at least ``max_slowdown_pct`` and ``min_delta_ms`` slower than the baseline."""
    recent = metric_values(recent_rows)
    baseline = metric_values(baseline_rows)
    drifts: list[Drift] = []
    for stage in stages:
        now_values = recent.get(stage, [])
        base_values = baseline.get(stage, [])
        if len(now_values) < min_samples or len(base_values) < min_samples:
            continue
        now_ms = percentile(now_values, 50)
        baseline_ms = percentile(base_values, 50)
        slow_enough = now_ms * 100 >= baseline_ms * (100 + max_slowdown_pct)
        if slow_enough and now_ms - baseline_ms >= min_delta_ms:
            drifts.append(Drift(stage, now_ms, baseline_ms, len(now_values), len(base_values)))
    return tuple(drifts)


def drift_windows(now: datetime, baseline_days: int = BASELINE_DAYS) -> DriftWindows:
    """Yesterday in UTC against the ``baseline_days`` before it."""
    today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    recent_start = today - timedelta(days=1)
    baseline_start = recent_start - timedelta(days=baseline_days)
    return DriftWindows(baseline_start.isoformat(), recent_start.isoformat(), today.isoformat())


def seconds_until_utc_hour(now: datetime, hour: int) -> float:
    """Seconds from ``now`` to the next ``hour``:00 UTC; a full day when it is that moment exactly."""
    instant = now.astimezone(UTC)
    target = instant.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= instant:
        target += timedelta(days=1)
    return (target - instant).total_seconds()


def as_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def usage_stages(usage: object) -> Mapping[str, object]:
    """The ``stages`` object of a metric row's ``usage`` JSON, decoded when the driver returns text."""
    if isinstance(usage, str):
        try:
            usage = json.loads(usage)
        except json.JSONDecodeError:
            return {}
    if isinstance(usage, Mapping):
        stages = usage.get("stages")
        if isinstance(stages, Mapping):
            return stages
    return {}
