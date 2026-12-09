"""Health, identity, conversation and provider-catalog endpoints."""

import asyncio
import hashlib
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.dependencies import ACCOUNT_COOKIE, COOKIE
from app.domain.commands import clean_chat_title
from app.domain.contracts import MemoryMode
from app.infrastructure.database import Conversation, Identity, ToolCall, Turn, UserSetting
from app.services.account_reset import reset_account
from app.services.accounts import AccountSessionRequired, authorize_account
from app.services.authorization import owned_conversation
from app.services.conversation_delete import delete_conversation
from app.services.memory_mode import effective_memory_mode
from app.services.titles import rename_conversation
from app.services.voices import VoiceCatalog, VoiceCatalogError, VoiceProvider

READY_TIMEOUT_SECONDS = 3
NO_STORE = {"Cache-Control": "no-store"}


def register_system_routes(
    app,
    *,
    config: Settings,
    catalog: VoiceProvider,
    approved_voice_ids: frozenset[str],
    database,
    identity,
    owned,
    clock,
):
    _register_identity_routes(app, config=config, database=database, clock=clock)
    _register_conversation_routes(app, database=database, identity=identity, owned=owned)
    _register_catalog_routes(app, config=config, catalog=catalog, approved=approved_voice_ids, identity=identity)


def _register_identity_routes(app, *, config: Settings, database, clock):
    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    async def ready(db: AsyncSession = Depends(database)):
        """200 only when the database answers; an uptime monitor emails the owner on 503."""
        try:
            async with asyncio.timeout(READY_TIMEOUT_SECONDS):
                await db.execute(text("SELECT 1"))
        except Exception as failure:
            logging.getLogger("sarjy.readyz").warning("database not ready: %s", type(failure).__name__)
            return JSONResponse({"status": "database_unavailable"}, status_code=503, headers=NO_STORE)
        return JSONResponse({"status": "ok"}, headers=NO_STORE)

    @app.post("/v1/demo-session")
    async def demo(request: Request, response: Response, db: AsyncSession = Depends(database)):
        token = request.cookies.get(COOKIE, "")
        if config.account_access_enabled:
            # Compatibility initialization: echo the signed-in identity, never create one.
            try:
                user = await authorize_account(db, request.cookies.get(ACCOUNT_COOKIE, ""), clock())
            except AccountSessionRequired:
                raise HTTPException(401, detail={"code": "ACCOUNT_SESSION_REQUIRED"}) from None
            return JSONResponse({"id": user.id}, headers={"Cache-Control": "no-store"})
        existing = await db.scalar(
            select(Identity).where(Identity.token_hash == hashlib.sha256(token.encode()).hexdigest())
        )
        if existing and existing.expires_at > datetime.now(UTC).isoformat():
            return {"id": existing.id}
        token = secrets.token_urlsafe(32)
        user = Identity(
            id=str(uuid4()),
            token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=(datetime.now(UTC) + timedelta(hours=config.demo_ttl_hours)).isoformat(),
        )
        db.add(user)
        await db.commit()
        response.set_cookie(
            COOKIE,
            token,
            httponly=True,
            secure=config.cookie_secure,
            samesite="lax",
            max_age=config.demo_ttl_hours * 3600,
            path="/",
        )
        return {"id": user.id}


class MemoryModeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: MemoryMode | None


