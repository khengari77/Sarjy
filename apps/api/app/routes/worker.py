"""Worker-only endpoints for bootstrap, turns, weather and budget reservations."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import uuid4

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from sqlalchemy import and_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.domain.app_state import client_state, render_app_state, state_json
from app.domain.budget import budget_day, deepseek_cost_micro_usd
from app.domain.commands import CommandResult, is_app_command, parse_exact_command
from app.domain.context import ContextCandidate, compile_turn_context, validate_assembly
from app.domain.contracts import (
    MemoryRecord,
    MemorySource,
    ModelRequest,
    SetMemoryMode,
    UserSettings,
    resolve_response_policy,
)
from app.domain.intro import intro_for
from app.domain.lesson_reviews import review_block, review_greeting
from app.domain.memory_policy import (
    Decision,
    Sensitivity,
    classify_sensitivity,
    plan_for_proposal,
)
from app.domain.persona import automatic_memory_rule
from app.domain.policy import normalize_pipeline, pipeline_instructions, pipeline_language
from app.domain.secrets import secret_matches
from app.domain.sessions import call_is_live
from app.domain.tool_operations import ToolOperationState, terminal_state
from app.domain.ui_routing import answered_family
from app.domain.usage import sarjy_tokens
from app.domain.weather_permissions import LOCATION_EXCLUDED, decide_weather_request, weather_error_body
from app.infrastructure.database import (
    Conversation,
    DevelopmentBudget,
    Lesson,
    Memory,
    Turn,
    TurnMetric,
    UsageWindow,
    UserSetting,
    VoiceSession,
)
from app.infrastructure.upsert import insert_ignore
from app.routes.lessons import register_lesson_tool_route
from app.routes.web_search_tool import WEB_MEMORY_NOTE, register_web_search_route, turn_searched_web
from app.routes.wordle_tools import register_wordle_latest_route, register_wordle_tool_routes
from app.services.app_state import server_app_state
from app.services.budget import record_spend, spent_out
from app.services.budget import reserve as reserve_development_budget
from app.services.command_classification import StoredClassifier, classification_key
from app.services.commands import command_request_id, handle_finalized_utterance
from app.services.context_assembly import location_evidence, read_context_inputs
from app.services.intro import mark_intro_seen
from app.services.lesson_reviews import CLAIMED_KEY as REVIEW_CLAIMED_KEY
from app.services.lesson_reviews import SNAPSHOT_KEY as REVIEW_SNAPSHOT_KEY
from app.services.lesson_reviews import call_review, grade_review, turn_in_review, unclaimed_review
from app.services.lessons import SNAPSHOT_KEY as LESSON_SNAPSHOT_KEY
from app.services.lessons import active_lesson_id, lesson_text, track_lesson_turn, turn_in_lesson
from app.services.memory import MemoryService
from app.services.memory_capture import (
    MemoryCaptureError,
    confirm_memory,
    load_proposal,
    proposal_summary,
    propose_memory,
    record_proposal,
)
from app.services.memory_mode import effective_memory_mode, load_effective_memory_mode
from app.services.memory_observer import AUTOMATIC_MEMORY_SNAPSHOT_KEY, run_memory_observer, turn_in_wordle
from app.services.memory_producer import run_temporary_memory_producer
from app.services.memory_save import (
    MEMORY_OFF_NOTE,
    SAVING_LINE,
    SAVING_NOTE,
    auto_save_blocked,
    finish_background_save,
    save_without_asking,
)
from app.services.memory_scope import visible_in
from app.services.memory_tools import (
    memory_forget_tool,
    memory_propose_tool,
    memory_recall_tool,
)
from app.services.titles import generate_conversation_title
from app.services.tool_operations import (
    ToolOperationError,
    claim_tool_operation,
    complete_tool_operation,
    fail_tool_operation,
    unknown_tool_operation,
)
from app.services.usage import charge as usage_charge
from app.services.usage import refusal as usage_refusal
from app.services.weather import WeatherError, get_current_weather


class BudgetReservation(BaseModel):
    provider: Literal["openai", "deepgram_tts", "deepseek"]
    characters: int = Field(default=0, ge=0, le=500)


class AgentInput(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)
    text: str = Field(min_length=1, max_length=12000)
    # Whether the Wordle popup is open, reported by the worker; None (an older worker) keeps the full Wordle rules.
    # A retried turn/start replays the first attempt's snapshot, so its rules keep that attempt's popup state.
    wordle_open: bool | None = None
    # The browser's part of the app-state block (theme, microphone, open panel, Wordle popup), relayed by the worker.
    # Validated field by field (app_state.client_state): an unknown key or invalid value is dropped, never an error.
    ui_state: dict[str, Any] | None = Field(default=None, max_length=16)


class MemoryConfirm(BaseModel):
    token: str = Field(min_length=1, max_length=20000)
    decision: Literal["save", "discard", "replace"]


class MemorySave(BaseModel):
    token: str = Field(min_length=1, max_length=20000)


class AgentOutput(BaseModel):
    turn_id: str
    text: str = Field(max_length=20000)
    status: Literal["completed", "interrupted", "failed"]
    # The worker closed an early turn it did not adopt (a transcript fragment such as "What about"); the full utterance
    # is its own turn. With ``failed`` the user turn is marked ``superseded`` and leaves the model's history.
    superseded: bool = False


class WeatherInput(BaseModel):
    turn_id: str
    request_id: str = Field(min_length=1, max_length=100)
    # An empty city reaches the weather policy, which refuses it with CITY_REQUIRED and a message to ask the user.
    city: str = Field(max_length=120)
    country: str | None = Field(default=None, max_length=120)


class TurnStageMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_start_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    command_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    llm_reserve_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    tts_reserve_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    turn_start_server_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    turn_start_db_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    api_connect_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    api_headers_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    api_body_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    command_server_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    command_db_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    command_api_headers_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    model_first_chunk_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    release_wait_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    reassurance_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    first_answer_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_turn_start_begin_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_turn_start_end_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_command_begin_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_command_end_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_model_request_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_model_first_chunk_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_tool_start_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_tool_end_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    t_tts_first_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    prompt_cache_hit_tokens: StrictInt | None = Field(default=None, ge=0, le=2_000_000)
    prompt_cache_miss_tokens: StrictInt | None = Field(default=None, ge=0, le=2_000_000)
    prompt_cache_hit_tokens_2: StrictInt | None = Field(default=None, ge=0, le=2_000_000)
    prompt_cache_miss_tokens_2: StrictInt | None = Field(default=None, ge=0, le=2_000_000)
    request_bytes: StrictInt | None = Field(default=None, ge=0, le=1_000_000)
    provider_connect_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    provider_headers_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    loop_lag_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    predicted_prefix_hit_pct: StrictInt | None = Field(default=None, ge=0, le=100)
    # Shadow measurement of a speculative model start (#264): whether the request predicted from the previous turn
    # matched the compiled one exactly (0/1), and the share of its messages it got right before the first difference.
    speculation_exact: StrictInt | None = Field(default=None, ge=0, le=1)
    speculation_prefix_pct: StrictInt | None = Field(default=None, ge=0, le=100)
    # SPECULATIVE_START: 1 when this turn used the reply started from the prediction, 0 when one was started and thrown
    # away because the compiled request differed.
    speculation_used: StrictInt | None = Field(default=None, ge=0, le=1)


class ModelUsage(BaseModel):
    """One model call's token counts, as the provider reported them."""

    model_config = ConfigDict(extra="forbid")

    prompt: StrictInt = Field(ge=0, le=1_000_000)
    completion: StrictInt = Field(ge=0, le=1_000_000)
    # The part of ``prompt`` the provider served from its cache; 0 when unreported (then priced as uncached).
    cached: StrictInt = Field(default=0, ge=0, le=1_000_000)


class TurnMetricsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: str = Field(max_length=36)
    stt_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    eot_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    llm_ttft_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    tts_ttfb_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    ttfa_ms: StrictInt | None = Field(default=None, ge=0, le=120000)
    stages: TurnStageMetrics = Field(default_factory=TurnStageMetrics)
    # Every model call in the turn, tool follow-ups included; charged once to the owner's usage window.
    usage_calls: list[ModelUsage] = Field(default_factory=list, max_length=16)


class MemoryToolBase(BaseModel):
    turn_id: str = Field(min_length=1, max_length=100)
    request_id: str = Field(min_length=1, max_length=100)


class MemoryObserveInput(BaseModel):
    turn_id: str = Field(min_length=1, max_length=100)


