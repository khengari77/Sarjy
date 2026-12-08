"""API composition root.

Routes live in :mod:`app.routes`; this module only wires configuration,
persistence, providers and middleware together.
"""

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings
from app.db_diagnostic import diagnostic_task
from app.dependencies import ACCOUNT_COOKIE, COOKIE, _demo_user, build_dependencies
from app.domain.context_operations import MemoryCandidate, classify
from app.domain.secrets import secret_matches
from app.infrastructure.database import Base, SessionGate
from app.infrastructure.timing import StatementTiming, current_statement_timing, install_statement_timing
from app.services.account_auth import CredentialProvider, SupabaseCredentials
from app.services.accounts import AccountSessionRequired, authorize_account
from app.services.budget import reserve_jev_request, set_global_limits
from app.services.command_classification import ClassificationStore
from app.services.context_actions import build_context_action_handlers
from app.services.context_notice import NoticeTasks, changes_context, live_rooms, send_notices
from app.services.jev_ui import JevUiClient
from app.services.latency_watch import latency_watch_loop
from app.services.memory import MemoryService, OpenAIEmbedder
from app.services.voices import DeepgramVoices, VoiceProvider, approved_voice_ids
from app.services.weather import close_weather_client
from app.services.web_search import close_search_client
from app.services.wordle import HttpWordleSource, wordle_refresh_loop

REFRESH_TASK_SHUTDOWN_TIMEOUT_SECONDS = 5
POOL_WARM_TIMEOUT_SECONDS = 3
POOL_KEEPALIVE_INTERVAL_SECONDS = 120


def _wordle_refresh_task(config: Settings, sessions, source):
    if not config.wordle_enabled or config.wordle_refresh_hour is None:
        return None
    return asyncio.create_task(
        wordle_refresh_loop(
            sessions,
            source,
            timezone=config.wordle_timezone,
            hour=config.wordle_refresh_hour,
        )
    )


def _latency_watch_task(config: Settings, sessions):
    if not config.latency_watch_enabled:
        return None
    return asyncio.create_task(latency_watch_loop(sessions))


async def _stop_refresh_task(task) -> None:
    if task is None:
        return
    task.cancel()
    try:
        await asyncio.wait_for(task, timeout=REFRESH_TASK_SHUTDOWN_TIMEOUT_SECONDS)
    except (asyncio.CancelledError, TimeoutError):
        pass
    except Exception:  # noqa: BLE001 - a failed refresh task must not block shutdown
        logging.getLogger(__name__).exception("wordle refresh task failed")


async def _shutdown(
    refresh_task,
    engine,
    classifier: JevUiClient | None = None,
    keepalive_task=None,
    livekit_clients=None,
) -> None:
    """Always dispose the engine, whatever the refresh task or the classifier did."""
    try:
        await _stop_refresh_task(refresh_task)
        await _stop_refresh_task(keepalive_task)
    finally:
        try:
            if classifier is not None:
                await classifier.aclose()
        finally:
            try:
                if livekit_clients is not None:
                    await livekit_clients.aclose()
            finally:
                try:
                    await close_weather_client()
                    await close_search_client()
                finally:
                    await engine.dispose()


def _route_path(scope) -> str:
    """Return the router-relative path, stripping any ASGI ``root_path``.

    Middleware sees ``root_path + path`` while routing matches the relative
    path. Without this adjustment a deployment mounted under ``--root-path``
    would skip both gates while the router still served ``/v1/*``.
    """
    path = scope.get("path", "")
    root_path = scope.get("root_path", "")
    if root_path and path.startswith(root_path):
        return path[len(root_path) :] or "/"
    return path


