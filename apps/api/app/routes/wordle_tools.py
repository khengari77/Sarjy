"""Model-facing Wordle tool routes (play, guess, status, close) and the worker's read of the latest guess.

The tools reuse the Wordle services for the conversation owner and keep the
voice-turn tool-operation ledger, so a retried call replays one result.
"""

from typing import Literal

from fastapi import Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.wordle import PlayMode
from app.services.wordle import WordleSource
from app.services.wordle_tools import wordle_latest, wordle_tool


class WordleToolInput(BaseModel):
    turn_id: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=1, max_length=100)
    word: str | None = Field(default=None, max_length=40)
    confirm: bool = False
    # wordle-play only, with random rounds on: "daily" names today's puzzle, "new" asks for another word.
    mode: Literal["any", "daily", "new"] | None = None


ROUTES = {
    "wordle-play": "play",
    "wordle-guess": "guess",
    "wordle-status": "status",
    "wordle-close": "close",
    "wordle-reset": "reset",
    "wordle-hint": "hint",
}


def register_wordle_tool_routes(app, *, config: Settings, database, run_tool, source: WordleSource):
    def make(path: str, action: str):
        @app.post(f"/internal/agent/tool/{path}", name=f"agent_{action}_wordle")
        async def route(body: WordleToolInput, request: Request, db: AsyncSession = Depends(database)):
            async def effect(owner_id, _conversation_id):
                return await wordle_tool(
                    db,
                    action=action,
                    owner_id=owner_id,
                    enabled=config.wordle_enabled,
                    source=source,
                    timezone=config.wordle_timezone,
                    word=body.word,
                    request_id=body.request_id,
                    confirm=body.confirm,
                    rounds=config.wordle_rounds,
                    mode=PlayMode(body.mode) if body.mode else None,
                )

            arguments = {"word": body.word} if action == "guess" else {}
            if action == "play" and body.mode:
                arguments = {"mode": body.mode}
            return await run_tool(db, request, body, f"wordle_{action}", arguments, effect)

    for path, action in ROUTES.items():
        make(path, action)


def register_wordle_latest_route(app, *, config: Settings, database, owner_of, source: WordleSource):
    """``/internal/agent/wordle/latest``: the call owner's game after a guess typed on the board (no turn needed)."""

    @app.post("/internal/agent/wordle/latest", name="agent_latest_wordle")
    async def latest(request: Request, db: AsyncSession = Depends(database)):
        owner_id = await owner_of(request, db)
        return await wordle_latest(
            db,
            owner_id=owner_id,
            enabled=config.wordle_enabled,
            source=source,
            timezone=config.wordle_timezone,
            rounds=config.wordle_rounds,
        )
