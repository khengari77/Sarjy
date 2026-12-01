"""Per-user usage window: check before a turn, charge after it.

A window opens at the owner's first charged turn and lasts ``usage_window_hours``. ``charge`` is one
``INSERT ... ON CONFLICT DO UPDATE`` whose ``CASE`` either restarts an expired window with this turn's tokens or adds
them to the open one, so concurrent charges never lose an update at the window edge. A turn is refused only when the
window is already used up, so a reply is never cut off midway; overshooting by one reply is accepted.
"""

import time
from datetime import UTC, datetime

from sqlalchemy import case
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.usage import WindowState, window_state
from app.infrastructure.database import UsageWindow
from app.infrastructure.upsert import insert_for

USAGE_LIMIT_REACHED = "USAGE_LIMIT_REACHED"


def _window_seconds(config: Settings) -> int:
    return config.usage_window_hours * 3600


def _now(now: int | None) -> int:
    return int(time.time()) if now is None else now


async def current(db: AsyncSession, owner_id: str, config: Settings, *, now: int | None = None) -> WindowState:
    row = await db.get(UsageWindow, owner_id)
    return window_state(
        row.window_started_at if row is not None else None,
        row.tokens_used if row is not None else 0,
        now=_now(now),
        window_seconds=_window_seconds(config),
        limit=config.usage_tokens_per_window,
    )


def refusal(row: UsageWindow | None, config: Settings, *, now: int | None = None) -> dict | None:
    """``check`` for a window row the caller already read (``None``: the owner has no window yet)."""
    if not config.usage_limit_enabled:
        return None
    moment = _now(now)
    state = window_state(
        row.window_started_at if row is not None else None,
        row.tokens_used if row is not None else 0,
        now=moment,
        window_seconds=_window_seconds(config),
        limit=config.usage_tokens_per_window,
    )
    if not state.exhausted or state.resets_at is None:
        return None
    return {
        "code": USAGE_LIMIT_REACHED,
        "resets_at": datetime.fromtimestamp(state.resets_at, UTC).isoformat(),
        "resets_in_seconds": max(0, state.resets_at - moment),
    }


async def check(db: AsyncSession, owner_id: str, config: Settings, *, now: int | None = None) -> dict | None:
    """``None`` when the owner may start a turn, else the refusal detail with the reset time."""
    if not config.usage_limit_enabled:
        return None
    return refusal(await db.get(UsageWindow, owner_id), config, now=now)


async def charge(db: AsyncSession, owner_id: str, tokens: int, config: Settings, *, now: int | None = None) -> int:
    """Add ``tokens`` to the owner's window in one atomic statement; returns the window's new total."""
    if tokens <= 0:
        return 0
    moment = _now(now)
    expired = UsageWindow.window_started_at <= moment - _window_seconds(config)
    statement = (
        insert_for(db)(UsageWindow)
        .values(owner_id=owner_id, window_started_at=moment, tokens_used=tokens)
        .on_conflict_do_update(
            index_elements=["owner_id"],
            set_={
                "tokens_used": case((expired, tokens), else_=UsageWindow.tokens_used + tokens),
                "window_started_at": case((expired, moment), else_=UsageWindow.window_started_at),
            },
        )
        .returning(UsageWindow.tokens_used)
    )
    return int(await db.scalar(statement) or 0)


__all__ = ["USAGE_LIMIT_REACHED", "charge", "check", "current", "refusal"]