class InternalTimingMiddleware:
    """Add request and database timings to internal worker responses."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not _route_path(scope).startswith("/internal/"):
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        timing = StatementTiming()
        token = current_statement_timing.set(timing)

        async def send_with_timing(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(
                    [
                        (b"x-server-ms", str(int((time.perf_counter() - started) * 1000)).encode()),
                        (b"x-db-ms", str(int(timing.ms)).encode()),
                        (b"x-db-statements", str(timing.count).encode()),
                    ]
                )
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_timing)
        finally:
            current_statement_timing.reset(token)


ACCOUNT_PUBLIC_PATHS = {"/v1/auth/sign-up", "/v1/auth/sign-in", "/v1/auth/sign-out", "/v1/auth/oauth/exchange"}


def _account_gate(config: Settings, sessions, now):
    async def gate(request, call_next):
        # Deny by default: a route added without its own dependency is still closed.
        path = _route_path(request.scope)
        if not config.account_access_enabled or not path.startswith("/v1/") or path in ACCOUNT_PUBLIC_PATHS:
            return await call_next(request)
        try:
            async with sessions() as db:
                identity = await authorize_account(db, request.cookies.get(ACCOUNT_COOKIE, ""), now())
        except AccountSessionRequired:
            return JSONResponse({"detail": {"code": "ACCOUNT_SESSION_REQUIRED"}}, status_code=401)
        except Exception:
            return JSONResponse({"detail": {"code": "ACCOUNT_SERVICE_UNAVAILABLE"}}, status_code=503)
        # The request dependency reuses this identity instead of authorizing the account again.
        request.state._account_identity = identity
        return await call_next(request)

    return gate


def _context_notice(config: Settings, sessions, livekit_factory, tasks: NoticeTasks):
    """After an app request that can change what a prompt is built from, tell the owner's live calls (#264).

    Runs inside the account gate, so a signed-in identity is already known. The notice is sent in the background:
    the response is never delayed, and a failure only logs.
    """

    async def notice(request, call_next):
        response = await call_next(request)
        if not changes_context(request.method, _route_path(request.scope), response.status_code):
            return response
        if not (config.livekit_url and config.livekit_api_key and config.livekit_api_secret):
            return response
        identity = getattr(request.state, "_account_identity", None)
        owner_id = getattr(identity, "id", None)
        demo_token = None if config.account_access_enabled else request.cookies.get(COOKIE, "")
        tasks.start(_notify_live_calls(sessions, owner_id, demo_token, livekit_factory))
        return response

    return notice


async def _notify_live_calls(sessions, owner_id, demo_token, livekit_factory) -> None:
    try:
        async with sessions() as db:
            if owner_id is None:
                if not demo_token:
                    return
                owner_id = (await _demo_user(db, demo_token)).id
            rooms = await live_rooms(db, owner_id)
        await send_notices(rooms, livekit_factory)
    except Exception:
        logging.getLogger("sarjy.context_notice").warning("context notice skipped", exc_info=True)


def _web_service_gate(config: Settings):
    async def protect(request, call_next):
        if config.development_protected and _route_path(request.scope).startswith("/v1/"):
            supplied = request.headers.get("x-web-service-secret", "")
            if not secret_matches(supplied, config.web_service_secret):
                return JSONResponse({"detail": {"code": "WEB_AUTH_REQUIRED"}}, status_code=401)
        return await call_next(request)

    return protect


def _jev_ui_classifier(config: Settings, sessions) -> JevUiClient | None:
    """In-process classifier, or ``None`` when the flag is off or no key is set."""
    if not config.jev_commands_enabled or not config.jev_api_key.strip():
        return None

    async def reserve(_request) -> bool:
        return await reserve_jev_request(sessions, limit=config.jev_daily_requests)

    # Tones (PERSONA_ENABLED) add the tone family and question to the one request each turn already makes.
    return JevUiClient(config.jev_api_key, reserve, tones=config.persona_enabled, rounds=config.wordle_rounds)


def engine_options(url: str, *, pool_size: int = 15) -> dict:
    if url.startswith("sqlite"):
        return {}
    # The DATABASE_URL must be the session-mode pooler, whose client limit must cover the pool size plus the
    # default overflow of 10 (DB_POOL_SIZE); recycle before the pooler or the network drops an idle connection. LIFO reuse keeps
    # recently used connections hot, so idle ones are the first to age out.
    return {"pool_recycle": 240, "pool_size": pool_size, "pool_use_lifo": True}


async def _warm_pool(engine, *, log_level: int = logging.WARNING) -> None:
    """Open a few connections before the first request; best effort and bounded, never a reason to start late."""

    async def warm():
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    try:
        outcomes = await asyncio.wait_for(
            asyncio.gather(*(warm() for _ in range(3)), return_exceptions=True),
            POOL_WARM_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        logging.getLogger(__name__).log(log_level, "Database pool warm-up timed out")
        return
    if any(isinstance(outcome, Exception) for outcome in outcomes):
        logging.getLogger(__name__).log(log_level, "Database pool warm-up failed")


async def _pool_keepalive_tick(engine) -> None:
    await _warm_pool(engine, log_level=logging.DEBUG)


async def _keep_pool_warm(engine, interval: float = POOL_KEEPALIVE_INTERVAL_SECONDS) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await _pool_keepalive_tick(engine)
        except Exception:  # noqa: BLE001 - a keep-alive failure must never stop the loop
            logging.getLogger(__name__).debug("Database pool keep-alive failed", exc_info=True)


def _pool_keepalive_task(config: Settings, engine):
    if config.database_url.startswith("sqlite"):
        return None
    return asyncio.create_task(_keep_pool_warm(engine))


def create_app(
    settings: Settings | None = None,
    *,
    voice_catalog: VoiceProvider | None = None,
    embedding_adapter=None,
    clock=None,
    wordle_source=None,
    ui_classifier=None,
    credentials: CredentialProvider | None = None,
):
    config = settings or Settings()
    now = clock or (lambda: datetime.now(UTC))
    # Reject invalid configuration before allocating the engine so a failed
    # create_app never leaves a connection pool behind.
    if config.development_protected and not config.web_service_secret:
        raise ValueError("WEB_SERVICE_SECRET_REQUIRED")
    catalog = voice_catalog or DeepgramVoices()
    source = wordle_source or HttpWordleSource(config.wordle_source_url)
    engine = create_async_engine(
        config.database_url, **engine_options(config.database_url, pool_size=config.db_pool_size)
    )
    install_statement_timing(engine.sync_engine)
    if config.database_url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def foreign_keys(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    sessions = async_sessionmaker(engine, expire_on_commit=False)

    classifier = _jev_ui_classifier(config, sessions)
    livekit_clients = None
    notice_tasks = NoticeTasks()

    def livekit_client():
        from livekit import api

        return livekit_clients.get(
            lambda: api.LiveKitAPI(config.livekit_url, config.livekit_api_key, config.livekit_api_secret)
        )

    @asynccontextmanager
    async def lifespan(app):
        # Dispose on every exit path: startup failure, normal shutdown and an
        # exception raised while the application is serving requests.
        refresh_task = _wordle_refresh_task(config, sessions, source)
        keepalive_task = None
        diagnostic = None
        latency_watch = None
        try:
            # Local bootstrap only. Production uses Alembic before application startup.
            if config.database_url.startswith("sqlite"):
                async with engine.begin() as connection:
                    await connection.run_sync(Base.metadata.create_all)
                async with sessions() as db:
                    if not await db.get(SessionGate, 1):
                        db.add(SessionGate(id=1, marker=1))
                        await db.commit()
            else:
                await _warm_pool(engine)
                keepalive_task = _pool_keepalive_task(config, engine)
                diagnostic = diagnostic_task(engine)
            latency_watch = _latency_watch_task(config, sessions)
            yield
        finally:
            try:
                await _stop_refresh_task(diagnostic)
                await _stop_refresh_task(latency_watch)
                await notice_tasks.drain()
            finally:
                await _shutdown(refresh_task, engine, classifier, keepalive_task, livekit_clients)

    app = FastAPI(
        title="Sarjy API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if config.development_protected else "/docs",
        redoc_url=None if config.development_protected else "/redoc",
        openapi_url=None if config.development_protected else "/openapi.json",
    )

    # Middleware runs in reverse registration order: the web-service gate is
    # registered last and stays outermost, then the account gate,
    # with the timing middleware (registered first) innermost.
    app.add_middleware(InternalTimingMiddleware)
    # Inside the account gate, so the identity it stashes is visible here.
    app.middleware("http")(_context_notice(config, sessions, livekit_client, notice_tasks))
    app.middleware("http")(_account_gate(config, sessions, now))
    app.middleware("http")(_web_service_gate(config))

    app.state.settings = config
    set_global_limits(config.global_limits_enabled)
    app.state.ui_classifier = ui_classifier or classifier
    app.state.classification_store = ClassificationStore(tones=config.persona_enabled)
    database, identity, cleanup_user, owned = build_dependencies(sessions, settings=config, clock=now)

    from app.routes.actions import register_action_routes

    approved = approved_voice_ids(config.approved_voice_ids, config.default_voice_id, catalog)
    register_action_routes(
        app,
        database,
        identity,
        catalog,
        approved_voice_ids=approved,
    )

    embedder = embedding_adapter or OpenAIEmbedder(config.openai_api_key)
    app.state.embedder = embedder

    async def semantic_search(db, *, owner_id, conversation_id, query, limit):
        try:
            rows = await MemoryService(db, embedder).search_memories(owner_id, conversation_id, query, limit)
        except ValueError as exc:
            raise HTTPException(
                429 if str(exc) == "DAILY_BUDGET_EXHAUSTED" else 422, detail={"code": str(exc)}
            ) from exc
        return tuple(
            MemoryCandidate(
                id=row.id,
                content=row.content,
                source_turn_id=row.source_turn_id,
                score=1.0 - (row.distance or 0.0),
                kind=classify(row.content),
            )
            for row in rows
        )

    app.state.action_handlers.update(
        build_context_action_handlers(
            secret=config.context_proposal_secret or config.agent_service_secret, search=semantic_search
        )
    )

    from app.routes.memory import (
        changes_router,
        memory_proposal_card_router,
        memory_router,
    )
    from app.routes.onboarding import onboarding_router
    from app.routes.tones import tones_router
    from app.routes.usage import usage_router

    app.include_router(memory_router(database, identity, embedder))
    app.include_router(
        memory_proposal_card_router(
            database,
            identity,
            embedder,
            secret=config.context_proposal_secret or config.agent_service_secret,
        )
    )
    app.include_router(changes_router(database, identity))
    app.include_router(usage_router(database, identity, config=config))
    app.include_router(tones_router(identity, config=config))
    app.include_router(onboarding_router(database, identity))

    from app.routes.context import register_context_routes
    from app.routes.lessons import register_lesson_routes
    from app.routes.system import register_system_routes
    from app.routes.voice import LiveKitClients, register_voice_routes
    from app.routes.wordle import register_wordle_routes
    from app.routes.worker import register_worker_routes

    livekit_clients = LiveKitClients()
    register_system_routes(
        app,
        config=config,
        catalog=catalog,
        approved_voice_ids=approved,
        database=database,
        identity=identity,
        owned=owned,
        clock=now,
    )
    register_voice_routes(
        app,
        config=config,
        catalog=catalog,
        approved_voice_ids=approved,
        database=database,
        identity=identity,
        cleanup_identity=cleanup_user,
        owned=owned,
        livekit_clients=livekit_clients,
    )
    register_worker_routes(
        app,
        config=config,
        database=database,
        sessions=sessions,
        embedder=embedder,
        catalog=catalog,
        approved_voice_ids=approved,
        wordle_source=source,
    )
    register_context_routes(app, database=database, identity=identity, lessons=config.lessons_enabled)
    register_lesson_routes(app, config=config, database=database, identity=identity)
    register_wordle_routes(app, config=config, database=database, identity=identity, source=source)
    if config.account_access_enabled:
        from app.routes.accounts import register_account_routes

        register_account_routes(
            app,
            config=config,
            database=database,
            clock=now,
            credentials=credentials or SupabaseCredentials(config.supabase_url, config.supabase_publishable_key),
        )

    return app
