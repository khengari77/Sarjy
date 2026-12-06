"""Teach-me lessons (``LESSONS_ENABLED``): start, end, the map writer and the per-turn tracker.

The writer and the tracker are bounded background tasks built like ``services/titles.py``: they run after the reply
is stored, never raise into the caller, reserve their DeepSeek spend first, hold no database connection across the
provider call, and write only through a guarded ``UPDATE`` so a lesson ended meanwhile is never changed.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import UTC, datetime, timedelta
from typing import Final
from uuid import uuid4

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from app.domain.budget import DEEPSEEK_DAILY_MICRO_USD, DEEPSEEK_REQUEST_MICRO_USD
from app.domain.lesson_reviews import FIRST_BOX, MAX_POINT_CHARS, MAX_QUESTION_CHARS, first_due
from app.domain.lessons import (
    LessonPlan,
    lesson_block,
    lesson_instructions,
    map_writer_messages,
    next_done,
    parse_lesson_map,
    plan_from_json,
    tracker_messages,
)
from app.infrastructure.database import Lesson, LessonPoint, Turn, now
from app.infrastructure.upsert import insert_ignore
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
# A lesson whose map is still missing is written again after a later lesson turn, at most this many times in all.
MAX_MAP_ROUNDS: Final = 3
# A lesson nobody has moved for this long is left behind: the chat is ordinary conversation again.
IDLE_HOURS: Final = 6
MAX_TRACKED_LESSONS: Final = 1000

# One writer or tracker per lesson at a time in this process; a second finalize for the same lesson skips.
_IN_FLIGHT: Final[set[str]] = set()
# Per-process, bounded: lesson id -> map writer rounds so far.
_MAP_ROUNDS: Final[OrderedDict[str, int]] = OrderedDict()


def idle_cutoff(moment: datetime | None = None) -> str:
    """The ``updated_at`` before which an active lesson no longer counts."""
    return ((moment or datetime.now(UTC)) - timedelta(hours=IDLE_HOURS)).isoformat()


def active_lesson_id(conversation_id):
    """Scalar subquery: the id of the conversation's newest active, recent lesson (at most one row joins)."""
    # Aliased, so it never correlates with a Lesson the enclosing statement also selects.
    inner = aliased(Lesson)
    return (
        select(inner.id)
        .where(inner.conversation_id == conversation_id, inner.status == ACTIVE, inner.updated_at > idle_cutoff())
        .order_by(inner.created_at.desc())
        .limit(1)
        .scalar_subquery()
    )


async def active_lesson(db: AsyncSession, conversation_id: str) -> Lesson | None:
    """The conversation's active lesson, if any: one indexed read."""
    return await db.scalar(select(Lesson).where(Lesson.id == active_lesson_id(conversation_id)))


def lesson_text(lesson: Lesson) -> str:
    """This turn's lesson rule and block, from the stored row."""
    return lesson_instructions(lesson.topic, plan_from_json(lesson.plan), lesson.steps_done)


def lesson_view(lesson: Lesson) -> dict:
    """What the lesson card shows: the topic, the goal and each step's title with its done mark. Never the points or
    check questions, so the card cannot give answers away before Sarjy asks."""
    plan = plan_from_json(lesson.plan)
    steps = [] if plan is None else [step.title for step in plan.steps]
    done = min(lesson.steps_done, len(steps))
    return {
        "id": lesson.id,
        "topic": lesson.topic,
        "goal": plan.goal if plan is not None else lesson.goal,
        "steps": [{"title": title, "done": index < done} for index, title in enumerate(steps)],
        "steps_done": done,
        "total": len(steps),
    }


def lesson_context_text(lesson: Lesson) -> str:
    """The lesson block exactly as the next turn's instructions carry it (the context view lists it)."""
    return lesson_block(lesson.topic, plan_from_json(lesson.plan), lesson.steps_done)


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


async def save_passed_points(
    db: AsyncSession, *, owner_id: str, lesson_id: str, topic: str, plan: LessonPlan, done: int, moved: int
) -> None:
    """Keep the steps the learner just passed (``done`` up to ``moved``) as points for a later review; the caller
    commits. A step already kept is left as it is, so a replayed tracker never resets its schedule."""
    moment = datetime.now(UTC)
    for index in range(done, min(moved, len(plan.steps))):
        step = plan.steps[index]
        await insert_ignore(
            db,
            LessonPoint,
            {
                "id": str(uuid4()),
                "owner_id": owner_id,
                "lesson_id": lesson_id,
                "step_index": index,
                "topic": topic,
                "point": step.point[:MAX_POINT_CHARS],
                "question": step.check[:MAX_QUESTION_CHARS],
                "box": FIRST_BOX,
                "due_at": first_due(moment),
                "created_at": moment.isoformat(),
                "updated_at": moment.isoformat(),
            },
            index_elements=["lesson_id", "step_index"],
        )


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


