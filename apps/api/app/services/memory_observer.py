"""Background Jev observer for Automatic memory mode.

After a finalized user turn, Jev rates whether the turn states a lasting fact, its sensitivity tier and whether it
retracts an earlier fact.  The server then saves, asks or skips.  The observer runs off the reply path, behind a
default-off flag, and every ordinary failure is a quiet no-op.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Final, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.memory_observer import (
    MAX_OBSERVER_CHARS,
    ObserverAnswers,
    build_observer_request,
    observer_plan,
    parse_observer_response,
)
from app.domain.memory_policy import Decision, Sensitivity, classify_sensitivity, combine, has_long_number
from app.infrastructure.database import ContextOperation, Conversation, MemoryWriteRequest, ToolCall, Turn
from app.services.budget import reserve
from app.services.memory_mode import load_effective_memory_mode
from app.services.memory_producer import MEMORY_PRODUCER_PROVIDER
from app.services.memory_save import save_without_asking
from app.services.memory_tools import memory_propose_tool
from app.services.titles import (
    DEEPSEEK_TITLE_MODEL,
    DEEPSEEK_TITLE_URL,
    _message_content,
)

MAX_OBSERVER_FACT_CHARS: Final = 200
OBSERVER_FACT_TIMEOUT_SECONDS: Final = 8.0
# The names the worker memory-tool routes record in ``tool_calls`` (see ``_run_memory_tool`` callers).
MEMORY_TOOL_NAMES: Final = ("memory_propose", "memory_forget", "memory_recall")
KEY_PREFIX: Final = "memobs:"

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "Extract at most one durable personal fact about the speaker from the user's turn. "
    'Return only JSON of the form {"fact": "..."} with a single plain statement of at most 200 characters. '
    "Use only the user's turn, never the assistant's reply. "
    "Never include credentials, passwords, tokens, identity or card numbers, phone numbers or email addresses. "
    'If there is no durable fact, return {"fact": ""}.'
)


class ObserverJev(Protocol):
    async def ask(self, request_id: str, body: dict) -> dict | None: ...


def parse_observer_fact_content(content: object) -> str | None:
    """Strictly read the model's JSON; anything malformed produces no fact."""
    if not isinstance(content, str):
        return None
    try:
        payload = json.loads(content)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    fact = payload.get("fact")
    if not isinstance(fact, str):
        return None
    cleaned = fact.strip()
    if not cleaned or len(cleaned) > MAX_OBSERVER_FACT_CHARS:
        return None
    return cleaned


def build_observer_fact_messages(user_text: str) -> list[dict[str, str]]:
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": f"User: {user_text[:MAX_OBSERVER_CHARS]}"},
    ]