class MemoryProposeInput(MemoryToolBase):
    fact: str = Field(min_length=1, max_length=1000)
    # A worker that can finish the save itself after the reply (``memory/save``) asks for ``saving`` instead of
    # waiting for the commit. An older worker leaves it false and keeps the synchronous save.
    background_save: bool = False


class MemoryQueryInput(MemoryToolBase):
    query: str = Field(min_length=1, max_length=500)


class MemoryForgetInput(MemoryToolBase):
    topic: str = Field(default="", max_length=500)
    scope: Literal["topic", "this_chat", "everything"] = "topic"
    # Deploy-window compatibility: an older worker sends query instead of topic.
    query: str = Field(default="", max_length=500)


class CommandInput(BaseModel):
    turn_id: str = Field(min_length=1, max_length=100)


class MemoryOpAnswer(BaseModel):
    choice: str
    probability: float


class CommandResponse(BaseModel):
    command: CommandResult | None = None
    # Jev's memory_op answer from the same single classification call (absent when none was made).
    memory_op: MemoryOpAnswer | None = None


class CommandPeekResponse(BaseModel):
    # Jev's memory choice for the turn, read before the turn is adopted; ``/command`` stays the authority.
    memory_op: MemoryOpAnswer | None = None
    # Jev's yes/no/other to an open question, for the worker's own memory question (consent, clarify). Absent when
    # Jev also heard a specific request ("yes, dark mode"): that is not a plain answer.
    answer: MemoryOpAnswer | None = None


# How long a peek waits for the classification turn/start already started; a slower one answers "nothing yet".
PEEK_WAIT_SECONDS = 2.0


def _require_agent_secret(request: Request, config: Settings) -> None:
    secret = request.headers.get("x-agent-secret", "")
    if not secret_matches(secret, config.agent_service_secret):
        raise HTTPException(401, detail={"code": "WORKER_AUTH_REQUIRED"})


def _session_window(allow_ended: bool) -> tuple[tuple[str, ...], str]:
    statuses = ("starting", "active", "ended") if allow_ended else ("starting", "active")
    cutoff = datetime.now(UTC) - timedelta(seconds=60 if allow_ended else 0)
    return statuses, cutoff.isoformat()


def _session_is_active(voice: VoiceSession | None, room_name: str | None, *, allow_ended: bool) -> bool:
    if voice is None:
        return False
    statuses, cutoff = _session_window(allow_ended)
    return voice.room_name == room_name and call_is_live(voice.status, voice.expires_at, cutoff, statuses=statuses)


async def _live_conversation(db: AsyncSession, conversation_id: str, *, share: bool = False):
    """The conversation, or 404 when it is missing or tombstoned; late worker writes must not repopulate text.

    ``share`` takes a shared row lock held to the end of the request: a delete (which locks the row for update) either
    finished first, so this 404s, or waits until this write has committed and then erases it. Writers may overlap each
    other; only a delete is held off. Only valid where the request session itself commits the write (``finalize``).
    ``memory/confirm`` and ``memory-propose`` commit the request session early and write through
    separate sessions, so a lock here would be released too soon: they only get this check. A delete that lands in that
    instant can leave a proposal, decision, ledger or tool-call row holding the fact text (also for a fact that never
    becomes a memory), which no later delete cleans. Nothing is exposed (the conversation is invisible and read-only),
    but it is an erasure gap: before temporary memories get a producer, move the live check (and a shared lock) into
    the writing transaction (tracked in issue #302).
    """
    statement = select(Conversation).where(Conversation.id == conversation_id)
    if share:
        statement = statement.with_for_update(read=True, of=Conversation)
    conversation = await db.scalar(statement.execution_options(populate_existing=True))
    if conversation is None or conversation.deleted_at is not None:
        raise HTTPException(404)
    return conversation


def _session_guard(config: Settings):
    async def worker_session(request: Request, db: AsyncSession, allow_ended: bool = False):
        _require_agent_secret(request, config)
        voice = await db.get(VoiceSession, request.headers.get("x-session-id", ""))
        if not _session_is_active(voice, request.headers.get("x-room-name"), allow_ended=allow_ended):
            raise HTTPException(403, detail={"code": "SESSION_NOT_ACTIVE"})
        return voice

    return worker_session


PENDING_MEMORY_INSTRUCTION = (
    "A memory candidate is pending for this turn. Ask the user to confirm or decline before it is saved. "
    "Do not claim it is saved until confirmation succeeds."
)
SENSITIVE_MEMORY_INSTRUCTION = (
    "The user's last message contains something sensitive (such as a password or a secret code) that Sarjy never "
    "saves. Do not claim it was saved and do not repeat it; briefly say you can't keep details like that."
)
SENSITIVE_TOOL_NOTE = (
    "That is sensitive (a password or secret) and is never saved. Nothing was saved. Do not repeat it; tell the "
    "user briefly that you can't keep details like that."
)


def register_worker_routes(
    app, *, config: Settings, database, sessions, embedder, catalog, approved_voice_ids=None, wordle_source=None
):
    guard = _session_guard(config)
    _register_budget_routes(app, config=config, database=database)
    _register_warm_route(app, config=config, database=database, sessions=sessions)
    _register_session_routes(
        app,
        database=database,
        guard=guard,
        web_search=config.web_search_enabled,
        lessons=config.lessons_enabled,
        wordle_rounds=config.wordle_rounds,
    )
    _register_turn_routes(app, config=config, database=database, guard=guard, sessions=sessions, embedder=embedder)
    _register_command_routes(
        app,
        config=config,
        database=database,
        guard=guard,
        catalog=catalog,
        approved_voice_ids=approved_voice_ids,
        secret=_memory_secret(config),
    )
    _register_command_peek_route(app, config=config, database=database, guard=guard)
    _register_tool_routes(app, config=config, database=database, guard=guard)
    register_web_search_route(
        app, config=config, database=database, guard=guard, tool_turn=_tool_turn, claim_replay=_claim_replay
    )
    register_lesson_tool_route(
        app,
        config=config,
        database=database,
        guard=guard,
        sessions=sessions,
        tool_turn=_tool_turn,
        claim_replay=_claim_replay,
    )
    _register_memory_tool_routes(app, config=config, database=database, guard=guard, embedder=embedder)
    _register_memory_routes(app, config=config, database=database, guard=guard, embedder=embedder)
    _register_background_save_route(app, config=config, database=database, guard=guard, embedder=embedder)
    _register_observe_route(app, config=config, database=database, guard=guard, sessions=sessions, embedder=embedder)
    if wordle_source is not None:

        async def run_tool(db, request, body, name, arguments, effect):
            return await _run_memory_tool(guard, config, db, request, body, name, arguments, effect)

        register_wordle_tool_routes(app, config=config, database=database, run_tool=run_tool, source=wordle_source)

        async def owner_of(request, db):
            # The live session's conversation owner; a deleted conversation 404s like every worker write.
            voice = await guard(request, db)
            return (await _live_conversation(db, voice.conversation_id)).owner_id

        register_wordle_latest_route(app, config=config, database=database, owner_of=owner_of, source=wordle_source)


def _memory_secret(config: Settings) -> str:
    return config.context_proposal_secret or config.agent_service_secret


def _memory_proposal(
    config: Settings, *, owner_id: str, conversation_id: str, source_turn_id: str, text: str, strict: bool = False
):
    secret = _memory_secret(config)
    if not secret:
        return None
    # "Remember things automatically" is a memory-mode command, not a fact to remember.
    if isinstance(parse_exact_command(text), SetMemoryMode):
        return None
    try:
        return propose_memory(
            text,
            owner_id=owner_id,
            conversation_id=conversation_id,
            source_turn_id=source_turn_id,
            secret=secret,
            strict=strict,
        )
    except MemoryCaptureError:
        return None


