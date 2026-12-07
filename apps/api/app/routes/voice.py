"""Voice-session admission, dispatch and cleanup endpoints."""

import asyncio
import contextlib
import json
import time
import weakref
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import uuid4

from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.contracts import TIER_CAPS, ResponsePreference, resolve_response_policy
from app.domain.intro import intro_for
from app.domain.pipeline import PipelineConfig, validate_pipeline
from app.domain.sessions import admission_error, call_is_live
from app.domain.voices import VOICE_ID_PATTERN
from app.infrastructure.database import SessionGate, UserSetting, VoiceSession
from app.infrastructure.timing import timing_logger
from app.services.actions import clear_saved_voice
from app.services.intro import mark_intro_seen
from app.services.lesson_reviews import PIPELINE_KEY as REVIEW_PIPELINE_KEY
from app.services.lesson_reviews import due_review
from app.services.pipeline_settings import configured_keys, default_llm, default_tts
from app.services.session_cleanup import cleanup_room
from app.services.voices import (
    VoiceCatalogError,
    VoiceProvider,
    require_approved,
    resolve_voice,
    saved_voice_outcome,
)

logger = timing_logger("sarjy.voice")


class LiveKitClients:
    """One LiveKit control-plane client per event loop, reused across dispatches.

    ``api.LiveKitAPI`` owns an ``aiohttp`` session, which is bound to the loop
    that created it. Production serves every request on one loop, so a single
    client keeps the TLS connection warm; test clients that run the app on a
    fresh loop keep their own client instead of reusing one from a dead loop.
    """

    def __init__(self) -> None:
        self._clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    def get(self, factory):
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None:
            client = factory()
            self._clients[loop] = client
        return client

    async def aclose(self) -> None:
        client = self._clients.pop(asyncio.get_running_loop(), None)
        close = getattr(client, "aclose", None)
        if close is not None:
            await close()


def _log_session_created(fields: dict[str, int]) -> None:
    # Timing must never affect the response, whatever a logging handler does.
    with contextlib.suppress(Exception):
        logger.info("voice_session_created %s", json.dumps(fields, sort_keys=True, separators=(",", ":")))


