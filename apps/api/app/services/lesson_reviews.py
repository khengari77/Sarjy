"""Teach-me review (``LESSONS_ENABLED``): choose a call's due point, grade the answer, list and delete points.

The call's point is chosen once, when the voice session is created, and stored on the session with everything later
steps need, so the bootstrap greeting and the turn that carries the review block read no extra rows. The grader is a
bounded background task like the lesson tracker: it runs after the reply is stored, never raises, reserves its
DeepSeek spend first, holds no database connection across the provider call, and writes through an ``UPDATE`` guarded
on the box and due time it read, so a point deleted or graded meanwhile is never changed twice.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Final

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.budget import DEEPSEEK_DAILY_MICRO_USD, DEEPSEEK_REQUEST_MICRO_USD
from app.domain.lesson_reviews import (
    CallReview,
    call_review_from_json,
    grader_messages,
    next_review,
    parse_review_result,
)
from app.infrastructure.database import LessonPoint, Turn
from app.services.lessons import ask_deepseek, reserve_spend

# Key on the voice session's stored pipeline: the review the call opens with (CallReview.as_json()). Absent when the
# call has none, so every other session's pipeline stays exactly as it was.
PIPELINE_KEY: Final = "lesson_review"
# Key on the same pipeline: the user turn that carried the review block. Set once, so one call reviews at most once.
CLAIMED_KEY: Final = "lesson_review_turn"
# Snapshot key on that user turn: the point it reviewed, for the grader and for the memory observer's skip.
SNAPSHOT_KEY: Final = "lesson_review_point"
GRADER_TIMEOUT_SECONDS: Final = 6.0
GRADER_MAX_TOKENS: Final = 20

# One grader per point at a time in this process; a second finalize for the same point skips.
_IN_FLIGHT: Final[set[str]] = set()


async def due_review(db: AsyncSession, owner_id: str, moment: datetime | None = None) -> CallReview | None:
    """The owner's most overdue point, or ``None``: one indexed read."""
    instant = (moment or datetime.now(UTC)).isoformat()
    point = await db.scalar(
        select(LessonPoint)
        .where(LessonPoint.owner_id == owner_id, LessonPoint.due_at <= instant)
        .order_by(LessonPoint.due_at, LessonPoint.id)
        .limit(1)
    )
    if point is None:
        return None
    return CallReview(point_id=point.id, topic=point.topic, question=point.question, point=point.point)


def call_review(pipeline: object) -> CallReview | None:
    """The review stored on a voice session's pipeline, if any."""
    return call_review_from_json(pipeline.get(PIPELINE_KEY)) if isinstance(pipeline, dict) else None


def unclaimed_review(pipeline: object) -> CallReview | None:
    """The call's review while no turn has carried it yet."""
    if not isinstance(pipeline, dict) or pipeline.get(CLAIMED_KEY) is not None:
        return None
    return call_review(pipeline)


def turn_in_review(turn: Turn) -> bool:
    """Whether the turn carried the review block: an answer to a recall question is not a fact about the user."""
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return isinstance(snapshot.get(SNAPSHOT_KEY), str)


async def grade_review(
    sessions: async_sessionmaker[AsyncSession],
    point_id: str,
    *,
    user_turn_id: str,
    reply_text: str,
    api_key: str,
    reserve_budget: bool = True,
    budget_units: int = DEEPSEEK_REQUEST_MICRO_USD,
    budget_limit: int = DEEPSEEK_DAILY_MICRO_USD,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int | None:
    """After the review turn: move the point's box and next due time. Returns the new box; never raises.

    A failed or malformed grade still pushes the point a day out in the same box, so the next call does not ask the
    same question again at once.
    """
    if point_id in _IN_FLIGHT:
        return None
    _IN_FLIGHT.add(point_id)
    try:
        return await _grade(
            sessions,
            point_id,
            user_turn_id=user_turn_id,
            reply_text=reply_text,
            api_key=api_key,
            reserve_budget=reserve_budget,
            budget_units=budget_units,
            budget_limit=budget_limit,
            transport=transport,
        )
    except Exception:  # noqa: BLE001 - fire-and-forget boundary must never escape
        return None
    finally:
        _IN_FLIGHT.discard(point_id)


async def _grade(
    sessions: async_sessionmaker[AsyncSession],
    point_id: str,
    *,
    user_turn_id: str,
    reply_text: str,
    api_key: str,
    reserve_budget: bool,
    budget_units: int,
    budget_limit: int,
    transport: httpx.AsyncBaseTransport | None,
) -> int | None:
    async with sessions() as db:
        point = await db.get(LessonPoint, point_id)
        user_turn = await db.get(Turn, user_turn_id)
        if point is None or user_turn is None:
            return None
        review = CallReview(point_id=point.id, topic=point.topic, question=point.question, point=point.point)
        box, due_at, answer = point.box, point.due_at, user_turn.text
    result = None
    if await reserve_spend(sessions, enabled=reserve_budget, units=budget_units, limit=budget_limit):
        result = parse_review_result(
            await ask_deepseek(
                grader_messages(review, answer, reply_text),
                api_key=api_key,
                max_tokens=GRADER_MAX_TOKENS,
                timeout=GRADER_TIMEOUT_SECONDS,
                transport=transport,
            )
        )
    moment = datetime.now(UTC)
    new_box, new_due = next_review(box, result or "none", moment)
    async with sessions() as db:
        changed = await db.execute(
            update(LessonPoint)
            .where(LessonPoint.id == point_id, LessonPoint.box == box, LessonPoint.due_at == due_at)
            .values(box=new_box, due_at=new_due, updated_at=moment.isoformat())
        )
        await db.commit()
    return new_box if changed.rowcount == 1 else None


async def list_points(db: AsyncSession, owner_id: str) -> list[LessonPoint]:
    """The owner's kept points, newest first."""
    rows = await db.scalars(
        select(LessonPoint)
        .where(LessonPoint.owner_id == owner_id)
        .order_by(LessonPoint.created_at.desc(), LessonPoint.id)
    )
    return list(rows.all())


async def delete_point(db: AsyncSession, owner_id: str, point_id: str) -> bool:
    """Delete one of the owner's points; ``False`` when there is no such point. The caller commits."""
    changed = await db.execute(delete(LessonPoint).where(LessonPoint.owner_id == owner_id, LessonPoint.id == point_id))
    return bool(changed.rowcount)


__all__ = [
    "CLAIMED_KEY",
    "PIPELINE_KEY",
    "SNAPSHOT_KEY",
    "call_review",
    "delete_point",
    "due_review",
    "grade_review",
    "list_points",
    "turn_in_review",
    "unclaimed_review",
]