def _context_instructions(
    config: Settings,
    pipeline,
    *,
    owner_id: str,
    conversation_id: str,
    turn,
    strict_capture: bool = False,
    memory_mode: str = "auto",
    wordle_open: bool | None = None,
    observer_ready: bool = False,
    tone: str | None = None,
    lesson: str | None = None,
) -> tuple[str, dict | None, bool]:
    """The turn's instructions, the proposal to record, and whether facts in passing were left to the observer."""
    # With memory off nothing is ever proposed, so there is no question to ask and nothing to arm.
    proposal = (
        None
        if memory_mode == "off"
        else _memory_proposal(
            config,
            owner_id=owner_id,
            conversation_id=conversation_id,
            source_turn_id=turn.id,
            text=turn.text,
            strict=strict_capture,
        )
    )
    sensitive = proposal is not None and classify_sensitivity(proposal["text"]) is Sensitivity.CREDENTIAL
    if sensitive or memory_mode == "auto":
        # A credential creates no proposal at all, so the sensitive text is never recorded as one. In ``auto`` mode
        # consent is never spoken (act, show, undo): the reply's memory tool or the background observer saves the
        # fact and the app shows it with Undo, so no "should I remember?" question is armed.
        proposal = None
    instructions = pipeline_instructions(
        pipeline,
        wordle_open=wordle_open,
        persona=config.persona_enabled,
        tone=tone,
        web_search=config.web_search_enabled,
    )
    # With the persona on and the observer running, Automatic mode leaves facts mentioned in passing to the observer,
    # so the reply reacts to them in one model call instead of a save tool call and a second call.
    rule = (
        automatic_memory_rule(pipeline_language(pipeline))
        if config.persona_enabled
        and observer_ready
        and memory_mode == "auto"
        and wordle_open is not True
        # The observer skips lesson turns (an answer to a check question is not a fact about the user), so facts
        # mentioned during a lesson go through the save tool as before.
        and lesson is None
        else None
    )
    if rule is not None:
        instructions = f"{instructions}\n\n{rule}"
    if proposal is not None:
        instructions = f"{instructions}\n\n{PENDING_MEMORY_INSTRUCTION}"
    elif sensitive:
        # Without this the model may claim it saved the secret; nothing was proposed or recorded.
        instructions = f"{instructions}\n\n{SENSITIVE_MEMORY_INSTRUCTION}"
    if lesson is not None:
        # Last, so everything before it stays in the provider's cached prefix (LESSONS_ENABLED).
        instructions = f"{instructions}\n\n{lesson}"
    return instructions, proposal, rule is not None


async def _replayed_proposal(db: AsyncSession, *, owner_id: str, turn) -> dict | None:
    """Return the proposal recorded for the turn and its authoritative state.

    A replay must never mint a fresh confirmation id. ``memory_write_requests``
    is the state authority; the turn snapshot only carries the lookup key.
    """
    stored = (turn.snapshot or {}).get("memory_proposal")
    if not isinstance(stored, dict):
        return None
    confirmation_id = stored.get("confirmation_id")
    if not isinstance(confirmation_id, str):
        return None
    proposal, state = await load_proposal(db, owner_id=owner_id, confirmation_id=confirmation_id)
    if proposal is None:
        return None
    if proposal.get("scrubbed"):
        # The memory this proposal produced was permanently deleted; its text is gone.
        return {**proposal, "token": None, "state": "discarded", "outcome": "discarded"}
    if state in {"saved", "discarded"}:
        return {**proposal, "token": None, "state": state, "outcome": state}
    if state != "proposed":
        # In-flight claim: nothing writable may be handed back.
        return {**proposal, "token": None, "state": state}
    return proposal


async def _replayed_turn_response(db: AsyncSession, *, owner_id: str, turn):
    return {
        "turn_id": turn.id,
        "context": turn.snapshot,
        "memory_proposal": await _replayed_proposal(db, owner_id=owner_id, turn=turn),
    }


def _refuse_unsaveable(token: str, config: Settings, owner_id: str, conversation_id: str, mode: str) -> None:
    """A credential is never saved in any mode, so even a spoken "yes" cannot confirm one."""
    try:
        _, text, explicit, negated = proposal_summary(token, _memory_secret(config), owner_id, conversation_id)
    except MemoryCaptureError:
        return  # confirm_memory reports an invalid token itself
    if plan_for_proposal(mode, text, explicit=explicit, negated=negated) is Decision.SKIP:
        raise HTTPException(409, detail={"code": "MEMORY_SENSITIVE"})


def _register_memory_routes(app, *, config: Settings, database, guard, embedder):
    @app.post("/internal/agent/memory/confirm")
    async def confirm_memory_route(body: MemoryConfirm, request: Request, db: AsyncSession = Depends(database)):
        voice = await guard(request, db, allow_ended=True)
        conversation = await _live_conversation(db, voice.conversation_id)
        if body.decision != "discard":
            # A proposal armed before the user turned memory off in this chat must not be savable afterwards.
            mode = await load_effective_memory_mode(db, voice.conversation_id)
            if mode == "off":
                raise HTTPException(409, detail={"code": "MEMORY_OFF"})
            _refuse_unsaveable(body.token, config, conversation.owner_id, voice.conversation_id, mode)
        try:
            return await confirm_memory(
                db,
                MemoryService(db, embedder),
                token=body.token,
                decision=body.decision,
                owner_id=conversation.owner_id,
                conversation_id=voice.conversation_id,
                source_turn_id=None,
                secret=_memory_secret(config),
            )
        except MemoryCaptureError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code, **exc.details}) from exc
        except ValueError as exc:
            raise HTTPException(
                429 if str(exc) == "DAILY_BUDGET_EXHAUSTED" else 422, detail={"code": str(exc)}
            ) from exc


def _register_background_save_route(app, *, config: Settings, database, guard, embedder):
    @app.post("/internal/agent/memory/save")
    async def background_save_route(body: MemorySave, request: Request, db: AsyncSession = Depends(database)):
        """Finish an automatic save the propose tool cleared (``saving``), after the reply.

        The checks run again before the write, because memory mode, hidden facts or saved facts may have changed since
        the tool answered. A fact that now needs the user's consent is not saved (``MEMORY_NEEDS_CONSENT``); the turn
        that would have asked is over, so nothing is asked. An ended call may still finish its save.
        """
        voice = await guard(request, db, allow_ended=True)
        conversation = await _live_conversation(db, voice.conversation_id)
        try:
            return await finish_background_save(
                db,
                embedder,
                body.token,
                owner_id=conversation.owner_id,
                conversation_id=voice.conversation_id,
                secret=_memory_secret(config),
                jev=getattr(app.state, "ui_classifier", None),
            )
        except MemoryCaptureError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code, **exc.details}) from exc


def _register_observe_route(app, *, config: Settings, database, guard, sessions, embedder):
    @app.post("/internal/agent/memory/observe")
    async def observe_memory_route(body: MemoryObserveInput, request: Request, db: AsyncSession = Depends(database)):
        """The background Jev observer for one finalized user turn; the worker publishes the returned change.

        Called by the worker after the reply, never on the reply path. Flag off, no Jev, or nothing to save all
        answer ``{"change": null}``; the observer's own failures are quiet, never an error for the worker.
        """
        voice = await guard(request, db, allow_ended=True)
        conversation = await _live_conversation(db, voice.conversation_id)
        owner_id = conversation.owner_id
        # Release the request session: the observer opens its own sessions and may wait on Jev and DeepSeek.
        await db.commit()
        if not config.memory_observer_enabled:
            return {"change": None}
        change = await run_memory_observer(
            sessions,
            jev=getattr(app.state, "ui_classifier", None),
            conversation_id=voice.conversation_id,
            owner_id=owner_id,
            turn_id=body.turn_id,
            deepseek_api_key=config.deepseek_api_key,
            budget_limit=config.memory_producer_daily_units,
            embedder=embedder,
            secret=_memory_secret(config),
        )
        return {"change": change}


def _register_warm_route(app, *, config: Settings, database, sessions):
    async def probe(factory) -> None:
        async with factory() as probe_db:
            await probe_db.execute(text("SELECT 1"))

    @app.post("/internal/agent/warm")
    async def warm(request: Request, background: BackgroundTasks, db: AsyncSession = Depends(database)):
        """Best-effort latency warm-up; no turn, budget reservation or session state is involved."""
        _require_agent_secret(request, config)
        # A turn later needs this connection and the Jev reservation's own session.
        await asyncio.gather(db.execute(text("SELECT 1")), probe(sessions), probe(sessions))
        classifier = getattr(app.state, "ui_classifier", None)
        warm_jev = getattr(classifier, "warm", None)
        if callable(warm_jev):
            background.add_task(_warm_jev, warm_jev)
        return {"ok": True}


async def _warm_jev(warm) -> None:
    try:
        await warm()
    except Exception:
        logging.getLogger(__name__).debug("jev warm-up failed", exc_info=True)


def _schedule_lesson_tracker(config, background, sessions, user_turn, body) -> None:
    """After a completed lesson turn: let the tracker move the lesson's progress (LESSONS_ENABLED)."""
    if not config.lessons_enabled or body.status != "completed" or user_turn.role != "user":
        return
    lesson_id = (user_turn.snapshot or {}).get(LESSON_SNAPSHOT_KEY)
    if not isinstance(lesson_id, str):
        return
    background.add_task(
        track_lesson_turn,
        sessions,
        lesson_id,
        user_turn_id=user_turn.id,
        reply_text=body.text,
        api_key=config.deepseek_api_key,
        reserve_budget=config.deepseek_budget_enabled,
        budget_units=config.deepseek_request_micro_usd,
        budget_limit=config.deepseek_daily_micro_usd,
    )