async def fetch_observer_fact(
    user_text: str,
    *,
    api_key: str,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = OBSERVER_FACT_TIMEOUT_SECONDS,
) -> str | None:
    """Ask the title model once for one JSON fact; any provider or parse failure is no fact."""
    if not api_key.strip() or not user_text.strip():
        return None
    payload: dict[str, object] = {
        "model": DEEPSEEK_TITLE_MODEL,
        "messages": build_observer_fact_messages(user_text),
        "temperature": 0,
        "max_tokens": 200,
        "thinking": {"type": "disabled"},
        "stream": False,
    }
    try:
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
                response = await client.post(
                    DEEPSEEK_TITLE_URL,
                    headers={"authorization": f"Bearer {api_key}"},
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()
    except (TimeoutError, httpx.HTTPError, ValueError):
        return None
    return parse_observer_fact_content(_message_content(data))


def observer_key(turn_id: str) -> str:
    return f"{KEY_PREFIX}{turn_id}"[:100]


def turn_armed_memory_proposal(turn: Turn) -> bool:
    """Whether turn start already armed a spoken "should I remember?" proposal for this turn.

    That question is the user's to answer; the observer must never save the fact behind it.
    """
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return isinstance(snapshot.get("memory_proposal"), dict)


async def turn_has_memory_tool_call(db: AsyncSession, turn_id: str) -> bool:
    """Whether the reply path already recorded a memory tool call for this user turn."""
    return (
        await db.scalar(
            select(ToolCall.id).where(ToolCall.turn_id == turn_id, ToolCall.name.in_(MEMORY_TOOL_NAMES)).limit(1)
        )
    ) is not None


async def _already_observed(db: AsyncSession, owner_id: str, key: str) -> bool:
    """One observer write per turn, using the journal/proposal idempotency keys already in the write path."""
    journal = await db.scalar(
        select(ContextOperation.id).where(
            ContextOperation.owner_id == owner_id,
            ContextOperation.idempotency_key == key,
        )
    )
    if journal is not None:
        return True
    proposal = await db.scalar(
        select(MemoryWriteRequest.id).where(
            MemoryWriteRequest.owner_id == owner_id,
            MemoryWriteRequest.request_key == key,
        )
    )
    return proposal is not None


async def _eligible(
    sessions: async_sessionmaker[AsyncSession], *, conversation_id: str, owner_id: str, turn_id: str, key: str
) -> bool:
    """The conversation and user turn still belong to the owner, mode is ``auto`` and this turn is unwritten."""
    async with sessions() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.deleted_at is not None or conversation.owner_id != owner_id:
            return False
        turn = await db.get(Turn, turn_id)
        if turn is None or turn.conversation_id != conversation_id or turn.role != "user":
            return False
        if turn_armed_memory_proposal(turn):
            return False
        if await _already_observed(db, owner_id, key):
            return False
        return await load_effective_memory_mode(db, conversation_id) == "auto"


async def _jev_answers(jev: ObserverJev, key: str, user_text: str) -> ObserverAnswers | None:
    try:
        return parse_observer_response(await jev.ask(key, build_observer_request(user_text)))
    except Exception:
        logger.warning("memory observer skipped: JEV_FAILURE")
        return None


async def _extract(
    sessions: async_sessionmaker[AsyncSession],
    *,
    user_text: str,
    floor: Sensitivity,
    answers: ObserverAnswers | None,
    deepseek_api_key: str,
    budget_limit: int,
    reserve_budget: bool,
    transport: httpx.AsyncBaseTransport | None,
    timeout: float,
) -> tuple[str, Decision] | None:
    if not deepseek_api_key.strip():
        return None
    if reserve_budget:
        try:
            async with sessions() as db:
                await reserve(db, MEMORY_PRODUCER_PROVIDER, units=1, limit=budget_limit)
        except ValueError:
            logger.info("memory observer skipped: BUDGET")
            return None
    fact = await fetch_observer_fact(user_text, api_key=deepseek_api_key, transport=transport, timeout=timeout)
    if fact is None:
        return None
    plan = observer_plan("auto", combine(floor, classify_sensitivity(fact)), answers, explicit=False)
    return (fact, plan) if plan is not Decision.SKIP else None


async def _write(
    sessions: async_sessionmaker[AsyncSession],
    *,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    key: str,
    fact: str,
    plan: Decision,
    embedder,
    secret: str,
) -> None:
    async with sessions() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.deleted_at is not None or conversation.owner_id != owner_id:
            return
        if await load_effective_memory_mode(db, conversation_id) != "auto":
            return
        if await _already_observed(db, owner_id, key):
            return
        proposed = await memory_propose_tool(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            fact=fact,
            secret=secret,
            confirmation_id=key,
        )
        if proposed.get("status") != "proposed" or plan is not Decision.SAVE:
            return
        await save_without_asking(
            db,
            embedder,
            proposed,
            owner_id=owner_id,
            conversation_id=conversation_id,
            secret=secret,
            idempotency_key=key,
        )


async def _observe(
    sessions: async_sessionmaker[AsyncSession],
    *,
    jev: ObserverJev | None,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    user_text: str,
    deepseek_api_key: str,
    budget_limit: int,
    embedder,
    secret: str,
    reserve_budget: bool,
    deepseek_transport: httpx.AsyncBaseTransport | None,
    deepseek_timeout: float,
) -> None:
    if jev is None or not secret:
        return
    key = observer_key(turn_id)
    if not await _eligible(sessions, conversation_id=conversation_id, owner_id=owner_id, turn_id=turn_id, key=key):
        return
    floor = classify_sensitivity(user_text)
    if floor is Sensitivity.CREDENTIAL or has_long_number(user_text) or len(user_text) > MAX_OBSERVER_CHARS:
        return
    answers = await _jev_answers(jev, key, user_text)
    if observer_plan("auto", floor, answers, explicit=False) is Decision.SKIP:
        return
    extracted = await _extract(
        sessions,
        user_text=user_text,
        floor=floor,
        answers=answers,
        deepseek_api_key=deepseek_api_key,
        budget_limit=budget_limit,
        reserve_budget=reserve_budget,
        transport=deepseek_transport,
        timeout=deepseek_timeout,
    )
    if extracted is None:
        return
    fact, plan = extracted
    await _write(
        sessions,
        conversation_id=conversation_id,
        owner_id=owner_id,
        turn_id=turn_id,
        key=key,
        fact=fact,
        plan=plan,
        embedder=embedder,
        secret=secret,
    )


async def run_memory_observer(
    sessions: async_sessionmaker[AsyncSession],
    *,
    jev: ObserverJev | None,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    user_text: str,
    deepseek_api_key: str,
    budget_limit: int,
    embedder,
    secret: str,
    reserve_budget: bool = True,
    deepseek_transport: httpx.AsyncBaseTransport | None = None,
    deepseek_timeout: float = OBSERVER_FACT_TIMEOUT_SECONDS,
) -> None:
    """Background boundary: every ordinary failure is one quiet log line, never an exception."""
    try:
        await _observe(
            sessions,
            jev=jev,
            conversation_id=conversation_id,
            owner_id=owner_id,
            turn_id=turn_id,
            user_text=user_text,
            deepseek_api_key=deepseek_api_key,
            budget_limit=budget_limit,
            embedder=embedder,
            secret=secret,
            reserve_budget=reserve_budget,
            deepseek_transport=deepseek_transport,
            deepseek_timeout=deepseek_timeout,
        )
    except Exception as exc:  # noqa: BLE001 - fire-and-forget boundary must never escape
        logger.warning(
            "memory observer skipped: %s",
            type(exc).__name__,
            extra={"conversation_id": conversation_id, "turn_id": turn_id, "owner_id": owner_id},
        )


__all__ = [
    "build_observer_fact_messages",
    "fetch_observer_fact",
    "parse_observer_fact_content",
    "run_memory_observer",
    "turn_armed_memory_proposal",
    "turn_has_memory_tool_call",
]