class StartVoice(BaseModel):
    conversation_id: str
    language: Literal["ar", "en"] = "en"
    voice_id: str | None = Field(default=None, min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    response_tier: int | None = Field(default=None, ge=1, le=len(TIER_CAPS))
    response_preference: ResponsePreference = ResponsePreference.AUTOMATIC
    intro_delivery: Literal["worker", "browser"] = "worker"


async def _admission_rejection(db: AsyncSession, user, now: datetime, *, max_calls: int) -> str | None:
    # The caller writes the serialization marker in this same transaction before the scan.
    await db.execute(
        update(VoiceSession)
        .where(VoiceSession.expires_at <= now.isoformat(), VoiceSession.status.in_(["starting", "active"]))
        .values(status="ended")
    )
    active = (await db.scalars(select(VoiceSession).where(VoiceSession.status.in_(["starting", "active"])))).all()
    return admission_error(tuple(v.owner_id for v in active), user.id, max_calls=max_calls)


def _voice_error(exc: VoiceCatalogError, source: str | None) -> HTTPException:
    code = "VOICE_DEFAULT_UNAVAILABLE" if source == "default" and exc.code == "VOICE_UNAVAILABLE" else exc.code
    return HTTPException(exc.status, detail={"code": code})


async def _resolve_call_voice(
    config: Settings, catalog: VoiceProvider, approved: frozenset[str], requested: str | None, saved: str | None
):
    """Resolve, approve and catalog-check the call voice.

    A saved voice that the catalog calls unusable (or a transient catalog failure)
    falls back to the configured default for this call. Only a definitive
    ``removed`` outcome clears the stored preference; a ``transient`` failure
    must never delete user state.
    """
    source: str | None = None
    try:
        voice_id, source = resolve_voice(requested, saved, config.default_voice_id)
        require_approved(voice_id, approved)
        return await catalog.require(voice_id), source, None
    except VoiceCatalogError as exc:
        if source != "saved" or not config.default_voice_id:
            raise _voice_error(exc, source) from exc
        outcome = saved_voice_outcome(exc.code)
    try:
        require_approved(config.default_voice_id, approved)
        return await catalog.require(config.default_voice_id), "default", outcome
    except VoiceCatalogError as fallback:
        raise _voice_error(fallback, "default") from fallback


def _plan_intro(body: StartVoice, *, seen: bool, tts_provider: str, voice_id: str):
    """Stored pipeline keys and the browser response fields for a delivered greeting."""
    if body.intro_delivery != "browser":
        return {}, {}
    intro = intro_for(body.language, seen=seen, tts_provider=tts_provider)
    if intro is None or VOICE_ID_PATTERN.fullmatch(voice_id) is None:
        return {}, {"intro": None}
    return (
        {"intro_delivery": "browser", "intro_kind": intro["kind"]},
        {"intro": {**intro, "asset": f"{voice_id}/{intro['kind']}.mp3"}},
    )


async def _plan_greeting(
    db: AsyncSession, config: Settings, body: StartVoice, *, owner_id: str, seen: bool, tts_provider: str, voice_id: str
):
    """Like ``_plan_intro``, but a returning user with a due lesson point (LESSONS_ENABLED) is greeted with its
    question. The browser's greeting clips are fixed recordings, so the worker speaks that one and the browser none."""
    review = await due_review(db, owner_id) if config.lessons_enabled and seen else None
    if review is None:
        return _plan_intro(body, seen=seen, tts_provider=tts_provider, voice_id=voice_id)
    return {REVIEW_PIPELINE_KEY: review.as_json()}, ({"intro": None} if body.intro_delivery == "browser" else {})


def _browser_intro_is_complete(voice: VoiceSession) -> bool:
    """The full browser greeting may be marked seen only for a live, bootstrapped call."""
    pipeline = voice.pipeline
    return (
        call_is_live(voice.status, voice.expires_at, datetime.now(UTC).isoformat())
        and pipeline.get("intro_delivery") == "browser"
        and pipeline.get("intro_kind") == "full"
        and pipeline.get("bootstrapped") is True
    )


class ConnectHint(BaseModel):
    """What the browser needs to time the greeting on a slow network (ADAPTIVE_GREETING_ENABLED)."""

    enabled: bool
    # The LiveKit URL, which every call's session response carries anyway; only sent while the switch is on.
    livekit_url: str | None = None


# Browser call-start timings (milliseconds since the hold started); a bounded, known set so the log line stays small.
START_TIMING_FIELDS = (
    "session_response_ms",
    "room_joined_ms",
    "agent_ready_ms",
    "greeting_started_ms",
    "greeting_ended_ms",
    "estimate_ms",
    "probe_rtt_ms",
)


class StartTiming(BaseModel):
    """One call's browser start timings, for tuning the adaptive greeting. Logged, never stored."""

    timings: dict[Literal[START_TIMING_FIELDS], int] = Field(max_length=len(START_TIMING_FIELDS))
    greeting_kind: Literal["full", "short", "none"] = "none"
    source: Literal["history", "probe", "fixed"] = "fixed"


def _register_greeting_timing_routes(app, *, config: Settings, database, identity):
    @app.get("/v1/voice/connect-hint", response_model=ConnectHint)
    async def connect_hint(user=Depends(identity)):
        """Whether to time the greeting adaptively, and where the rooms live for the browser's probe."""
        if not config.adaptive_greeting_enabled or not config.livekit_url:
            return {"enabled": False}
        return {"enabled": True, "livekit_url": config.livekit_url}

    @app.post("/v1/voice/sessions/{session_id}/start-timing", status_code=204)
    async def start_timing(
        session_id: str, body: StartTiming, user=Depends(identity), db: AsyncSession = Depends(database)
    ):
        """The browser's start timings for one of the user's calls, as one log line (another user's session: 404)."""
        voice = await db.get(VoiceSession, session_id)
        if not voice or voice.owner_id != user.id:
            raise HTTPException(404)
        fields = {
            "session_id": session_id,
            "greeting_kind": body.greeting_kind,
            "source": body.source,
            **{name: max(0, min(value, 600_000)) for name, value in body.timings.items()},
        }
        with contextlib.suppress(Exception):
            logger.info("voice_start_timing %s", json.dumps(fields, sort_keys=True, separators=(",", ":")))
        return None


def _register_intro_complete_route(app, *, database, identity):
    @app.post("/v1/voice/sessions/{session_id}/intro-complete", status_code=204)
    async def intro_complete(session_id: str, user=Depends(identity), db: AsyncSession = Depends(database)):
        """Browser confirmation that the full introduction played. Idempotent."""
        voice = await db.get(VoiceSession, session_id)
        if not voice or voice.owner_id != user.id:
            raise HTTPException(404)
        if _browser_intro_is_complete(voice):
            await mark_intro_seen(db, voice.owner_id)
        return None


def register_voice_routes(
    app,
    *,
    config: Settings,
    catalog: VoiceProvider,
    approved_voice_ids: frozenset[str],
    database,
    identity,
    cleanup_identity,
    owned,
    livekit_clients=None,
):
    livekit_clients = livekit_clients or LiveKitClients()

    @app.post("/v1/voice/sessions", status_code=201)
    async def start_voice(body: StartVoice, user=Depends(identity), db: AsyncSession = Depends(database)):
        started = time.perf_counter()
        await owned(body.conversation_id, user, db)
        if body.language != "en":
            # Aura-2 has no Arabic; never fall back to an English voice silently.
            raise HTTPException(422, detail={"code": "TTS_LANGUAGE_UNSUPPORTED"})
        required = ["livekit_url", "livekit_api_key", "livekit_api_secret", "agent_service_secret"]
        missing = [name.upper() for name in required if not getattr(config, name)]
        policy = resolve_response_policy(body.response_preference, body.response_tier)
        pipeline = PipelineConfig(
            stt={"provider": "deepgram_direct", "model": "nova-3", "language": body.language},
            llm={"provider": default_llm(config)[0], "model": default_llm(config)[1], "language": body.language},
            tts={
                "provider": default_tts()[0],
                "model": default_tts()[1],
                "voice_id": body.voice_id,
                "language": body.language,
            },
            response_tier=policy.tier,
            response_preference=policy.preference,
        )
        errors = validate_pipeline(pipeline, configured_keys(config))
        configuration_errors = [error for error in errors if error["code"] != "VOICE_REQUIRED"]
        if missing or configuration_errors:
            raise HTTPException(
                503, detail={"code": "PIPELINE_NOT_CONFIGURED", "missing": missing, "errors": configuration_errors}
            )
        settings_row = await db.get(UserSetting, user.id)
        saved_voice_id = settings_row.approved_voice_id if settings_row else None
        selected_voice, voice_source, saved_voice_unavailable = await _resolve_call_voice(
            config, catalog, approved_voice_ids, body.voice_id, saved_voice_id
        )
        voice_id = selected_voice.id
        # Aura-2 speaks English only (non-English requests were rejected above), so a configured default
        # language of "ar" must never reach the stored pipeline: the worker would refuse to build the voice.
        voice_language = "en"
        pipeline = pipeline.model_copy(
            update={"tts": pipeline.tts.model_copy(update={"voice_id": voice_id, "language": voice_language})}
        )
        # Serialize reservations across API processes on both SQLite and PostgreSQL.
        await db.execute(update(SessionGate).where(SessionGate.id == 1).values(marker=1))
        if saved_voice_unavailable == "removed":
            await clear_saved_voice(db, user.id)
        now = datetime.now(UTC)
        rejection = await _admission_rejection(db, user, now, max_calls=config.max_concurrent_calls)
        pre_commit_ms = round((time.perf_counter() - started) * 1000)
        if rejection:
            raise HTTPException(429, detail={"code": rejection})
        stored_pipeline = pipeline.model_dump()
        intro_extra, intro_response = await _plan_greeting(
            db,
            config,
            body,
            owner_id=user.id,
            seen=settings_row is not None and settings_row.intro_seen_at is not None,
            tts_provider=pipeline.tts.provider,
            voice_id=voice_id,
        )
        stored_pipeline.update(intro_extra)
        voice = VoiceSession(
            id=str(uuid4()),
            owner_id=user.id,
            conversation_id=body.conversation_id,
            room_name="sarjy-" + str(uuid4()),
            status="starting",
            expires_at=(now + timedelta(minutes=config.call_max_minutes)).isoformat(),
            pipeline=stored_pipeline,
        )
        db.add(voice)
        commit_started = time.perf_counter()
        await db.commit()
        commit_ms = round((time.perf_counter() - commit_started) * 1000)
        log_fields = {"pre_commit_ms": pre_commit_ms, "commit_ms": commit_ms}
        from livekit import api

        try:
            dispatch_started = time.perf_counter()
            lk = livekit_clients.get(
                lambda: api.LiveKitAPI(config.livekit_url, config.livekit_api_key, config.livekit_api_secret)
            )
            await lk.agent_dispatch.create_dispatch(
                api.CreateAgentDispatchRequest(
                    agent_name=config.livekit_agent_name,
                    room=voice.room_name,
                    metadata=json.dumps({"session_id": voice.id}),
                )
            )
            dispatch_epoch_ms = int(time.time() * 1000)
            dispatch_ms = round((time.perf_counter() - dispatch_started) * 1000)
            token = (
                api.AccessToken(config.livekit_api_key, config.livekit_api_secret)
                .with_identity(user.id)
                .with_ttl(timedelta(minutes=config.call_max_minutes))
                .with_grants(
                    api.VideoGrants(
                        room_join=True,
                        room=voice.room_name,
                        can_publish=True,
                        can_subscribe=True,
                        can_publish_data=True,
                    )
                )
                .to_jwt()
            )
        except Exception:
            await db.execute(update(VoiceSession).where(VoiceSession.id == voice.id).values(status="failed"))
            await db.commit()
            await db.refresh(voice)
            try:
                await cleanup_room(db, voice, config)
            except ValueError:
                await db.rollback()
            raise HTTPException(503, detail={"code": "VOICE_DISPATCH_FAILED"}) from None
        _log_session_created(
            {
                **log_fields,
                "server_ms": round((time.perf_counter() - started) * 1000),
                "dispatch_ms": dispatch_ms,
                "dispatch_epoch_ms": dispatch_epoch_ms,
            }
        )
        return {
            "id": voice.id,
            "url": config.livekit_url,
            "token": token,
            "expires_at": voice.expires_at,
            "voice": selected_voice.model_dump(),
            "voice_language": voice_language,
            "voice_source": voice_source,
            "saved_voice_unavailable": saved_voice_unavailable,
            **intro_response,
        }

    @app.post("/v1/voice/sessions/{session_id}/end")
    async def end_voice(session_id: str, user=Depends(cleanup_identity), db: AsyncSession = Depends(database)):
        voice = await db.get(VoiceSession, session_id)
        if not voice or voice.owner_id != user.id:
            raise HTTPException(404)
        if voice.status in {"starting", "active"}:
            await db.execute(
                update(VoiceSession)
                .where(VoiceSession.id == voice.id, VoiceSession.status.in_(["starting", "active"]))
                .values(status="ended", expires_at=datetime.now(UTC).isoformat())
            )
            await db.commit()
            await db.refresh(voice)
        try:
            outcome = await cleanup_room(db, voice, config)
        except ValueError as exc:
            raise HTTPException(503, detail={"code": str(exc), "cleanup": "pending"}) from exc
        return {"status": voice.status, "cleanup": outcome}

    _register_intro_complete_route(app, database=database, identity=identity)
    _register_greeting_timing_routes(app, config=config, database=database, identity=identity)