def _schedule_review_grader(config, background, sessions, user_turn, body) -> None:
    """After a completed review turn: grade the answer and reschedule the point (LESSONS_ENABLED)."""
    if not config.lessons_enabled or body.status != "completed" or user_turn.role != "user":
        return
    point_id = (user_turn.snapshot or {}).get(REVIEW_SNAPSHOT_KEY)
    if not isinstance(point_id, str):
        return
    background.add_task(
        grade_review,
        sessions,
        point_id,
        user_turn_id=user_turn.id,
        reply_text=body.text,
        api_key=config.deepseek_api_key,
        reserve_budget=config.deepseek_budget_enabled,
        budget_units=config.deepseek_request_micro_usd,
        budget_limit=config.deepseek_daily_micro_usd,
    )


def _take_review(config, voice, *, wordle_open: bool | None):
    """Teach-me review: a call that opened with a recall question carries its block until a turn completes.

    ``_claim_review`` marks it used when a reply is finalized as completed, so an early turn that is retired (finalized
    as failed) never uses it up. While Wordle mode replaces the prompt the block is left out.
    """
    if not config.lessons_enabled or wordle_open is True:
        return None
    return unclaimed_review(voice.pipeline)


def _claim_review(config, voice, user_turn, body) -> None:
    """The first completed reply of a review call uses the review up (written with finalize's own commit), whether or
    not that turn carried the block, so a question asked at call start is never brought up several turns later."""
    if not config.lessons_enabled or body.status != "completed" or user_turn.role != "user":
        return
    if unclaimed_review(voice.pipeline) is not None:
        voice.pipeline = {**voice.pipeline, REVIEW_CLAIMED_KEY: user_turn.id}


def _lesson_extra(lesson, review) -> str | None:
    """The teach-me text appended last to this turn's instructions: the active lesson, then a recall review."""
    parts = [lesson_text(lesson) if lesson is not None else None, review_block(review) if review is not None else None]
    return "\n\n".join(part for part in parts if part) or None


def _schedule_temporary_memory_producer(config, background, sessions, voice, user_turn, turn, body) -> None:
    """Queue the automatic temporary-fact pass only for a normal completed conversational reply.

    A Wordle turn is skipped like the observer skips it: a guess such as "crane" is never a fact about the user.
    """
    if not config.temporary_memory_producer_enabled or body.status != "completed" or user_turn.role != "user":
        return
    if turn_in_wordle(user_turn) or turn_in_lesson(user_turn) or turn_in_review(user_turn):
        return
    if is_app_command(user_turn.text):
        return
    background.add_task(
        run_temporary_memory_producer,
        sessions,
        conversation_id=turn.conversation_id,
        owner_id=voice.owner_id,
        turn_id=turn.id,
        user_text=user_turn.text,
        assistant_text=body.text,
        api_key=config.deepseek_api_key,
        budget_limit=config.memory_producer_daily_units,
    )


def _register_budget_routes(app, *, config: Settings, database):
    @app.post("/internal/development/reserve")
    async def development_reservation(body: BudgetReservation, request: Request, db: AsyncSession = Depends(database)):
        if not secret_matches(request.headers.get("x-agent-secret", ""), config.agent_service_secret):
            raise HTTPException(401)
        if body.provider == "deepseek":
            # The model's daily budget counts real spend when a turn's usage arrives (``_record_turn_metrics``)
            # and is checked at turn start; a reservation here would count the same call twice.
            return {
                "provider": "deepseek",
                "enabled": False,
                "reserved_units": 0,
                "remaining_units": None,
                "unit": "micro_usd",
            }
        overrides = {"limit": config.deepgram_daily_characters} if body.provider == "deepgram_tts" else {}
        try:
            return await reserve_development_budget(db, body.provider, body.characters, **overrides)
        except ValueError as exc:
            raise HTTPException(429, detail={"code": str(exc)}) from exc


def _register_session_routes(
    app, *, database, guard, web_search: bool = False, lessons: bool = False, wordle_rounds: bool = False
):
    @app.post("/internal/agent/bootstrap")
    async def bootstrap(request: Request, db: AsyncSession = Depends(database)):
        voice = await guard(request, db)
        stored = {**voice.pipeline, "bootstrapped": True}
        changed = await db.execute(
            update(VoiceSession)
            .where(
                VoiceSession.id == voice.id,
                VoiceSession.status.in_(["starting", "active"]),
                VoiceSession.expires_at > datetime.now(UTC).isoformat(),
            )
            .values(status="active", pipeline=stored)
        )
        await db.commit()
        if not changed.rowcount:
            raise HTTPException(403, detail={"code": "SESSION_NOT_ACTIVE"})
        pipeline = normalize_pipeline(stored)
        row = await db.get(UserSetting, voice.owner_id)
        if stored.get("intro_delivery") == "browser":
            intro = None
        else:
            intro = intro_for(
                pipeline.get("llm", {}).get("language", "en"),
                seen=row is not None and row.intro_seen_at is not None,
                tts_provider=(pipeline.get("tts") or {}).get("provider"),
            )
        # Teach-me review (LESSONS_ENABLED): the call chosen to open with a due lesson point says its question in
        # place of the one-line greeting.
        review = call_review(stored) if lessons else None
        if review is not None and intro is not None and intro["kind"] == "short":
            intro = {"kind": "short", "text": review_greeting(review)}
        return {
            "pipeline": pipeline,
            "instructions": pipeline_instructions(pipeline),
            "expires_at": voice.expires_at,
            "intro": intro,
            # The worker offers its web_search tool only when this is true; an older API sends no key (off).
            **({"web_search": True} if web_search else {}),
            # The worker offers its start_lesson tool only when this is true (LESSONS_ENABLED).
            **({"lessons": True} if lessons else {}),
            # Random Wordle rounds (WORDLE_RANDOM_ENABLED): the worker opens today's daily by name and offers "another".
            **({"wordle_rounds": True} if wordle_rounds else {}),
        }

    @app.post("/internal/agent/intro-played")
    async def intro_played(request: Request, db: AsyncSession = Depends(database)):
        """Worker confirmation that the full introduction played to the end. Idempotent."""
        voice = await guard(request, db)
        await mark_intro_seen(db, voice.owner_id)
        return {"ok": True}


def _metrics_usage(body: TurnMetricsInput) -> dict:
    usage: dict = {"stages": body.stages.model_dump(exclude_none=True)}
    if body.usage_calls:
        usage["calls"] = [call.model_dump() for call in body.usage_calls]
    return usage


def _refuse_if_used_up(window: UsageWindow | None, config: Settings) -> None:
    """Only a window that is already used up refuses a new turn; a turn in progress is never cut off.

    ``window`` is the owner's row as the locked turn-start statement read it, so the check costs no statement.
    """
    refused = usage_refusal(window, config)
    if refused is not None:
        raise HTTPException(429, detail=refused)


def _refuse_if_spent(spent: int | None, config: Settings) -> None:
    """The day's real DeepSeek spend has reached the cap: no new turn. A turn in progress is never cut off.

    ``spent`` is today's ledger row as the locked turn-start statement read it, so the check costs no statement.
    """
    if config.deepseek_budget_enabled and spent_out(spent, config.deepseek_daily_micro_usd):
        raise HTTPException(429, detail={"code": "DAILY_BUDGET_EXHAUSTED"})


async def _record_turn_metrics(db: AsyncSession, voice: VoiceSession, body: TurnMetricsInput, config: Settings):
    conversation = await _live_conversation(db, voice.conversation_id)
    turn = await db.get(Turn, body.turn_id)
    if not turn or turn.conversation_id != voice.conversation_id or turn.role != "user":
        raise HTTPException(404)
    inserted = await insert_ignore(
        db,
        TurnMetric,
        {
            "id": str(uuid4()),
            "turn_id": turn.id,
            "stt_ms": body.stt_ms,
            "eot_ms": body.eot_ms,
            "llm_ttft_ms": body.llm_ttft_ms,
            "tts_ttfb_ms": body.tts_ttfb_ms,
            "ttfa_ms": body.ttfa_ms,
            "usage": _metrics_usage(body),
        },
        index_elements=["turn_id"],
    )
    recorded = inserted.rowcount == 1
    calls = [call.model_dump() for call in body.usage_calls]
    if recorded and config.deepseek_budget_enabled:
        # The day's real spend, in the same transaction as the metrics row: a replayed upload adds nothing.
        await record_spend(db, "deepseek", deepseek_cost_micro_usd(calls))
    if recorded and config.usage_limit_enabled:
        # Charged with the metrics row in one transaction: a replayed upload records nothing and charges nothing.
        await usage_charge(
            db,
            conversation.owner_id,
            sarjy_tokens(calls, input_divisor=config.usage_input_divisor),
            config,
        )
    await db.commit()
    return {"recorded": recorded}


