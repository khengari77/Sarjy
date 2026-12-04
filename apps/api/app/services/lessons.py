"""Teach-me lessons (``LESSONS_ENABLED``): start, end, the map writer and the per-turn tracker.

The writer and the tracker are bounded background tasks built like ``services/titles.py``: they run after the reply
is stored, never raise into the caller, reserve their DeepSeek spend first, hold no database connection across the
provider call, and write only through a guarded ``UPDATE`` so a lesson ended meanwhile is never changed.
"""

from __future__ import annotations

import asyncio
from typing import Final
from uuid import uuid4

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.budget import DEEPSEEK_DAILY_MICRO_USD, DEEPSEEK_REQUEST_MICRO_USD
from app.domain.lessons import (
    LessonPlan,
    lesson_instructions,
    map_writer_messages,
    next_done,
    parse_lesson_map,
    plan_from_json,
    tracker_messages,
)
from app.infrastructure.database import Lesson, Turn, now
from app.services.budget import reserve

ACTIVE: Final = "active"
ENDED: Final = "ended"
# Snapshot key on the user turn: the lesson whose block this turn's instructions carried. Absent otherwise, so every
# snapshot outside a lesson stays exactly as it was.
SNAPSHOT_KEY: Final = "lesson_id"
LESSON_MODEL: Final = "deepseek-flash"
LESSON_URL: Final = "https://api.deepseek.com/v1/chat/completions"
MAP_TIMEOUT_SECONDS: Final = 12.0
TRACKER_TIMEOUT_SECONDS: Final = 6.0
MAP_MAX_TOKENS: Final = 700
TRACKER_MAX_TOKENS: Final = 40
MAP_ATTEMPTS: Final = 2

# One writer or tracker per lesson at a time in this process; a second finalize for the same lesson skips.
_IN_FLIGHT: Final[set[str]] = set()


async def active_lesson(db: AsyncSession, conversation_id: str) -> Lesson | None:
    """The conversation's active lesson, if any: one indexed read."""
    return await db.scalar(
        select(Lesson)
        .where(Lesson.conversation_id == conversation_id, Lesson.status == ACTIVE)
        .order_by(Lesson.created_at.desc())
        .limit(1)
    )


def lesson_text(lesson: Lesson) -> str:
    """This turn's lesson rule and block, from the stored row."""
    return lesson_instructions(lesson.topic, plan_from_json(lesson.plan), lesson.steps_done)


def turn_in_lesson(turn: Turn) -> bool:
    """Whether the turn's instructions carried a lesson: its answers to check questions are not facts about the user."""
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return isinstance(snapshot.get(SNAPSHOT_KEY), str)


async def start_lesson(
    db: AsyncSession, *, owner_id: str, conversation_id: str, topic: str, goal: str | None
) -> Lesson:
    """End any active lesson in the conversation and start this one; the caller commits."""
    moment = now()
    await db.execute(
        update(Lesson)
        .where(Lesson.conversation_id == conversation_id, Lesson.status == ACTIVE)
        .values(status=ENDED, ended_at=moment, updated_at=moment)
    )
    lesson = Lesson(
        id=str(uuid4()),
        owner_id=owner_id,
        conversation_id=conversation_id,
        topic=topic,
        goal=goal,
        steps_done=0,
        status=ACTIVE,
        created_at=moment,
        updated_at=moment,
    )
    db.add(lesson)
    return lesson


async def end_active_lesson(db: AsyncSession, *, owner_id: str, conversation_id: str) -> bool:
    """End the conversation's active lesson; ``False`` when there was none. The caller commits."""
    moment = now()
    changed = await db.execute(
        update(Lesson)
        .where(Lesson.owner_id == owner_id, Lesson.conversation_id == conversation_id, Lesson.status == ACTIVE)
        .values(status=ENDED, ended_at=moment, updated_at=moment)
    )
    return bool(changed.rowcount)


