"""Worker tool route ``POST /internal/agent/tool/start_lesson`` (``LESSONS_ENABLED``).

Built like the web search tool: the active session's own turn and one durable tool operation per model call, so a
replay returns the stored result and never starts a second lesson. The lesson map is written after the response, in
the background, while the user answers the opening question.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.lessons import STARTED_NOTE, TOOL_NAME, clean_goal, clean_topic
from app.services.lessons import start_lesson, write_lesson_map
from app.services.tool_operations import ToolOperationError, claim_tool_operation, complete_tool_operation

ToolTurn = Callable[..., Awaitable[Any]]


class StartLessonInput(BaseModel):
    turn_id: str
    request_id: str = Field(min_length=1, max_length=100)
    topic: str = Field(max_length=500)
    goal: str | None = Field(default=None, max_length=500)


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


__all__ = ["StartLessonInput", "register_lesson_tool_route"]