class ConversationRename(BaseModel):
    """A new chat title from the sidebar; it is trimmed to one line of at most 120 characters."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(min_length=1, max_length=500)


class AccountReset(BaseModel):
    """The typed confirmation: a bare POST must never wipe an account."""

    model_config = ConfigDict(extra="forbid")
    confirm: Literal["RESET"]


def _conversation_payload(conversation: Conversation, account_mode: str | None) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "revision": conversation.revision,
        "memory_mode": conversation.memory_mode,
        "effective_memory_mode": effective_memory_mode(conversation.memory_mode, account_mode),
    }


def _register_conversation_routes(app, *, database, identity, owned):
    @app.get("/v1/conversations")
    async def conversations(user=Depends(identity), db: AsyncSession = Depends(database)):
        rows = (
            await db.scalars(
                select(Conversation)
                .where(Conversation.owner_id == user.id, Conversation.deleted_at.is_(None))
                .order_by(Conversation.created_at.desc())
            )
        ).all()
        setting = await db.get(UserSetting, user.id)
        account_mode = setting.memory_mode if setting is not None else None
        return [_conversation_payload(conversation, account_mode) for conversation in rows]

    @app.post("/v1/conversations", status_code=201)
    async def new_conversation(user=Depends(identity), db: AsyncSession = Depends(database)):
        conversation = Conversation(id=str(uuid4()), owner_id=user.id)
        db.add(conversation)
        await db.commit()
        return {"id": conversation.id, "title": conversation.title, "revision": conversation.revision}

    @app.put("/v1/conversations/{conversation_id}/memory-mode")
    async def set_memory_mode(
        conversation_id: str,
        body: MemoryModeUpdate,
        user=Depends(identity),
        db: AsyncSession = Depends(database),
    ):
        conversation = await owned_conversation(db, user.id, conversation_id, lock=True)
        if conversation.memory_mode != body.mode:
            conversation.memory_mode = body.mode
            conversation.revision += 1
            await db.commit()
        setting = await db.get(UserSetting, user.id)
        return _conversation_payload(conversation, setting.memory_mode if setting is not None else None)

    @app.put("/v1/conversations/{conversation_id}/title")
    async def rename(
        conversation_id: str,
        body: ConversationRename,
        user=Depends(identity),
        db: AsyncSession = Depends(database),
    ):
        """Rename one of the caller's chats (#42); a live call in it keeps running."""
        title = clean_chat_title(body.title)
        if not title:
            raise HTTPException(422, detail={"code": "CHAT_TITLE_REQUIRED"})
        conversation, _ = await rename_conversation(db, owner_id=user.id, conversation_id=conversation_id, title=title)
        setting = await db.get(UserSetting, user.id)
        return _conversation_payload(conversation, setting.memory_mode if setting is not None else None)

    @app.post("/v1/account/reset", status_code=204)
    async def reset(body: AccountReset, user=Depends(identity), db: AsyncSession = Depends(database)):
        """Delete every conversation, memory, setting and game of the caller; the login stays (409 during a call)."""
        await reset_account(db, owner_id=user.id)

    @app.delete("/v1/conversations/{conversation_id}", status_code=204)
    async def delete(conversation_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        await delete_conversation(db, owner_id=user.id, conversation_id=conversation_id)

    @app.get("/v1/conversations/{conversation_id}/turns")
    async def turns(conversation_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        await owned(conversation_id, user, db)
        rows = (
            await db.scalars(
                select(Turn).where(Turn.conversation_id == conversation_id).order_by(Turn.created_at, Turn.id)
            )
        ).all()
        return [{"id": t.id, "role": t.role, "text": t.text, "status": t.status} for t in rows]

    @app.get("/v1/conversations/{conversation_id}/tool-calls")
    async def tool_calls(conversation_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        await owned(conversation_id, user, db)
        rows = (
            await db.scalars(
                select(ToolCall)
                .join(Turn)
                .where(Turn.conversation_id == conversation_id, ToolCall.state == "completed")
            )
        ).all()
        return [{"id": row.id, "turn_id": row.turn_id, "name": row.name, "result": row.result} for row in rows]


def _register_catalog_routes(app, *, config: Settings, catalog: VoiceProvider, approved: frozenset[str], identity):
    @app.get("/v1/voices", response_model=VoiceCatalog)
    async def voices(
        search: str = Query(default="", max_length=120),
        next_page_token: str | None = Query(default=None, max_length=2000),
        user=Depends(identity),
    ):
        try:
            listed = await catalog.list(search, next_page_token)
        except VoiceCatalogError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc
        # The picker offers exactly the voices a save would accept: the shared allow-list.
        return listed.model_copy(update={"voices": tuple(voice for voice in listed.voices if voice.id in approved)})
