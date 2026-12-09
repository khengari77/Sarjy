"""Readiness: can the database still commit a write?

Both outages so far were a full disk under Postgres ("No space left on device"). A read can still answer then, so the
check commits a fresh heartbeat row; a full disk fails it with SQLSTATE 53100 (disk_full) or the OS message.
Results are reused for a few seconds so a burst of public requests turns into one write.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.database import ReadinessHeartbeat

ReadyStatus = Literal["ok", "database_disk_full", "database_unavailable"]

READY_TIMEOUT_SECONDS = 3
REUSE_SECONDS = 10
DISK_FULL_SQLSTATE = "53100"
DISK_FULL_TEXT = "no space left on device"
HEARTBEAT_ID = 1

_log = logging.getLogger("sarjy.readyz")


def is_disk_full(failure: BaseException) -> bool:
    """True when any error in the chain is Postgres's disk_full or carries the OS's no-space message."""
    seen: set[int] = set()
    pending: list[BaseException | None] = [failure]
    while pending:
        error = pending.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        if (
            getattr(error, "sqlstate", None) == DISK_FULL_SQLSTATE
            or getattr(error, "pgcode", None) == DISK_FULL_SQLSTATE
        ):
            return True
        if DISK_FULL_TEXT in str(error).lower():
            return True
        pending.extend([getattr(error, "orig", None), error.__cause__, error.__context__])
    return False


async def commit_heartbeat(db: AsyncSession, now: datetime) -> ReadyStatus:
    """Replace the heartbeat row and commit it within the timeout.

    On Postgres the table is truncated first: that gives it a new empty file, so the insert has to claim a fresh block
    on disk. An in-place update reuses free space and still commits on a 100% full disk; truncate-then-insert fails
    there with disk_full (both checked against Postgres 16 on a filled disk).
    """
    try:
        async with asyncio.timeout(READY_TIMEOUT_SECONDS):
            if db.get_bind().dialect.name == "postgresql":
                await db.execute(text("TRUNCATE readiness_heartbeat"))
            else:
                await db.execute(delete(ReadinessHeartbeat))
            db.add(ReadinessHeartbeat(id=HEARTBEAT_ID, checked_at=now.isoformat()))
            await db.commit()
    except Exception as failure:
        status: ReadyStatus = "database_disk_full" if is_disk_full(failure) else "database_unavailable"
        _log.warning("database not ready: %s (%s)", status, type(failure).__name__)
        with contextlib.suppress(Exception):
            await db.rollback()
        return status
    return "ok"


class ReadinessProbe:
    """Shares one heartbeat write between requests that arrive within REUSE_SECONDS of each other."""

    def __init__(self, clock: Callable[[], datetime], monotonic: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._monotonic = monotonic
        self._lock = asyncio.Lock()
        self._last: tuple[float, ReadyStatus] | None = None

    async def check(self, db: AsyncSession) -> ReadyStatus:
        async with self._lock:
            if self._last is not None and self._monotonic() - self._last[0] < REUSE_SECONDS:
                return self._last[1]
            status = await commit_heartbeat(db, self._clock())
            self._last = (self._monotonic(), status)
            return status
