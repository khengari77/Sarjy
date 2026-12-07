"""Lesson routes (``LESSONS_ENABLED``): the worker's ``start_lesson`` tool and the browser's lesson card.

``POST /internal/agent/tool/start_lesson`` is built like the web search tool: the active session's own turn and one durable tool operation per model call, so a
replay returns the stored result and never starts a second lesson. The lesson map is written after the response, in
the background, while the user answers the opening question.

``GET /v1/conversations/{id}/lesson`` and ``POST /v1/conversations/{id}/lesson/end`` serve the card beside the orb.
``GET /v1/lesson-points`` and ``DELETE /v1/lesson-points/{id}`` list and delete the points kept for later review.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.lessons import STARTED_NOTE, TOOL_NAME, clean_goal, clean_topic
from app.services.authorization import owned_conversation
from app.services.lesson_reviews import delete_point, list_points
from app.services.lessons import active_lesson, end_active_lesson, lesson_view, start_lesson, write_lesson_map
from app.services.tool_operations import ToolOperationError, claim_tool_operation, complete_tool_operation

ToolTurn = Callable[..., Awaitable[Any]]


class StartLessonInput(BaseModel):
    turn_id: str
    request_id: str = Field(min_length=1, max_length=100)
    topic: str = Field(max_length=500)
    goal: str | None = Field(default=None, max_length=500)


class LessonStepView(BaseModel):
    title: str
    done: bool


class LessonView(BaseModel):
    id: str
    topic: str
    goal: str | None
    # Empty while the map is still being written.
    steps: list[LessonStepView]
    steps_done: int
    total: int


class ActiveLesson(BaseModel):
    lesson: LessonView | None


class EndedLesson(BaseModel):
    ended: bool


class LessonPointView(BaseModel):
    id: str
    topic: str
    point: str
    question: str
    # Leitner box 1 to 4; due_at is when a call may next open with its question.
    box: int
    due_at: str
    created_at: str


class LessonPoints(BaseModel):
    points: list[LessonPointView]


def _require_lessons(config: Settings) -> None:
    if not config.lessons_enabled:
        raise HTTPException(404, detail={"code": "LESSONS_DISABLED"})


def register_lesson_routes(app, *, config: Settings, database, identity) -> None:
    """The card's routes. Always registered, so the public contract is the same either way (like Wordle's); while the
    switch is off they answer 404 ``LESSONS_DISABLED`` and the browser shows no card."""

    @app.get("/v1/conversations/{conversation_id}/lesson", response_model=ActiveLesson)
    async def get_lesson(conversation_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        """The chat's active lesson for the card, or ``null``; another person's chat is a 404."""
        _require_lessons(config)
        await owned_conversation(db, user.id, conversation_id)
        lesson = await active_lesson(db, conversation_id)
        return {"lesson": None if lesson is None else lesson_view(lesson)}

    @app.post("/v1/conversations/{conversation_id}/lesson/end", response_model=EndedLesson)
    async def end_lesson(conversation_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        """The card's End button: the same end as "stop the lesson". Repeating it answers ``ended: false``."""
        _require_lessons(config)
        await owned_conversation(db, user.id, conversation_id)
        ended = await end_active_lesson(db, owner_id=user.id, conversation_id=conversation_id)
        await db.commit()
        return {"ended": ended}

    @app.get("/v1/lesson-points", response_model=LessonPoints)
    async def get_lesson_points(user=Depends(identity), db: AsyncSession = Depends(database)):
        """The points kept from the user's lessons for later review, newest first."""
        _require_lessons(config)
        rows = await list_points(db, user.id)
        return {
            "points": [
                {
                    "id": row.id,
                    "topic": row.topic,
                    "point": row.point,
                    "question": row.question,
                    "box": row.box,
                    "due_at": row.due_at,
                    "created_at": row.created_at,
                }
                for row in rows
            ]
        }

    @app.delete("/v1/lesson-points/{point_id}", status_code=204)
    async def remove_lesson_point(point_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        """Delete one kept point; another person's point or a missing one is a 404."""
        _require_lessons(config)
        if not await delete_point(db, user.id, point_id):
            raise HTTPException(404, detail={"code": "LESSON_POINT_NOT_FOUND"})
        await db.commit()
        return None


def register_lesson_tool_route(
    app,
    *,
    config: Settings,
    database,
    guard,
    sessions,
    tool_turn: ToolTurn,
    claim_replay: Callable[[Any], dict | None],
) -> None:
    """Register the route only when the switch is on; off, the path does not exist (404)."""
    if not config.lessons_enabled:
        return

    @app.post("/internal/agent/tool/start_lesson")
    async def agent_start_lesson(
        body: StartLessonInput,
        request: Request,
        background: BackgroundTasks,
        db: AsyncSession = Depends(database),
    ):
        voice, conversation, _turn = await tool_turn(guard, config, db, request, body.turn_id)
        topic = clean_topic(body.topic)
        if topic is None:
            return {"error": "TOPIC_REQUIRED", "message": "Ask the user what they would like to learn."}
        goal = clean_goal(body.goal)
        try:
            claim = await claim_tool_operation(
                db,
                turn_id=body.turn_id,
                operation_key=body.request_id,
                name=TOOL_NAME,
                arguments={"topic": topic, "goal": goal},
            )
        except ToolOperationError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        replay = claim_replay(claim)
        if replay is not None:
            return replay
        lesson = await start_lesson(
            db, owner_id=conversation.owner_id, conversation_id=voice.conversation_id, topic=topic, goal=goal
        )
        result = {"status": "started", "topic": topic, "note": STARTED_NOTE}
        # The lesson and the completed operation commit together: a replay finds both or neither.
        await complete_tool_operation(db, operation_key=body.request_id, result=result)
        await db.commit()
        background.add_task(
            write_lesson_map,
            sessions,
            lesson.id,
            api_key=config.deepseek_api_key,
            reserve_budget=config.deepseek_budget_enabled,
            budget_units=config.deepseek_request_micro_usd,
            budget_limit=config.deepseek_daily_micro_usd,
        )
        return result


__all__ = [
    "ActiveLesson",
    "EndedLesson",
    "LessonPointView",
    "LessonPoints",
    "LessonStepView",
    "LessonView",
    "StartLessonInput",
    "register_lesson_routes",
    "register_lesson_tool_route",
]