async def reserve_spend(sessions: async_sessionmaker[AsyncSession], *, enabled: bool, units: int, limit: int) -> bool:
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
    """Write the lesson map once (one retry on an invalid answer); never raises at the background boundary.

    Called when the lesson starts and again after a lesson turn while the map is still missing (a timeout, a denied
    budget, a restart before the task ran), at most ``MAX_MAP_ROUNDS`` times per lesson in this process.
    """
    rounds = _MAP_ROUNDS.get(lesson_id, 0)
    if lesson_id in _IN_FLIGHT or rounds >= MAX_MAP_ROUNDS:
        return None
    _MAP_ROUNDS[lesson_id] = rounds + 1
    _MAP_ROUNDS.move_to_end(lesson_id)
    while len(_MAP_ROUNDS) > MAX_TRACKED_LESSONS:
        _MAP_ROUNDS.popitem(last=False)
    _IN_FLIGHT.add(lesson_id)
    try:
        async with sessions() as db:
            lesson = await db.get(Lesson, lesson_id)
            if lesson is None or lesson.status != ACTIVE or lesson.plan is not None:
                return None
            topic, goal = lesson.topic, lesson.goal
        plan = None
        for _ in range(MAP_ATTEMPTS):
            if not await reserve_spend(sessions, enabled=reserve_budget, units=budget_units, limit=budget_limit):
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

    Returns the new count when it changed. A lesson still without a map gets its map written again instead. A
    lesson that was already finished when this turn started (its reply carried the summing-up) is ended, so the
    chat goes back to ordinary conversation. Every write is guarded on the count it read, so two trackers can never
    move it twice or backwards.
    """
    options = {
        "api_key": api_key,
        "reserve_budget": reserve_budget,
        "budget_units": budget_units,
        "budget_limit": budget_limit,
        "transport": transport,
    }
    if lesson_id in _IN_FLIGHT:
        return None
    _IN_FLIGHT.add(lesson_id)
    try:
        outcome = await _track(sessions, lesson_id, user_turn_id=user_turn_id, reply_text=reply_text, **options)
    except Exception:  # noqa: BLE001 - fire-and-forget boundary must never escape
        return None
    finally:
        _IN_FLIGHT.discard(lesson_id)
    if outcome == _NEEDS_MAP:
        await write_lesson_map(sessions, lesson_id, **options)
        return None
    return outcome if isinstance(outcome, int) else None


_NEEDS_MAP: Final = "needs_map"


async def _track(
    sessions: async_sessionmaker[AsyncSession],
    lesson_id: str,
    *,
    user_turn_id: str,
    reply_text: str,
    api_key: str,
    reserve_budget: bool,
    budget_units: int,
    budget_limit: int,
    transport: httpx.AsyncBaseTransport | None,
) -> int | str | None:
    async with sessions() as db:
        lesson = await db.get(Lesson, lesson_id)
        user_turn = await db.get(Turn, user_turn_id)
        if lesson is None or user_turn is None or lesson.status != ACTIVE:
            return None
        plan = plan_from_json(lesson.plan)
        done = lesson.steps_done
        if plan is None:
            return _NEEDS_MAP
        if done >= len(plan.steps):
            moment = now()
            await db.execute(
                update(Lesson)
                .where(Lesson.id == lesson_id, Lesson.status == ACTIVE, Lesson.steps_done == done)
                .values(status=ENDED, ended_at=moment, updated_at=moment)
            )
            await db.commit()
            return None
        question = await _previous_question(db, user_turn)
        answer = user_turn.text
        owner_id, topic = lesson.owner_id, lesson.topic
    if not await reserve_spend(sessions, enabled=reserve_budget, units=budget_units, limit=budget_limit):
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
        if changed.rowcount == 1:
            # The passed steps become review points in the same commit as the progress that passed them.
            await save_passed_points(
                db, owner_id=owner_id, lesson_id=lesson_id, topic=topic, plan=plan, done=done, moved=moved
            )
        await db.commit()
    return moved if changed.rowcount == 1 else None


__all__ = [
    "ACTIVE",
    "ENDED",
    "SNAPSHOT_KEY",
    "active_lesson",
    "active_lesson_id",
    "idle_cutoff",
    "end_active_lesson",
    "lesson_context_text",
    "lesson_text",
    "lesson_view",
    "reserve_spend",
    "save_passed_points",
    "start_lesson",
    "track_lesson_turn",
    "turn_in_lesson",
    "write_lesson_map",
]