def _compile_turn_context(
    *, revision, instructions, history, memories, tool_results, current_turn, excluded_ids, pipeline, app_state=""
):
    try:
        return compile_turn_context(
            revision=revision,
            instructions=instructions,
            history=history,
            memories=memories,
            tool_results=tool_results,
            current_turn=current_turn,
            excluded_ids=excluded_ids,
            pipeline=pipeline,
            app_state=app_state,
        )
    except ValueError as exc:
        if str(exc) == "CONTEXT_BUDGET_EXCEEDED":
            raise HTTPException(413, detail={"code": "CONTEXT_BUDGET_EXCEEDED"}) from exc
        raise


async def _model_request_memories(
    db: AsyncSession, owner_id: str, conversation_id: str, included_ids, candidates
) -> list[Memory]:
    """The memory rows behind the compiled prompt: those the candidate read loaded, plus any it did not supply."""
    rows = [candidates.rows[memory_id] for memory_id in included_ids if memory_id in candidates.rows]
    unread = [
        candidate.id
        for candidate in candidates.included
        if candidate.origin == "memory" and candidate.id in included_ids and candidate.id not in candidates.rows
    ]
    if unread:
        rows += (
            await db.scalars(
                select(Memory).where(
                    Memory.owner_id == owner_id,
                    Memory.id.in_(unread),
                    Memory.status == "active",
                    visible_in(conversation_id),
                )
            )
        ).all()
    return rows


def _todays_deepseek_row():
    """Join condition for the ledger row holding today's DeepSeek spend (at most one row)."""
    return and_(DevelopmentBudget.day == budget_day(datetime.now(UTC)), DevelopmentBudget.provider == "deepseek")


def _with_lesson(statement, lessons: bool):
    """Teach-me mode: the conversation's active lesson as one more column of the same statement (switch on only)."""
    if not lessons:
        return statement
    return statement.add_columns(Lesson).outerjoin(Lesson, Lesson.id == active_lesson_id(Conversation.id))


async def _locked_turn_context(db: AsyncSession, conversation_id: str, request_id: str, *, lessons: bool = False):
    """The conversation (row-locked), this request's existing turn, the owner's settings and usage window, and
    the day's DeepSeek spend; with ``lessons``, also the active lesson.

    One statement. Only the conversation is locked; the usage window and the spend are read, never locked.
    """
    statement = (
        select(Conversation, Turn, UserSetting, UsageWindow, DevelopmentBudget.reserved_units)
        .outerjoin(Turn, and_(Turn.conversation_id == Conversation.id, Turn.request_id == request_id))
        .outerjoin(UserSetting, UserSetting.owner_id == Conversation.owner_id)
        .outerjoin(UsageWindow, UsageWindow.owner_id == Conversation.owner_id)
        .outerjoin(DevelopmentBudget, _todays_deepseek_row())
    )
    locked = (
        await db.execute(
            _with_lesson(statement, lessons)
            .where(Conversation.id == conversation_id, Conversation.deleted_at.is_(None))
            .with_for_update(of=Conversation)
        )
    ).one_or_none()
    if locked is None:
        raise HTTPException(404, detail={"code": "CONVERSATION_NOT_FOUND"})
    return locked


async def _locked_turn_context_for_session(
    db: AsyncSession, session_id: str, request_id: str, *, room_name: str | None, lessons: bool = False
):
    """The locked context plus the active session, in one statement; None when any precondition fails.

    The lock target stays the conversation only, and the session preconditions are
    part of the query so an inactive session never takes the conversation lock.
    """
    statuses, cutoff = _session_window(False)
    statement = (
        select(Conversation, Turn, UserSetting, VoiceSession, UsageWindow, DevelopmentBudget.reserved_units)
        .join(VoiceSession, VoiceSession.conversation_id == Conversation.id)
        .outerjoin(Turn, and_(Turn.conversation_id == Conversation.id, Turn.request_id == request_id))
        .outerjoin(UserSetting, UserSetting.owner_id == Conversation.owner_id)
        .outerjoin(UsageWindow, UsageWindow.owner_id == Conversation.owner_id)
        .outerjoin(DevelopmentBudget, _todays_deepseek_row())
    )
    return (
        await db.execute(
            _with_lesson(statement, lessons)
            .where(
                VoiceSession.id == session_id,
                VoiceSession.room_name == room_name,
                VoiceSession.status.in_(statuses),
                VoiceSession.expires_at > cutoff,
                Conversation.deleted_at.is_(None),
            )
            .with_for_update(of=Conversation)
        )
    ).one_or_none()


async def _turn_start_context(
    db: AsyncSession, request: Request, request_id: str, *, guard, config: Settings, wordle_open: bool | None = None
):
    """Resolve the locked turn context and its session in one statement when the session is live.

    A missing or inactive session falls back to the guard so its 401/403 codes and
    the conversation-not-found 404 are unchanged.
    """
    _require_agent_secret(request, config)
    room_name = request.headers.get("x-room-name")
    # Teach-me mode reads the active lesson in the same statement; Wordle mode replaces the prompt, so not then.
    lessons = config.lessons_enabled and wordle_open is not True
    locked = await _locked_turn_context_for_session(
        db, request.headers.get("x-session-id", ""), request_id, room_name=room_name, lessons=lessons
    )
    if locked is not None and _session_is_active(locked[3], room_name, allow_ended=False):
        return (*locked, None) if not lessons else tuple(locked)
    voice = await guard(request, db)
    row = await _locked_turn_context(db, voice.conversation_id, request_id, lessons=lessons)
    conversation, existing, settings_row, usage_window, spent = row[:5]
    # The active lesson (LESSONS_ENABLED) rides on the same statement; None when off.
    return conversation, existing, settings_row, voice, usage_window, spent, row[5] if lessons else None


def _user_settings(settings_row: UserSetting | None) -> UserSettings:
    if settings_row is None:
        return UserSettings()
    return UserSettings(
        speaking_speed=settings_row.speaking_speed,
        captions_visible=settings_row.captions_visible,
        approved_voice_id=settings_row.approved_voice_id,
        response_preference=settings_row.response_preference,
        memory_mode=settings_row.memory_mode,
        revision=settings_row.revision,
    )


def _supersede_fragment(body: AgentOutput, user_turn: Turn) -> None:
    """A retired early turn's fragment leaves the history, in the same transaction as its failed reply."""
    if body.superseded and body.status == "failed" and user_turn.role == "user":
        user_turn.status = "superseded"


def _start_early_classification(app, conversation_id: str, body: AgentInput, *, lesson_active: bool = False) -> None:
    """Authorized and not a replay: Jev needs only the text, so it runs while the rest of turn/start compiles.

    Not in Wordle mode: the worker answers a guess locally and never asks /command about that turn. During a lesson the
    same request also asks whether the user wants to stop it, as ``/command`` will.
    """
    if not body.wordle_open:
        app.state.classification_store.start(
            classification_key(conversation_id, body.request_id),
            body.text,
            app.state.ui_classifier,
            **({"lesson_active": True} if lesson_active else {}),
        )


