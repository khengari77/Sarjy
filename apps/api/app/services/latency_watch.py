"""Daily latency drift check: yesterday's per-stage medians against the week before, one log line per slow stage.

Enabled by ``LATENCY_WATCH_ENABLED``. Read-only: one SELECT a day over ``turn_metrics`` joined to ``turns``. A drifted
stage is logged at ERROR level so it shows with the hosting platform's errors; a quiet day logs one INFO line, so a
missing line means the check did not run.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.latency_watch import Drift, drift_windows, find_drifts, seconds_until_utc_hour
from app.infrastructure.database import Turn, TurnMetric
from app.infrastructure.timing import timing_logger

# 04:00 UTC: yesterday's turns are all in, and the check runs once before most users' day starts.
CHECK_HOUR_UTC = 4
logger = timing_logger("sarjy.latency_watch")


async def load_metric_rows(
    sessions: async_sessionmaker[AsyncSession], since: str, until: str
) -> list[dict[str, object]]:
    """Metric rows of turns created in [since, until), with ``created_at`` so a caller can split the window."""
    statement = (
        select(
            Turn.created_at,
            TurnMetric.stt_ms,
            TurnMetric.eot_ms,
            TurnMetric.tts_ttfb_ms,
            TurnMetric.ttfa_ms,
            TurnMetric.usage,
        )
        .join(Turn, Turn.id == TurnMetric.turn_id)
        .where(Turn.created_at >= since, Turn.created_at < until)
    )
    async with sessions() as db:
        result = await db.execute(statement)
        return [dict(row) for row in result.mappings().all()]


async def check_drift(sessions: async_sessionmaker[AsyncSession], now: datetime) -> tuple[str, tuple[Drift, ...]]:
    """Compare the UTC day before ``now`` with the week before it; returns that day and the drifted stages."""
    windows = drift_windows(now)
    rows = await load_metric_rows(sessions, windows.baseline_start, windows.end)
    recent = [row for row in rows if str(row["created_at"]) >= windows.recent_start]
    baseline = [row for row in rows if str(row["created_at"]) < windows.recent_start]
    return windows.day, find_drifts(recent, baseline)


async def run_check(sessions: async_sessionmaker[AsyncSession], now: datetime) -> tuple[Drift, ...]:
    """One check with its log lines. A failed read is logged, never raised: the next day tries again."""
    try:
        day, drifts = await check_drift(sessions, now)
    except Exception:  # noqa: BLE001 - the watch must never take the API down
        logger.exception("latency watch check failed")
        return ()
    for drift in drifts:
        logger.error(drift.log_line(day))
    if not drifts:
        logger.info("latency watch day=%s no stage drifted", day)
    return drifts


async def latency_watch_loop(
    sessions: async_sessionmaker[AsyncSession],
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    hour: int = CHECK_HOUR_UTC,
) -> None:
    """Sleep until ``hour``:00 UTC, check, repeat. Runs until cancelled at shutdown."""
    while True:
        await asyncio.sleep(seconds_until_utc_hour(clock(), hour))
        await run_check(sessions, clock())
