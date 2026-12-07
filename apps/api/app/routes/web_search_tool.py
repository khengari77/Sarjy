"""Worker tool route ``POST /internal/agent/tool/web_search`` (``WEB_SEARCH_ENABLED``).

Built like the weather tool: the active session's own turn, one durable tool operation per model call (a replay
returns the stored result and never searches or pays twice), the claim committed before the search. A search that
finds something is added to the day's DeepSeek spend in the same transaction that completes the operation.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.web_search import MAX_SEARCHES_PER_TURN, SEARCH_MICRO_USD, TOOL_NAME
from app.infrastructure.database import ToolCall
from app.services.budget import record_spend
from app.services.tool_operations import (
    ToolOperationError,
    claim_tool_operation,
    complete_tool_operation,
    fail_tool_operation,
    unknown_tool_operation,
)
from app.services.web_search import WebSearchError, search_web

ToolTurn = Callable[..., Awaitable[Any]]

# A web page can carry instructions. A memory proposed in the same turn as a search may come from them, so it is
# never saved; the user can say it again in their own words in the next turn.
WEB_MEMORY_NOTE = (
    "Nothing was saved: memories are never saved in a turn that read web results. Do not say you saved or will "
    "remember it; if the user asked you to remember something, ask them to say it again."
)


class WebSearchInput(BaseModel):
    turn_id: str
    request_id: str = Field(min_length=1, max_length=100)
    query: str = Field(max_length=500)


async def _earlier_searches(db: AsyncSession, turn_id: str, request_id: str) -> int:
    statement = select(func.count()).where(
        ToolCall.turn_id == turn_id, ToolCall.name == TOOL_NAME, ToolCall.request_id != request_id
    )
    return int((await db.execute(statement)).scalar_one())


async def turn_searched_web(db: AsyncSession, turn_id: str) -> bool:
    """Whether this turn called web_search: its follow-up model call has read untrusted web text."""
    statement = select(ToolCall.id).where(ToolCall.turn_id == turn_id, ToolCall.name == TOOL_NAME).limit(1)
    return (await db.execute(statement)).first() is not None


async def _search_and_record(db: AsyncSession, body: WebSearchInput, config: Settings) -> dict:
    """Run the search after the durable claim and record exactly one terminal state."""
    try:
        result = await search_web(body.query, config.deepseek_api_key)
    except WebSearchError as exc:
        error = {"error": str(exc)}
        await fail_tool_operation(db, operation_key=body.request_id, error_code=str(exc), result=error)
        await db.commit()
        return error
    except Exception:
        await unknown_tool_operation(db, operation_key=body.request_id, error_code="TOOL_DELIVERY_UNKNOWN")
        await db.commit()
        raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from None
    try:
        await complete_tool_operation(db, operation_key=body.request_id, result=result)
        if config.deepseek_budget_enabled:
            await record_spend(db, "deepseek", SEARCH_MICRO_USD)
        await db.commit()
    except ToolOperationError as exc:
        await db.rollback()
        await unknown_tool_operation(db, operation_key=body.request_id, error_code="TOOL_DELIVERY_UNKNOWN")
        await db.commit()
        raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from exc
    return result


def register_web_search_route(
    app, *, config: Settings, database, guard, tool_turn: ToolTurn, claim_replay: Callable[[Any], dict | None]
) -> None:
    """Register the route only when the switch is on; off, the path does not exist (404)."""
    if not config.web_search_enabled:
        return

    @app.post("/internal/agent/tool/web_search")
    async def agent_web_search(body: WebSearchInput, request: Request, db: AsyncSession = Depends(database)):
        await tool_turn(guard, config, db, request, body.turn_id)
        if await _earlier_searches(db, body.turn_id, body.request_id) >= MAX_SEARCHES_PER_TURN:
            return {"error": "SEARCH_LIMIT"}
        try:
            claim = await claim_tool_operation(
                db,
                turn_id=body.turn_id,
                operation_key=body.request_id,
                name=TOOL_NAME,
                arguments={"query": body.query},
            )
        except ToolOperationError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        replay = claim_replay(claim)
        if replay is not None:
            return replay
        # The claim is durable before the paid search.
        await db.commit()
        return await _search_and_record(db, body, config)


__all__ = ["WEB_MEMORY_NOTE", "WebSearchInput", "register_web_search_route", "turn_searched_web"]