def _register_turn_routes(app, *, config: Settings, database, guard, sessions, embedder):
    @app.post("/internal/agent/turn/start")
    async def turn_start(body: AgentInput, request: Request, db: AsyncSession = Depends(database)):
        # Serializes worker retries and preserves the conversation's authoritative order.
        conversation, existing, settings_row, voice, usage_window, spent, lesson = await _turn_start_context(
            db, request, body.request_id, guard=guard, config=config, wordle_open=body.wordle_open
        )
        if existing:
            return await _replayed_turn_response(
                db,
                owner_id=conversation.owner_id,
                turn=existing,
            )
        _refuse_if_used_up(usage_window, config)
        _refuse_if_spent(spent, config)
        _start_early_classification(app, voice.conversation_id, body, lesson_active=lesson is not None)
        turn = Turn(
            id=str(uuid4()),
            conversation_id=voice.conversation_id,
            request_id=body.request_id,
            role="user",
            text=body.text,
            status="completed",
        )
        pipeline = normalize_pipeline(voice.pipeline)
        review = _take_review(config, voice, wordle_open=body.wordle_open)
        instructions, proposal, left_to_observer = _context_instructions(
            config,
            pipeline,
            # Wordle mode: a guess such as "crane" is never a fact about the user, so nothing is proposed.
            memory_mode="off"
            if body.wordle_open
            else effective_memory_mode(
                conversation.memory_mode, settings_row.memory_mode if settings_row is not None else None
            ),
            owner_id=conversation.owner_id,
            conversation_id=voice.conversation_id,
            turn=turn,
            # With the model classifier available, regexes only keep the exact "remember that ..." fast path.
            strict_capture=getattr(app.state, "ui_classifier", None) is not None,
            wordle_open=body.wordle_open,
            # The observer needs both its flag and Jev; without either, facts still go through the save tool.
            observer_ready=config.memory_observer_enabled and getattr(app.state, "ui_classifier", None) is not None,
            # The user's wheel-of-emotions tone; only used with the persona on.
            tone=settings_row.tone if settings_row is not None else None,
            lesson=_lesson_extra(lesson, review),
        )
        inputs = await read_context_inputs(
            db, owner_id=conversation.owner_id, conversation_id=voice.conversation_id, combined_read=True
        )
        settings_value = _user_settings(settings_row)
        # The worker's popup flag is the one the rules follow; the rest of its report is checked field by field.
        client = client_state({**(body.ui_state or {}), "wordle_open": body.wordle_open})
        server = await server_app_state(
            db,
            owner_id=conversation.owner_id,
            settings=settings_value,
            pipeline=pipeline,
            conversation_mode=conversation.memory_mode,
            account_mode=settings_row.memory_mode if settings_row is not None else None,
            wordle_open=client.wordle_open is True,
            default_voice_id=config.default_voice_id,
        )
        compiled = _compile_turn_context(
            revision=conversation.revision,
            instructions=instructions,
            history=inputs.history,
            memories=(*inputs.memories.included, *inputs.retractions),
            tool_results=inputs.tool_results,
            current_turn=ContextCandidate(id=turn.id, role="user", text=turn.text, origin="history"),
            excluded_ids=inputs.excluded_ids,
            pipeline=pipeline,
            app_state=render_app_state(server, client),
        )
        # The weather decision is frozen with the snapshot: the tool call later
        # authorizes against this revision, never against live or stale state.
        turn.snapshot = {
            **compiled.to_snapshot(),
            "weather_policy": inputs.weather_policy(),
            # The background memory observer skips Wordle turns; memory is off while the popup is open.
            "wordle_open": body.wordle_open is True,
            # The app-state block's two validated parts: the worker renders the next turn's block from this server
            # part and its own newest client report, to predict that request exactly.
            "app_state": {"server": state_json(server), "client": state_json(client)},
            # Lookup key only. The proposal row is the authoritative state.
            "memory_proposal": (
                {
                    "confirmation_id": proposal["confirmation_id"],
                    "confirmation_revision": proposal["confirmation_revision"],
                }
                if proposal is not None
                else None
            ),
            # No save tool runs for a fact in passing, so the observer must see this turn even if the reply is cut off.
            # Absent unless the rule was sent, so every other snapshot stays as it was.
            **({AUTOMATIC_MEMORY_SNAPSHOT_KEY: True} if left_to_observer else {}),
            # The lesson this turn's instructions carried: /command may stop it, finalize tracks it, the memory
            # observer and producer skip the turn. Absent outside a lesson, so those snapshots stay as they were.
            **({LESSON_SNAPSHOT_KEY: lesson.id} if lesson is not None else {}),
            # The recall point this turn reviewed: finalize grades it, the observer and producer skip the turn.
            **({REVIEW_SNAPSHOT_KEY: review.point_id} if review is not None else {}),
        }
        memory_rows = await _model_request_memories(
            db, conversation.owner_id, voice.conversation_id, compiled.included_ids, inputs.memories
        )
        model_request = ModelRequest(
            turn_id=turn.id,
            attempt_id=str(uuid4()),
            instructions=instructions,
            selection=compiled.selection,
            messages=compiled.messages,
            response_policy=resolve_response_policy(pipeline["response_preference"], pipeline["response_tier"]),
            settings=settings_value,
            settings_revision=settings_value.revision,
            language=pipeline.get("llm", {}).get("language", pipeline.get("language", "en")),
            memories=tuple(
                MemoryRecord(
                    id=row.id,
                    owner_id=row.owner_id,
                    content=row.content,
                    source=MemorySource(
                        turn_id=row.source_turn_id,
                        conversation_id=row.source_conversation_id,
                        created_at=row.created_at,
                    ),
                    version=row.version,
                )
                for row in memory_rows
            ),
        )
        turn.snapshot["model_request"] = model_request.model_dump(mode="json")

        await record_proposal(
            db,
            owner_id=conversation.owner_id,
            conversation_id=voice.conversation_id,
            proposal=proposal,
        )
        validate_assembly(conversation.revision, compiled.manifest, turn.snapshot)
        conversation_id = voice.conversation_id
        owner_id = conversation.owner_id
        db.add(turn)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            existing = await db.scalar(
                select(Turn).where(Turn.conversation_id == conversation_id, Turn.request_id == body.request_id)
            )
            if not existing:
                raise
            return await _replayed_turn_response(
                db,
                owner_id=owner_id,
                turn=existing,
            )
        return {"turn_id": turn.id, "context": turn.snapshot, "memory_proposal": proposal}

    @app.post("/internal/agent/turn/finalize")
    async def finalize(
        body: AgentOutput,
        request: Request,
        background: BackgroundTasks,
        db: AsyncSession = Depends(database),
    ):
        voice = await guard(request, db, allow_ended=True)
        await _live_conversation(db, voice.conversation_id, share=True)
        user_turn = await db.get(Turn, body.turn_id)
        if not user_turn or user_turn.conversation_id != voice.conversation_id:
            raise HTTPException(404)
        key = "reply:" + body.turn_id
        existing = await db.scalar(
            select(Turn).where(Turn.conversation_id == voice.conversation_id, Turn.request_id == key)
        )
        if existing:
            return {"id": existing.id}
        turn = Turn(
            id=str(uuid4()),
            conversation_id=voice.conversation_id,
            request_id=key,
            role="assistant",
            text=body.text,
            status=body.status,
        )
        record_ids = (user_turn.snapshot or {}).get("included_record_ids")
        if isinstance(record_ids, list) and all(isinstance(value, str) for value in record_ids):
            turn.snapshot = {"derivation": {"turn_id": user_turn.id, "record_ids": record_ids}}
        _supersede_fragment(body, user_turn)
        _claim_review(config, voice, user_turn, body)
        conversation_id = voice.conversation_id
        db.add(turn)
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
            existing = await db.scalar(
                select(Turn).where(Turn.conversation_id == conversation_id, Turn.request_id == key)
            )
            if not existing:
                raise
            return {"id": existing.id}
        # The exchange is durable now; title generation cannot affect this reply.
        background.add_task(
            generate_conversation_title,
            sessions,
            conversation_id,
            api_key=config.deepseek_api_key,
            reserve_budget=config.deepseek_budget_enabled,
            budget_units=config.deepseek_request_micro_usd,
            budget_limit=config.deepseek_daily_micro_usd,
        )
        _schedule_temporary_memory_producer(config, background, sessions, voice, user_turn, turn, body)
        _schedule_lesson_tracker(config, background, sessions, user_turn, body)
        _schedule_review_grader(config, background, sessions, user_turn, body)
        return {"id": turn.id}

    @app.post("/internal/agent/turn/metrics")
    async def turn_metrics(body: TurnMetricsInput, request: Request, db: AsyncSession = Depends(database)):
        voice = await guard(request, db, allow_ended=True)
        return await _record_turn_metrics(db, voice, body, config)


