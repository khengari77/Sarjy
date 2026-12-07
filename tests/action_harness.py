"""Drive a finalized utterance through the worker's real path: a stored voice turn, then /internal/agent/command.

The old public ``POST /v1/actions`` transcript adapter was removed (dead-code round 3, 3 Dec): nothing but tests called
it. These helpers keep the same tests on the path the voice worker actually uses, and hand back the old
``{"handled": ..., "result": ...}`` shape so each test's assertions stay as they were.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse


class Reply:
    """What the removed adapter answered: ``handled`` false for ordinary conversation, else the command result."""

    def __init__(self, status_code: int, body: dict):
        self.status_code = status_code
        self._body = body
        self.text = str(body)

    def json(self) -> dict:
        return self._body


def _database_file(client) -> str:
    url = client.app.state.settings.database_url
    return urlparse(url.replace("sqlite+aiosqlite:///", "file:///")).path


def session_headers(client, conversation_id: str) -> dict[str, str]:
    """An active voice session for this chat (one per chat), and the worker headers that reach it."""
    session_id = f"session-{conversation_id}"
    with closing(sqlite3.connect(_database_file(client))) as db, db:
        exists = db.execute("SELECT 1 FROM voice_sessions WHERE id=?", (session_id,)).fetchone()
        if exists is None:
            owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0]
            db.execute(
                "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    session_id,
                    conversation_id,
                    owner,
                    f"room-{conversation_id}",
                    "active",
                    (datetime.now(UTC) + timedelta(minutes=30)).isoformat(),
                    "{}",
                ),
            )
    return {
        "x-agent-secret": client.app.state.settings.agent_service_secret,
        "x-session-id": session_id,
        "x-room-name": f"room-{conversation_id}",
    }


def say(client, conversation_id: str, text: str, *, request: str) -> Reply:
    """One finalized utterance: ``turn/start`` stores it (a repeated ``request`` replays), then ``/command`` runs it."""
    headers = session_headers(client, conversation_id)
    started = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request, "text": text})
    if started.status_code != 200:
        return Reply(started.status_code, started.json())
    turn_id = started.json()["turn_id"]
    response = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn_id})
    if response.status_code != 200:
        return Reply(response.status_code, response.json())
    command = response.json()["command"]
    return Reply(200, {"handled": False} if command is None else {"handled": True, "result": command})


def dispatch(client, conversation_id: str, action: dict, *, request: str = "r1", revision: int = 0, handlers=None):
    """Run one typed action through the conversation dispatcher, as the removed UI branch of ``/v1/actions`` did.

    The dispatcher (idempotency, preparation leases, revision guard) is still the seam every voice command uses, so
    its tests drive it directly. Answers like the old route: ``{"handled": True, "result": ...}``, or the HTTP error.
    """
    import asyncio

    from app.domain.contracts import parse_action
    from app.services.actions import dispatch_action
    from fastapi import HTTPException
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    with closing(sqlite3.connect(_database_file(client))) as db:
        owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0]

    async def run():
        engine = create_async_engine(client.app.state.settings.database_url)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                return await dispatch_action(
                    db,
                    owner_id=owner,
                    conversation_id=conversation_id,
                    request_id=request,
                    expected_revision=revision,
                    action=parse_action(action),
                    handlers=client.app.state.action_handlers if handlers is None else handlers,
                )
        finally:
            await engine.dispose()

    try:
        return Reply(200, {"handled": True, "result": asyncio.run(run())})
    except HTTPException as exc:
        return Reply(exc.status_code, {"detail": exc.detail})


def exclude(client, conversation_id: str, memory_ids: list[str], *, operation: str = "exclude-1") -> None:
    """Leave an applied conversation exclusion of these memories, as the removed confirm route used to.

    Nothing creates exclusions any more (forgetting hides the memory), but rows written before still filter context
    and can be restored, so readers are tested against stored rows.
    """
    with closing(sqlite3.connect(_database_file(client))) as db, db:
        owner, revision = db.execute(
            "SELECT owner_id, revision FROM conversations WHERE id=?", (conversation_id,)
        ).fetchone()
        db.execute(
            "INSERT INTO context_operations (id,owner_id,conversation_id,command_type,payload,revision_before,"
            "revision_after,idempotency_key,outcome,created_at) VALUES (?,?,?,'exclude','{}',?,?,?,'applied',?)",
            (
                operation,
                owner,
                conversation_id,
                revision,
                revision + 1,
                f"idem-{operation}",
                datetime.now(UTC).isoformat(),
            ),
        )
        for memory_id in memory_ids:
            db.execute(
                "INSERT INTO context_exclusions (id,owner_id,conversation_id,memory_id,operation_id,scope,active,"
                "created_at) VALUES (?,?,?,?,?,'conversation',1,?)",
                (
                    f"{operation}-{memory_id}",
                    owner,
                    conversation_id,
                    memory_id,
                    operation,
                    datetime.now(UTC).isoformat(),
                ),
            )
        db.execute("UPDATE conversations SET revision=? WHERE id=?", (revision + 1, conversation_id))


def _memory_call(client, operation):
    """Run one ``MemoryService`` write the way the removed browser routes did, with the app's own embedder."""
    import asyncio

    from app.services.memory import MemoryService
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    async def run():
        engine = create_async_engine(client.app.state.settings.database_url)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                return await operation(MemoryService(db, client.app.state.embedder))
        finally:
            await engine.dispose()

    try:
        return asyncio.run(run())
    except ValueError as exc:
        return Reply(429 if str(exc) == "DAILY_BUDGET_EXHAUSTED" else 422, {"detail": {"code": str(exc)}})


