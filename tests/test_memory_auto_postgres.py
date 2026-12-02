"""Automatic memory saves on PostgreSQL, the way the background observer makes them.

SQLite ignores VARCHAR lengths, so the observer's 43-character ``memobs:`` key passed every SQLite test while
PostgreSQL rejected it: no observer save completed in production from 30 Nov to 2 Dec, and each failure left its
request "claimed" for good. These run against migrated pgvector PostgreSQL (CI's own step; a skip fails it).
"""

import asyncio
import os
from uuid import uuid4

import pytest
from app.domain.contracts import SCOPE_CONVERSATION, SCOPE_GLOBAL
from app.infrastructure.database import Conversation, Identity, Memory, MemoryWriteRequest, Turn, UserSetting
from app.services import memory_capture
from app.services.memory_save import save_without_asking
from app.services.memory_tools import memory_propose_tool
from app.services.temporary_memory import write_temporary_fact
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_memory import FakeEmbedder

SECRET = "auto-secret"


def _url() -> str:
    url = os.environ.get("TEST_MEMORY_POSTGRES_URL")
    if not url:
        pytest.skip("TEST_MEMORY_POSTGRES_URL requires disposable migrated pgvector PostgreSQL")
    return url


async def _chat(sessions, said: str) -> tuple[str, str, str]:
    owner, chat, turn = str(uuid4()), str(uuid4()), str(uuid4())
    async with sessions() as db:
        db.add(Identity(id=owner, token_hash=owner, expires_at="2030"))
        await db.commit()
        db.add_all([UserSetting(owner_id=owner, memory_mode="auto"), Conversation(id=chat, owner_id=owner)])
        await db.commit()
        db.add(Turn(id=turn, conversation_id=chat, request_id="said", role="user", text=said))
        await db.commit()
    return owner, chat, turn


async def _observer_save(sessions, owner: str, chat: str, turn: str, fact: str) -> dict:
    """What ``memory_observer._write`` does for a SAVE plan, under the observer's own key."""
    key = f"memobs:{turn}"
    async with sessions() as db:
        proposed = await memory_propose_tool(
            db,
            owner_id=owner,
            conversation_id=chat,
            turn_id=turn,
            fact=fact,
            secret=SECRET,
            confirmation_id=key,
            retire_pending=False,
        )
        assert proposed["status"] == "proposed"
        return await save_without_asking(
            db, FakeEmbedder(), proposed, owner_id=owner, conversation_id=chat, secret=SECRET, idempotency_key=key
        )


async def _state(sessions, owner: str):
    async with sessions() as db:
        requests = dict(
            (
                await db.execute(
                    select(MemoryWriteRequest.request_key, MemoryWriteRequest.state).where(
                        MemoryWriteRequest.owner_id == owner
                    )
                )
            ).all()
        )
        memories = (
            await db.execute(select(Memory.scope, Memory.status, Memory.content).where(Memory.owner_id == owner))
        ).all()
    return requests, memories


def test_the_observer_saves_a_fact_the_temporary_producer_already_wrote():
    async def run():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            owner, chat, turn = await _chat(sessions, "I like espresso with milk")
            written = await write_temporary_fact(
                sessions,
                owner_id=owner,
                conversation_id=chat,
                turn_id=turn,
                text="I like espresso with milk",
                subject=None,
            )
            assert written.memory is not None

            saved = await _observer_save(sessions, owner, chat, turn, "I like espresso with milk")

            assert saved["status"] == "saved", saved
            assert saved["change"]["label"].startswith("Remembered:")
            requests, memories = await _state(sessions, owner)
            assert requests[f"memobs:{turn}"] == "saved"
            # The temporary row was promoted in place: one active permanent fact, no temporary copy left active.
            assert [(scope, status) for scope, status, _ in memories if status == "active"] == [
                (SCOPE_GLOBAL, "active")
            ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_automatic_mode_saves_health_money_and_other_peoples_facts_without_asking():
    async def run():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            for fact in ("My sister has diabetes", "My salary is paid on the 25th", "My brother lives in Cairo"):
                owner, chat, turn = await _chat(sessions, fact)
                saved = await _observer_save(sessions, owner, chat, turn, fact)
                assert saved["status"] == "saved", (fact, saved)
                _, memories = await _state(sessions, owner)
                assert [(scope, content) for scope, status, content in memories if status == "active"] == [
                    (SCOPE_GLOBAL, fact)
                ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_database_error_after_the_claim_releases_the_request(monkeypatch):
    async def run():
        engine = create_async_engine(_url())
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            owner, chat, turn = await _chat(sessions, "I like green tea")

            async def failing(db, *args, **kwargs):
                await db.execute(text("SELECT 1 / 0"))  # aborts the PostgreSQL transaction

            monkeypatch.setattr(memory_capture, "_apply_consent_decision", failing)
            # The error still reaches the caller (the observer logs it and moves on).
            with pytest.raises(DBAPIError):
                await _observer_save(sessions, owner, chat, turn, "I like green tea")

            requests, memories = await _state(sessions, owner)
            # Released for a retry, not stuck "claimed"; nothing was written.
            assert requests[f"memobs:{turn}"] == "proposed"
            assert [row for row in memories if row[0] == SCOPE_GLOBAL] == []
            assert all(scope == SCOPE_CONVERSATION for scope, _, _ in memories)
        finally:
            await engine.dispose()

    asyncio.run(run())