def _register_command_routes(app, *, config, database, guard, catalog, approved_voice_ids=None, secret=""):
    @app.post("/internal/agent/command", response_model=CommandResponse)
    async def finalized_command(body: CommandInput, request: Request, db: AsyncSession = Depends(database)):
        """The one worker entry for a finalized user utterance.

        Reads the already-persisted source turn and its frozen revisions; it
        never accepts a client-supplied revision or transcript.  Returns
        ``{"command": null}`` when the utterance is ordinary conversation.
        """
        # The common case is one joined read instead of the guard, turn and conversation reads.
        row = (
            await db.execute(
                select(
                    VoiceSession,
                    Turn.id.label("turn_id"),
                    Turn.role.label("role"),
                    Turn.conversation_id.label("turn_conversation_id"),
                    Turn.request_id.label("request_id"),
                    Turn.text.label("text"),
                    Turn.created_at.label("turn_created_at"),
                    Turn.snapshot["revision"].as_integer().label("expected_revision"),
                    Turn.snapshot["model_request"]["settings_revision"].as_integer().label("settings_revision"),
                    Turn.snapshot["wordle_open"].as_boolean().label("wordle_open"),
                    Turn.snapshot[LESSON_SNAPSHOT_KEY].as_string().label("lesson_id"),
                    Conversation,
                )
                .join(Turn, Turn.conversation_id == VoiceSession.conversation_id)
                .join(Conversation, Conversation.id == Turn.conversation_id)
                .where(
                    VoiceSession.id == request.headers.get("x-session-id", ""),
                    Turn.id == body.turn_id,
                    Conversation.deleted_at.is_(None),
                )
            )
        ).first()
        if (
            row is None
            or not _session_is_active(row[0], request.headers.get("x-room-name"), allow_ended=False)
            or row.role != "user"
            or not secret_matches(request.headers.get("x-agent-secret", ""), config.agent_service_secret)
        ):
            # Fall back to the shared guard so 401/403/404 stay exactly as before.
            voice = await guard(request, db)
            turn = await db.get(Turn, body.turn_id)
            if not turn or turn.conversation_id != voice.conversation_id or turn.role != "user":
                raise HTTPException(404)
            conversation = await _live_conversation(db, turn.conversation_id)
            snapshot = turn.snapshot or {}
            expected_revision = snapshot.get("revision")
            model_request = snapshot.get("model_request")
            settings_revision = model_request.get("settings_revision") if isinstance(model_request, dict) else None
            turn_id = turn.id
            turn_conversation_id = turn.conversation_id
            request_id = turn.request_id
            text = turn.text
            asked_at = turn.created_at
            wordle_open = snapshot.get("wordle_open") is True
            lesson_id = snapshot.get(LESSON_SNAPSHOT_KEY)
        else:
            conversation = row[-1]
            expected_revision = row.expected_revision
            settings_revision = row.settings_revision
            turn_id = row.turn_id
            turn_conversation_id = row.turn_conversation_id
            request_id = row.request_id
            text = row.text
            asked_at = row.turn_created_at
            wordle_open = row.wordle_open is True
            lesson_id = row.lesson_id
        if not isinstance(expected_revision, int):
            expected_revision = conversation.revision
        if not isinstance(settings_revision, int):
            settings_row = await db.get(UserSetting, conversation.owner_id)
            settings_revision = settings_row.revision if settings_row is not None else 0
        inner = getattr(app.state, "ui_classifier", None)
        if inner is not None:
            inner = StoredClassifier(
                inner, app.state.classification_store, classification_key(turn_conversation_id, request_id)
            )
        classifier = _RecordingClassifier(inner)
        result = await handle_finalized_utterance(
            db,
            owner_id=conversation.owner_id,
            conversation_id=turn_conversation_id,
            request_id=command_request_id(turn_id),
            expected_revision=expected_revision,
            settings_revision=settings_revision,
            text=text,
            catalog=catalog,
            approved_voice_ids=approved_voice_ids,
            handlers=app.state.action_handlers,
            secret=secret,
            ui_classifier=classifier if classifier.inner is not None else None,
            wordle_enabled=config.wordle_enabled,
            # The turn's own frozen flag: Jev also gets the Wordle game question while the popup was open.
            wordle_open=config.wordle_enabled and wordle_open,
            temporary_memory_producer=config.temporary_memory_producer_enabled,
            asked_at=asked_at,
            # Tones ride on the persona (PERSONA_ENABLED): the tone rows and Jev's tone family exist only then.
            tones_enabled=config.persona_enabled,
            # The turn's own frozen lesson: only then are the stop rows read and Jev asked about stopping.
            lesson_active=config.lessons_enabled and isinstance(lesson_id, str),
        )
        return {
            "command": result.model_dump(mode="json") if result is not None else None,
            # The one classification of this turn, shared with the worker so it can force a memory tool.
            "memory_op": classifier.memory_op() if result is None else None,
        }


def _register_command_peek_route(app, *, config, database, guard):
    @app.post("/internal/agent/command/peek", response_model=CommandPeekResponse)
    async def peek_command(body: CommandInput, request: Request, db: AsyncSession = Depends(database)):
        """Read-only: Jev's memory choice for a turn whose classification turn/start already started.

        Applies nothing and starts nothing. ``/internal/agent/command`` stays the one place a command is applied and
        the authority on ``memory_op`` (it drops it when the turn is a command); the worker uses this answer only to
        start a held model call early, and keeps it only when ``/command`` later names the same tool. A turn with no
        early classification, or one that takes longer than ``PEEK_WAIT_SECONDS``, answers no choice.

        ``answer`` is Jev's yes/no/other from the same classification, for the worker's own memory question (consent,
        clarify) when its exact words miss ("yeah sure"). It answers nothing when Jev also heard a specific request.
        """
        _, _, turn = await _tool_turn(guard, config, db, request, body.turn_id)
        if turn.role != "user":
            raise HTTPException(404)
        # A lesson turn's early classification also asked the lesson question; take it with the same flag.
        lesson_active = config.lessons_enabled and turn_in_lesson(turn)
        task = app.state.classification_store.take(
            classification_key(turn.conversation_id, turn.request_id),
            turn.text or "",
            **({"lesson_active": True} if lesson_active else {}),
        )
        if task is None:
            return {"memory_op": None, "answer": None}
        # Nothing else is read: give the pooled connection back before waiting on Jev, so a peek never holds one.
        await db.rollback()
        try:
            # Shielded: a cancelled peek must not cancel the classification /command will reuse.
            result = await asyncio.wait_for(asyncio.shield(task), PEEK_WAIT_SECONDS)
        except TimeoutError:
            return {"memory_op": None, "answer": None}
        memory_op = None if result is None else result.memory_op
        plain = None if result is None or answered_family(result) is not None else result.answer
        return {
            "memory_op": None
            if memory_op is None
            else {"choice": memory_op.choice, "probability": memory_op.probability},
            "answer": None if plain is None else {"choice": plain.choice, "probability": plain.probability},
        }


class _RecordingClassifier:
    """Wraps the UI classifier so one Jev call per turn also yields ``memory_op``."""

    def __init__(self, inner) -> None:
        self.inner = inner
        self.result = None

    async def classify(
        self, *, request_id: str, instruction: str, wordle_open: bool = False, lesson_active: bool = False
    ):
        # The game and lesson questions are added only when asked, so classifiers without them keep working.
        extra = {"wordle_open": True} if wordle_open else {}
        if lesson_active:
            extra["lesson_active"] = True
        self.result = await self.inner.classify(request_id=request_id, instruction=instruction, **extra)
        return self.result

    def memory_op(self) -> dict | None:
        answer = None if self.result is None else self.result.memory_op
        if answer is None:
            return None
        return {"choice": answer.choice, "probability": answer.probability}


def _claim_replay(claim):
    if claim.kind == "completed":
        return claim.result or {}
    if claim.kind == "pending":
        raise HTTPException(409, detail={"code": "TOOL_OPERATION_IN_PROGRESS"})
    if claim.kind == "failed":
        return claim.result or {"error": claim.error_code or "TOOL_OPERATION_FAILED"}
    if claim.kind == "unknown":
        raise HTTPException(503, detail={"code": claim.error_code or "TOOL_OPERATION_UNKNOWN"})
    return None