async def ask_deepseek(
    messages: list[dict[str, str]],
    *,
    api_key: str,
    max_tokens: int,
    timeout: float,
    transport: httpx.AsyncBaseTransport | None = None,
) -> str | None:
    """One JSON-mode DeepSeek call; any failure is an ordinary ``None``."""
    if not api_key.strip():
        return None
    payload = {
        "model": LESSON_MODEL,
        "messages": messages,
        "temperature": 0,
        "max_tokens": max_tokens,
        "thinking": {"type": "disabled"},
        "response_format": {"type": "json_object"},
        "stream": False,
    }
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                response = await client.post(LESSON_URL, headers={"authorization": f"Bearer {api_key}"}, json=payload)
                response.raise_for_status()
                data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (TimeoutError, httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return None
    return content if isinstance(content, str) else None


async def _reserved(sessions: async_sessionmaker[AsyncSession], *, enabled: bool, units: int, limit: int) -> bool:
    if not enabled:
        return True
    try:
        async with sessions() as db:
            await reserve(db, "deepseek", units=units, limit=limit)
        return True
    except ValueError:
        return False


async def write_lesson_map(
    sessions: async_sessionmaker[AsyncSession],
    lesson_id: str,
    *,
    api_key: str,
    reserve_budget: bool = True,
    budget_units: int = DEEPSEEK_REQUEST_MICRO_USD,
    budget_limit: int = DEEPSEEK_DAILY_MICRO_USD,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LessonPlan | None:
    """Write the lesson map once (one retry on an invalid answer); never raises at the background boundary."""
    if lesson_id in _IN_FLIGHT:
        return None
    _IN_FLIGHT.add(lesson_id)
    try:
        async with sessions() as db:
            lesson = await db.get(Lesson, lesson_id)
            if lesson is None or lesson.status != ACTIVE or lesson.plan is not None:
                return None
            topic, goal = lesson.topic, lesson.goal
        plan = None
        for _ in range(MAP_ATTEMPTS):
            if not await _reserved(sessions, enabled=reserve_budget, units=budget_units, limit=budget_limit):
                return None
            plan = parse_lesson_map(
                await ask_deepseek(
                    map_writer_messages(topic, goal),
                    api_key=api_key,
                    max_tokens=MAP_MAX_TOKENS,
                    timeout=MAP_TIMEOUT_SECONDS,
                    transport=transport,
                )
            )
            if plan is not None:
                break
        if plan is None:
            return None
        async with sessions() as db:
            changed = await db.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id, Lesson.status == ACTIVE, Lesson.plan.is_(None))
                .values(plan=plan.as_json(), updated_at=now())
            )
            await db.commit()
        return plan if changed.rowcount == 1 else None
    except Exception:  # noqa: BLE001 - fire-and-forget boundary must never escape
        return None
    finally:
        _IN_FLIGHT.discard(lesson_id)


async def _previous_question(db: AsyncSession, user_turn: Turn) -> str:
    """The tutor's reply before this user turn: the question the learner was answering."""
    reply = await db.scalar(
        select(Turn.text)
        .where(
            Turn.conversation_id == user_turn.conversation_id,
            Turn.role == "assistant",
            Turn.created_at < user_turn.created_at,
        )
        .order_by(Turn.created_at.desc(), Turn.id.desc())
        .limit(1)
    )
    return reply or ""


async def track_lesson_turn(
    sessions: async_sessionmaker[AsyncSession],
    lesson_id: str,
    *,
    user_turn_id: str,
    reply_text: str,
    api_key: str,
    reserve_budget: bool = True,
    budget_units: int = DEEPSEEK_REQUEST_MICRO_USD,
    budget_limit: int = DEEPSEEK_DAILY_MICRO_USD,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int | None:
    """After a lesson turn: move ``steps_done`` forward when the learner showed they understand. Never raises.

    Returns the new count when it changed. Without a map there is nothing to track, and a finished lesson is left
    alone. The write is guarded on the count it read, so two trackers can never move it twice or backwards.
    """
    if lesson_id in _IN_FLIGHT:
        return None
    _IN_FLIGHT.add(lesson_id)
    try:
        async with sessions() as db:
            lesson = await db.get(Lesson, lesson_id)
            user_turn = await db.get(Turn, user_turn_id)
            if lesson is None or user_turn is None or lesson.status != ACTIVE:
                return None
            plan = plan_from_json(lesson.plan)
            done = lesson.steps_done
            if plan is None or done >= len(plan.steps):
                return None
            question = await _previous_question(db, user_turn)
            answer = user_turn.text
        if not await _reserved(sessions, enabled=reserve_budget, units=budget_units, limit=budget_limit):
            return None
        verdict = await ask_deepseek(
            tracker_messages(plan, done, question, answer, reply_text),
            api_key=api_key,
            max_tokens=TRACKER_MAX_TOKENS,
            timeout=TRACKER_TIMEOUT_SECONDS,
            transport=transport,
        )
        moved = next_done(verdict, total=len(plan.steps), done=done)
        if moved == done:
            return None
        async with sessions() as db:
            changed = await db.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id, Lesson.status == ACTIVE, Lesson.steps_done == done)
                .values(steps_done=moved, updated_at=now())
            )
            await db.commit()
        return moved if changed.rowcount == 1 else None
    except Exception:  # noqa: BLE001 - fire-and-forget boundary must never escape
        return None
    finally:
        _IN_FLIGHT.discard(lesson_id)


__all__ = [
    "ACTIVE",
    "ENDED",
    "SNAPSHOT_KEY",
    "active_lesson",
    "end_active_lesson",
    "lesson_text",
    "start_lesson",
    "track_lesson_turn",
    "turn_in_lesson",
    "write_lesson_map",
]
