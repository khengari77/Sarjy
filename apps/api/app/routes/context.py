"""Context inspection endpoints: the chat's context blocks and one turn's context receipt."""

from typing import Literal

from fastapi import Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.context_blocks import DEFAULT_LIMIT, MAX_LIMIT, list_context_blocks
from app.services.context_operations import ContextOperationError
from app.services.turn_context_receipt import get_turn_context_receipt


class ContextBlock(BaseModel):
    id: str
    kind: str
    role: str
    text: str
    truncated: bool
    estimated_tokens: int
    state: str
    reason: str | None


class ContextBlockCounts(BaseModel):
    included: int
    excluded: int
    blocked: int
    outside_window: int
    not_sent: int
    total: int


class ContextBlocks(BaseModel):
    conversation_id: str
    revision: int
    token_estimate_method: str
    included_tokens_estimate: int
    counts: ContextBlockCounts
    limit: int
    offset: int
    has_more: bool
    blocks: list[ContextBlock]


class TurnContextIncluded(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    kind: Literal["memory", "tool", "history"]
    text: str
    trust: Literal["data", "conversation"]
    # True when the live policy now blocks this record: its id stays, its text is not shown.
    withheld: bool = False


class TurnContextExcluded(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    reason: Literal[
        "hidden",
        "excluded_in_conversation",
        "deleted",
        "derived",
        "source_of_blocked_memory",
        "restates_forgotten_fact",
    ]


class TurnContextBudget(BaseModel):
    model_config = ConfigDict(extra="forbid")
    used_chars: int
    limit_chars: int


class TurnContextDiff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    added: list[str]
    removed: list[str]


class TurnContextReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn_id: str
    revision: int
    prompt_sha256: str = Field(
        description="Digest of this receipt's own content (revision, ids, shown text), not of the compiled prompt."
    )
    history_count: int
    included: list[TurnContextIncluded]
    excluded: list[TurnContextExcluded]
    budget: TurnContextBudget
    previous_turn_id: str | None
    diff: TurnContextDiff


def _context_error(exc: ContextOperationError) -> HTTPException:
    return HTTPException(exc.status, detail={"code": exc.code})


def register_context_routes(app, *, database, identity, lessons: bool = False):
    @app.get(
        "/v1/conversations/{conversation_id}/turns/{turn_id}/context",
        response_model=TurnContextReceipt,
    )
    async def get_turn_context(
        conversation_id: str,
        turn_id: str,
        user=Depends(identity),
        db: AsyncSession = Depends(database),
    ):
        return await get_turn_context_receipt(db, owner_id=user.id, conversation_id=conversation_id, turn_id=turn_id)

    @app.get("/v1/conversations/{conversation_id}/context/blocks", response_model=ContextBlocks)
    async def get_context_blocks(
        conversation_id: str,
        limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
        offset: int = Query(0, ge=0),
        user=Depends(identity),
        db: AsyncSession = Depends(database),
    ):
        try:
            return await list_context_blocks(
                db, owner_id=user.id, conversation_id=conversation_id, limit=limit, offset=offset, lessons=lessons
            )
        except ContextOperationError as exc:
            raise _context_error(exc) from exc