async def _tool_turn(guard, config: Settings, db: AsyncSession, request: Request, turn_id: str):
    """The active session, its live conversation and the turn, in one joined read for the common case.

    Anything unusual (a wrong secret, an inactive session, a deleted conversation, a turn of another conversation)
    falls back to the guard, the live-conversation check and the turn read in that order, so every 401/403/404 stays
    exactly as before. Saves two database round trips on every tool call.
    """
    row = (
        await db.execute(
            select(VoiceSession, Conversation, Turn)
            .join(Conversation, Conversation.id == VoiceSession.conversation_id)
            .join(Turn, Turn.conversation_id == VoiceSession.conversation_id)
            .where(VoiceSession.id == request.headers.get("x-session-id", ""), Turn.id == turn_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if (
        row is None
        or not secret_matches(request.headers.get("x-agent-secret", ""), config.agent_service_secret)
        or not _session_is_active(row[0], request.headers.get("x-room-name"), allow_ended=False)
        or row[1].deleted_at is not None
    ):
        voice = await guard(request, db)
        conversation = await _live_conversation(db, voice.conversation_id)
        turn = await db.get(Turn, turn_id)
        if not turn or turn.conversation_id != voice.conversation_id:
            raise HTTPException(404)
        return voice, conversation, turn
    voice, conversation, turn = row
    return voice, conversation, turn


def _register_tool_routes(app, *, config, database, guard):
    @app.post("/internal/agent/tool/weather")
    async def agent_weather(body: WeatherInput, request: Request, db: AsyncSession = Depends(database)):
        _, _, turn = await _tool_turn(guard, config, db, request, body.turn_id)
        policy = (turn.snapshot or {}).get("weather_policy")
        decision = decide_weather_request(
            city=body.city,
            country=body.country,
            user_text=turn.text,
            included=location_evidence((policy or {}).get("included_locations", [])),
            excluded=location_evidence((policy or {}).get("excluded_locations", [])),
            # A snapshot without the frozen policy cannot say what was excluded: fail closed.
            evidence_known=isinstance(policy, dict),
        )
        try:
            claim = await claim_tool_operation(
                db,
                turn_id=body.turn_id,
                operation_key=body.request_id,
                name="get_current_weather",
                arguments={"city": body.city, "country": body.country},
            )
        except ToolOperationError as exc:
            raise HTTPException(exc.status, detail={"code": exc.code}) from exc

        replay = _claim_replay(claim)
        if replay is not None:
            return replay

        if not decision.allowed:
            # A refusal is recorded like a failed lookup: auditable, and a replay of the call stays refused.
            code = decision.reason or LOCATION_EXCLUDED
            refusal = weather_error_body(code)
            await fail_tool_operation(db, operation_key=body.request_id, error_code=code, result=refusal)
            await db.commit()
            return refusal

        # The claim is durable before any external effect.
        await db.commit()
        try:
            result = await get_current_weather(body.city, body.country)
        except WeatherError as exc:
            code = str(exc)
            error = weather_error_body(code, exc.places)
            state = terminal_state(code)
            if state is ToolOperationState.UNKNOWN:
                await unknown_tool_operation(db, operation_key=body.request_id, error_code=code)
            else:
                await fail_tool_operation(db, operation_key=body.request_id, error_code=code, result=error)
            await db.commit()
            return error
        except Exception:
            await unknown_tool_operation(db, operation_key=body.request_id, error_code="TOOL_DELIVERY_UNKNOWN")
            await db.commit()
            raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from None

        try:
            await complete_tool_operation(db, operation_key=body.request_id, result=result)
            await db.commit()
        except ToolOperationError as exc:
            await unknown_tool_operation(db, operation_key=body.request_id, error_code="TOOL_DELIVERY_UNKNOWN")
            await db.commit()
            raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from exc
        return result


async def _finish_tool_operation(db: AsyncSession, key: str, effect) -> dict:
    """Run the effect after the durable claim; record exactly one terminal state."""
    try:
        result = await effect()
    except MemoryCaptureError as exc:
        await db.rollback()
        await fail_tool_operation(db, operation_key=key, error_code=exc.code)
        await db.commit()
        return {"error": exc.code}
    except Exception:
        await db.rollback()
        await unknown_tool_operation(db, operation_key=key, error_code="TOOL_DELIVERY_UNKNOWN")
        await db.commit()
        raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from None
    try:
        await complete_tool_operation(db, operation_key=key, result=result)
        await db.commit()
    except ToolOperationError as exc:
        await unknown_tool_operation(db, operation_key=key, error_code="TOOL_DELIVERY_UNKNOWN")
        await db.commit()
        raise HTTPException(503, detail={"code": "TOOL_DELIVERY_UNKNOWN"}) from exc
    return result


async def _run_memory_tool(
    guard, config: Settings, db: AsyncSession, request: Request, body, name: str, arguments: dict, effect
):
    voice, conversation, turn = await _tool_turn(guard, config, db, request, body.turn_id)
    if turn.role != "user":
        raise HTTPException(404)
    try:
        claim = await claim_tool_operation(
            db, turn_id=body.turn_id, operation_key=body.request_id, name=name, arguments=arguments
        )
    except ToolOperationError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from exc
    replay = _claim_replay(claim)
    if replay is not None:
        return replay
    await db.commit()
    return await _finish_tool_operation(
        db, body.request_id, lambda: effect(conversation.owner_id, voice.conversation_id)
    )


async def _save_without_asking(db, config: Settings, embedder, proposed: dict, *, owner_id, conversation_id) -> dict:
    """The reply flow's shared ``auto`` save path; the observer uses the same service."""
    return await save_without_asking(
        db,
        embedder,
        proposed,
        owner_id=owner_id,
        conversation_id=conversation_id,
        secret=_memory_secret(config),
    )


async def _clear_for_background_save(db, proposed: dict, *, owner_id, conversation_id, secret: str, mode: str) -> dict:
    """Run the automatic-save checks now; when they pass, answer ``saving`` and leave the commit to ``memory/save``.

    The checks are the ones the synchronous save runs, so a fact that would be asked about is still asked about now.
    The token is the worker's handle for the commit; the model only ever reads ``message``.
    """
    # The mode was read at the start of this request; ``memory/save`` reads it again before it writes.
    blocked = await auto_save_blocked(
        db, proposed, owner_id=owner_id, conversation_id=conversation_id, secret=secret, mode=mode
    )
    if blocked is not None:
        return blocked
    return {
        "status": "saving",
        "token": proposed["proposal"]["token"],
        "spoken": SAVING_LINE,
        "message": SAVING_NOTE,
    }


def _register_memory_tool_routes(app, *, config: Settings, database, guard, embedder):
    """Model-facing memory tools. Propose asks, except in ``auto`` mode where the policy may save at once."""
    secret = _memory_secret(config)

    @app.post("/internal/agent/tool/memory-propose")
    async def agent_memory_propose(body: MemoryProposeInput, request: Request, db: AsyncSession = Depends(database)):
        async def effect(owner_id, conversation_id):
            mode = await load_effective_memory_mode(db, conversation_id)
            if mode == "off":
                return {"status": "rejected", "error": "MEMORY_OFF", "message": MEMORY_OFF_NOTE}
            if classify_sensitivity(body.fact) is Sensitivity.CREDENTIAL:
                # Never record it as a proposal: that would store the text we promise not to keep.
                return {"status": "rejected", "error": "MEMORY_SENSITIVE", "message": SENSITIVE_TOOL_NOTE}
            if config.web_search_enabled and await turn_searched_web(db, body.turn_id):
                return {"status": "rejected", "error": "MEMORY_FROM_WEB", "message": WEB_MEMORY_NOTE}
            result = await memory_propose_tool(
                db,
                owner_id=owner_id,
                conversation_id=conversation_id,
                turn_id=body.turn_id,
                fact=body.fact,
                secret=secret,
            )
            if result.get("status") == "proposed" and mode == "auto":
                if body.background_save:
                    return await _clear_for_background_save(
                        db, result, owner_id=owner_id, conversation_id=conversation_id, secret=secret, mode=mode
                    )
                return await _save_without_asking(
                    db, config, embedder, result, owner_id=owner_id, conversation_id=conversation_id
                )
            return result

        return await _run_memory_tool(guard, config, db, request, body, "memory_propose", {"fact": body.fact}, effect)

    @app.post("/internal/agent/tool/memory-forget")
    async def agent_memory_forget(body: MemoryForgetInput, request: Request, db: AsyncSession = Depends(database)):
        topic = body.topic or body.query
        scope = "topic" if body.query and not body.topic else body.scope

        async def effect(owner_id, conversation_id):
            return await memory_forget_tool(
                db,
                owner_id=owner_id,
                conversation_id=conversation_id,
                request_id=body.request_id,
                topic=topic,
                scope=scope,
                secret=secret,
            )

        return await _run_memory_tool(
            guard,
            config,
            db,
            request,
            body,
            "memory_forget",
            {"topic": topic, "scope": scope},
            effect,
        )

    @app.post("/internal/agent/tool/memory-recall")
    async def agent_memory_recall(body: MemoryQueryInput, request: Request, db: AsyncSession = Depends(database)):
        async def effect(owner_id, conversation_id):
            return await memory_recall_tool(db, owner_id=owner_id, conversation_id=conversation_id, query=body.query)

        return await _run_memory_tool(guard, config, db, request, body, "memory_recall", {"query": body.query}, effect)
