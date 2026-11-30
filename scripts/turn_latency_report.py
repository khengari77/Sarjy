"""Report turn-latency percentiles from the ``turn_metrics`` table.

Read-only: every query is a SELECT against the database named by
``DATABASE_URL``. The window is chosen by ``--since``/``--until`` (inclusive,
ISO-8601, compared with ``turns.created_at``) or by ``--last N`` turns with a
metric row. Null values are skipped per metric, so each row in the report has
its own ``n``.

Percentiles use linear interpolation between ranks (the same definition as
``scripts/voice_latency_stats.py``): with two values p50 falls halfway between
them rather than on the lower rank.

    DATABASE_URL=postgresql+asyncpg://... uv run python scripts/turn_latency_report.py --last 500
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import create_async_engine

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps/api"))
from app.infrastructure.database import Turn, TurnMetric  # noqa: E402

COLUMN_METRICS = ("ttfa_ms", "eot_ms", "stt_ms", "tts_ttfb_ms")


@dataclass(frozen=True)
class MetricStats:
    metric: str
    n: int
    p50: float | None
    p95: float | None
    p99: float | None

    def as_dict(self) -> dict[str, object]:
        return {
            "metric": self.metric,
            "n": self.n,
            "p50": self.p50,
            "p95": self.p95,
            "p99": self.p99,
        }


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
    """Collect non-null values per column and per numeric ``usage.stages`` key."""
    values: dict[str, list[float]] = {name: [] for name in COLUMN_METRICS}
    for row in rows:
        for name in COLUMN_METRICS:
            number = _as_number(row.get(name))
            if number is not None:
                values[name].append(number)
        stages = _stages(row.get("usage"))
        for key, raw in stages.items():
            number = _as_number(raw)
            if number is not None:
                values.setdefault(str(key), []).append(number)
    return values


def summarize(rows: Iterable[Mapping[str, object]]) -> list[MetricStats]:
    """Build one stats row per metric, with the four columns before the stages."""
    values = metric_values(rows)
    names = [name for name in COLUMN_METRICS if name in values]
    names += sorted(name for name in values if name not in COLUMN_METRICS)
    summary: list[MetricStats] = []
    for name in names:
        samples = values[name]
        summary.append(
            MetricStats(
                metric=name,
                n=len(samples),
                p50=percentile(samples, 50) if samples else None,
                p95=percentile(samples, 95) if samples else None,
                p99=percentile(samples, 99) if samples else None,
            )
        )
    return summary


async def collect(
    url: str,
    *,
    since: str | None = None,
    until: str | None = None,
    last: int | None = None,
) -> list[dict[str, object]]:
    """Read metric rows in the selected window without writing anything."""
    engine = create_async_engine(url)
    try:
        async with engine.connect() as connection:
            statement = select(
                TurnMetric.stt_ms,
                TurnMetric.eot_ms,
                TurnMetric.llm_ttft_ms,
                TurnMetric.tts_ttfb_ms,
                TurnMetric.ttfa_ms,
                TurnMetric.usage,
            ).join(Turn, Turn.id == TurnMetric.turn_id)
            if since is not None:
                statement = statement.where(Turn.created_at >= since)
            if until is not None:
                statement = statement.where(Turn.created_at <= until)
            if last is not None:
                statement = statement.order_by(Turn.created_at.desc(), Turn.id.desc()).limit(last)
            else:
                statement = statement.order_by(Turn.created_at, Turn.id)
            result = await connection.execute(statement)
            return [dict(row) for row in result.mappings().all()]
    finally:
        await engine.dispose()


def render_text(stats: Sequence[MetricStats], window: str) -> str:
    lines = [
        f"window: {window}",
        f"{'metric':<28} {'n':>6} {'p50':>10} {'p95':>10} {'p99':>10}",
    ]
    for item in stats:
        lines.append(
            f"{item.metric:<28} {item.n:>6} {_format(item.p50):>10} {_format(item.p95):>10} {_format(item.p99):>10}"
        )
    return "\n".join(lines)


def render_json(stats: Sequence[MetricStats], window: dict[str, object]) -> str:
    payload = {**window, "metrics": [item.as_dict() for item in stats]}
    return json.dumps(payload, indent=2, sort_keys=True)


def _as_number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _stages(usage: object) -> Mapping[str, object]:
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


def _format(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _instant(text: str) -> str:
    try:
        value = datetime.fromisoformat(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not an ISO-8601 instant: {text}") from error
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"expected an integer, got {text}") from error
    if value < 1:
        raise argparse.ArgumentTypeError("--last must be at least 1")
    return value


def _window_label(since: str | None, until: str | None, last: int | None) -> str:
    if last is not None:
        return f"last {last} turns with metrics"
    bounds = []
    if since is not None:
        bounds.append(f"since {since}")
    if until is not None:
        bounds.append(f"until {until}")
    return ", ".join(bounds) if bounds else "all turns with metrics"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Show p50/p95/p99 for stored turn latency metrics.")
    parser.add_argument("--since", type=_instant, help="include turns created at or after this ISO-8601 instant")
    parser.add_argument("--until", type=_instant, help="include turns created at or before this ISO-8601 instant")
    parser.add_argument("--last", type=_positive_int, help="use only the latest N turns that have metrics")
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")
    args = parser.parse_args(argv)
    if args.last is not None and (args.since is not None or args.until is not None):
        parser.error("--last cannot be combined with --since or --until")

    url = os.environ.get("DATABASE_URL")
    if not url:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2

    try:
        rows = asyncio.run(collect(url, since=args.since, until=args.until, last=args.last))
    except (SQLAlchemyError, OSError, ValueError) as error:
        print(f"turn_latency_report: {error}", file=sys.stderr)
        return 2

    window = {"since": args.since, "until": args.until, "last": args.last}
    label = _window_label(args.since, args.until, args.last)
    stats = summarize(rows)
    if args.json:
        print(render_json(stats, window))
    elif not rows:
        print(f"no turn metrics in window: {label}", file=sys.stderr)
    else:
        print(render_text(stats, label))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