def _memory_reply(status: int, result) -> Reply:
    if isinstance(result, Reply):
        return result
    from fastapi.encoders import jsonable_encoder

    return Reply(status, jsonable_encoder(result))


def create_memory(client, conversation_id: str, content: str, key: str, *, source_turn_id: str | None = None) -> Reply:
    """Save a permanent fact through ``MemoryService.create_memory`` (what spoken saves call), as the chat's owner."""
    from fastapi import HTTPException

    with closing(sqlite3.connect(_database_file(client))) as db:
        owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0]
    try:
        result = _memory_call(
            client, lambda service: service.create_memory(owner, conversation_id, source_turn_id, content, key)
        )
    except HTTPException as exc:
        return Reply(exc.status_code, {"detail": exc.detail})
    return _memory_reply(201, result)


def correct_memory(
    client, memory_id: str, content: str, *, expected_version: int, key: str, source_turn_id: str | None = None
) -> Reply:
    """Correct a fact through ``MemoryService.correct_memory`` (what spoken replacements call), as its owner."""
    from fastapi import HTTPException

    with closing(sqlite3.connect(_database_file(client))) as db:
        owner = db.execute("SELECT owner_id FROM memories WHERE id=?", (memory_id,)).fetchone()[0]
    try:
        result = _memory_call(
            client,
            lambda service: service.correct_memory(
                owner, memory_id, expected_version, content, key, source_turn_id=source_turn_id
            ),
        )
    except HTTPException as exc:
        return Reply(exc.status_code, {"detail": exc.detail})
    return _memory_reply(200, result)


def auto_commit(client, headers: dict[str, str], token: str) -> Reply:
    """Commit a proposal without a spoken question through ``auto_commit_memory``, as the removed auto route did.

    The voice worker never called ``POST /internal/agent/memory/auto``; automatic saves reach the same service from
    the propose tool and ``memory/save``. Memory off still refuses (409 ``MEMORY_OFF``) before the service runs.
    """
    import asyncio

    from app.services.memory import MemoryService
    from app.services.memory_auto import auto_commit_memory
    from app.services.memory_capture import MemoryCaptureError
    from app.services.memory_mode import load_effective_memory_mode
    from fastapi.encoders import jsonable_encoder
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    with closing(sqlite3.connect(_database_file(client))) as db:
        conversation_id, owner = db.execute(
            "SELECT conversation_id, owner_id FROM voice_sessions WHERE id=?", (headers["x-session-id"],)
        ).fetchone()
    config = client.app.state.settings

    async def run():
        engine = create_async_engine(config.database_url)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                mode = await load_effective_memory_mode(db, conversation_id)
                if mode == "off":
                    return Reply(409, {"detail": {"code": "MEMORY_OFF"}})
                result = await auto_commit_memory(
                    db,
                    MemoryService(db, client.app.state.embedder),
                    token=token,
                    owner_id=owner,
                    conversation_id=conversation_id,
                    secret=config.context_proposal_secret or config.agent_service_secret,
                    mode=mode,
                )
                return Reply(200, jsonable_encoder(result))
        finally:
            await engine.dispose()

    try:
        return asyncio.run(run())
    except MemoryCaptureError as exc:
        return Reply(exc.status, {"detail": {"code": exc.code, **exc.details}})
    except ValueError as exc:
        return Reply(429 if str(exc) == "DAILY_BUDGET_EXHAUSTED" else 422, {"detail": {"code": str(exc)}})
