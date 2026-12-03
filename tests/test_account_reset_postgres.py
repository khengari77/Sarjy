"""Account reset on PostgreSQL, where foreign keys are enforced (SQLite, which the route tests use, does not).

Every owned table gets a row linked the way production links them, including a memory correction chain, then the
reset must leave the owner with nothing but the login and the usage window, and another owner untouched. Runs against
migrated pgvector PostgreSQL (CI's own step; a skip fails it).
"""

import asyncio
import os
from uuid import uuid4

import pytest
from app.infrastructure.database import (
    ContextExclusion,
    ContextOperation,
    ContextRevision,
    ContextSnapshot,
    Conversation,
    Identity,
    Memory,
    MemoryCaptureDecision,
    MemoryTerm,
    MemoryWriteRequest,
    SettingRevision,
    SettingWriteRequest,
    ToolCall,
    Turn,
    TurnMetric,
    UsageWindow,
    UserSetting,
    VoiceSession,
    WordleGame,
    WordleGuess,
)
from app.services.account_reset import reset_account
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

OWNED = (
    ContextExclusion,
    ContextOperation,
    Conversation,
    Memory,
    MemoryCaptureDecision,
    MemoryTerm,
    MemoryWriteRequest,
    SettingRevision,
    SettingWriteRequest,
    UserSetting,
    VoiceSession,
    WordleGame,
    WordleGuess,
)


def _url() -> str:
    url = os.environ.get("TEST_MEMORY_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_MEMORY_POSTGRES_URL requires disposable migrated pgvector PostgreSQL")
    return url


async def _filled(sessions) -> tuple[str, str]:
    owner, chat, turn = str(uuid4()), str(uuid4()), str(uuid4())
    first, second, operation, game = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    async with sessions() as db:
        db.add(Identity(id=owner, token_hash=owner, expires_at="2030"))
        await db.commit()
        db.add_all([UserSetting(owner_id=owner), Conversation(id=chat, owner_id=owner)])
        await db.commit()
        db.add_all(
            [
                Turn(id=turn, conversation_id=chat, request_id="r1", role="user", text="I live in Cairo"),
                VoiceSession(
                    id=str(uuid4()),
                    conversation_id=chat,
                    owner_id=owner,
                    room_name=f"room-{owner}",
                    status="ended",
                    expires_at="2026-01-01T00:00:00+00:00",
                    pipeline={},
                ),
                ContextRevision(id=str(uuid4()), conversation_id=chat, revision=1, created_by=owner),
                SettingRevision(id=str(uuid4()), owner_id=owner, revision=1, settings={}),
                SettingWriteRequest(
                    id=str(uuid4()), owner_id=owner, request_key=f"s-{owner}", fingerprint="f", result={}
                ),
                UsageWindow(owner_id=owner, window_started_at=0, tokens_used=5),
                WordleGame(id=game, owner_id=owner, puzzle_date="2026-12-02"),
            ]
        )
        await db.commit()
        db.add_all(
            [
                ToolCall(id=str(uuid4()), turn_id=turn, request_id=f"tool-{owner}", name="get_current_weather"),
                ContextSnapshot(
                    id=str(uuid4()), turn_id=turn, revision=0, canonical_messages=[], manifest={}, pipeline_config={}
                ),
                TurnMetric(id=str(uuid4()), turn_id=turn),
                WordleGuess(
                    id=str(uuid4()),
                    game_id=game,
                    owner_id=owner,
                    attempt=1,
                    word="CRANE",
                    marks="-----",
                    request_id=f"g-{owner}",
                ),
                Memory(
                    id=first,
                    owner_id=owner,
                    content="I live in Cairo",
                    source_conversation_id=chat,
                    source_turn_id=turn,
                    status="superseded",
                ),
            ]
        )
        await db.commit()
        db.add_all(
            [
                Memory(
                    id=second,
                    owner_id=owner,
                    content="I live in Benghazi",
                    source_conversation_id=chat,
                    source_turn_id=turn,
                    supersedes_id=first,
                ),
                ContextOperation(
                    id=operation,
                    owner_id=owner,
                    conversation_id=chat,
                    command_type="context_exclude",
                    idempotency_key=f"op-{owner}",
                ),
                MemoryWriteRequest(
                    id=str(uuid4()),
                    owner_id=owner,
                    conversation_id=chat,
                    request_key=f"memobs:{turn}",
                    fingerprint="f",
                    state="saved",
                ),
                MemoryCaptureDecision(
                    confirmation_id=f"memobs:{turn}",
                    revision=1,
                    owner_id=owner,
                    conversation_id=chat,
                    token_hash="h",
                    decision="save",
                    outcome="saved",
                    created_at="2026-12-02",
                    expires_at="2030",
                ),
            ]
        )
        await db.commit()
        db.add_all(
            [
                MemoryTerm(memory_id=second, term="benghazi", owner_id=owner),
                ContextExclusion(
                    id=str(uuid4()), owner_id=owner, conversation_id=chat, memory_id=second, operation_id=operation
                ),
            ]
        )
        await db.commit()
    return owner, chat


async def _counts(sessions, owner: str) -> dict[str, int]:
    async with sessions() as db:
        counts = {
            model.__tablename__: await db.scalar(select(func.count()).select_from(model).where(model.owner_id == owner))
            for model in OWNED
        }
        chats = select(Conversation.id).where(Conversation.owner_id == owner)
        turns = select(Turn.id).where(Turn.conversation_id.in_(chats))
        for model in (ToolCall, ContextSnapshot, TurnMetric):
            counts[model.__tablename__] = await db.scalar(
                select(func.count()).select_from(model).where(model.turn_id.in_(turns))
            )
        counts["turns"] = await db.scalar(select(func.count()).select_from(Turn).where(Turn.conversation_id.in_(chats)))
        counts["context_revisions"] = await db.scalar(
            select(func.count()).select_from(ContextRevision).where(ContextRevision.created_by == owner)
        )
        return counts


def test_reset_deletes_every_linked_row_of_the_owner_on_postgresql():
    async def run():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            owner, _ = await _filled(sessions)
            other, _ = await _filled(sessions)
            assert all((await _counts(sessions, owner)).values())
            before = await _counts(sessions, other)

            async with sessions() as db:
                await reset_account(db, owner_id=owner)

            assert set((await _counts(sessions, owner)).values()) == {0}
            assert await _counts(sessions, other) == before
            async with sessions() as db:
                # The login and the spend window stay.
                assert await db.get(Identity, owner) is not None
                assert await db.scalar(
                    select(func.count()).select_from(UsageWindow).where(UsageWindow.owner_id == owner)
                )
        finally:
            await engine.dispose()

    asyncio.run(run())
