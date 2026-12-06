"""Background Jev observer for Automatic memory mode.

After a finalized user turn the voice worker calls ``POST /internal/agent/memory/observe`` in the background. Jev rates
whether the turn states a lasting fact, its sensitivity tier and whether it retracts an earlier fact; the server then
saves, asks or skips. A save returns the journalled change, which the worker publishes so the app shows "Remembered"
with Undo. It runs off the reply path, behind a default-off flag, and every ordinary failure is a quiet no-op.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Final, Protocol

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.commands import is_app_command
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
from app.services.lesson_reviews import turn_in_review
from app.services.lessons import turn_in_lesson
from app.services.memory import MemoryService
from app.services.memory_capture import MemoryCaptureError, decided_proposal_token
from app.services.memory_mode import load_effective_memory_mode
from app.services.memory_producer import MEMORY_PRODUCER_PROVIDER
from app.services.memory_replacement import ReplacementVerdict, decide_replacement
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
    "Extract at most one durable personal fact about the speaker or someone in their life from the user's turn. "
    'Write it in the first person, exactly as the speaker would say it, for example "I like green tea" or '
    '"My name is Sam"; never write "the speaker", "the user" or "they". '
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


def reply_key(turn_id: str) -> str:
    """The request id ``turn/finalize`` gives the assistant reply to a user turn."""
    return "reply:" + turn_id


def turn_armed_memory_proposal(turn: Turn) -> bool:
    """Whether turn start armed a spoken "should I remember?" proposal for this turn.

    That question is the user's to answer; the observer must never save the fact behind it.
    """
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return isinstance(snapshot.get("memory_proposal"), dict)


# Turn start sets this in the user turn's snapshot when the prompt told the model to leave facts mentioned in
# passing to this observer (``persona.AUTOMATIC_MEMORY_RULE``). Absent otherwise, so other snapshots are unchanged.
AUTOMATIC_MEMORY_SNAPSHOT_KEY: Final = "automatic_memory_rule"


def turn_left_facts_to_observer(turn: Turn) -> bool:
    """Whether this turn's prompt left facts mentioned in passing to the observer instead of the save tool."""
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return snapshot.get(AUTOMATIC_MEMORY_SNAPSHOT_KEY) is True


def turn_in_wordle(turn: Turn) -> bool:
    """Wordle mode forces memory off: a guess such as "crane" is never a fact about the user."""
    snapshot = turn.snapshot if isinstance(turn.snapshot, dict) else {}
    return snapshot.get("wordle_open") is True


async def turn_has_memory_tool_call(db: AsyncSession, turn_id: str) -> bool:
    """Whether the reply path already handled memory for this user turn.

    A save the tool refused (``rejected``: already saved, not rememberable, sensitive) changed nothing, so it does not
    count: the model may have re-sent an older fact ("I live in Dubai" on the turn "I also really like espresso",
    hosted 3 Dec), and the observer is then the only thing that keeps the new one. Its own Jev and credential checks
    still apply. Every other memory tool call (a save in progress, a forget, a recall) still skips the turn.
    """
    rows = (
        await db.execute(
            select(ToolCall.name, ToolCall.result).where(
                ToolCall.turn_id == turn_id, ToolCall.name.in_(MEMORY_TOOL_NAMES)
            )
        )
    ).all()
    return any(not _refused_save(name, result) for name, result in rows)


def _refused_save(name: str, result: object) -> bool:
    return name == "memory_propose" and isinstance(result, dict) and result.get("status") == "rejected"


async def _reply_status(db: AsyncSession, conversation_id: str, turn_id: str) -> str | None:
    return await db.scalar(
        select(Turn.status).where(Turn.conversation_id == conversation_id, Turn.request_id == reply_key(turn_id))
    )


async def _reply_allows_observation(db: AsyncSession, conversation_id: str, turn: Turn) -> bool:
    """A turn whose reply finished normally is observed. An interrupted reply is observed only when the turn's prompt
    left facts to this observer: no save tool ran for them, so nothing else would keep them. A failed reply never is:
    that is also how the worker closes an early turn it did not adopt, whose transcript was superseded."""
    status = await _reply_status(db, conversation_id, turn.id)
    if status == "completed":
        return True
    return status == "interrupted" and turn_left_facts_to_observer(turn)


async def _forget_asked_since(db: AsyncSession, conversation_id: str, turn: Turn) -> bool:
    """Whether a later turn in this chat already called the forget tool.

    An interrupted reply is usually a barge-in, and the next words are often "no, forget that". If that forget ran
    before this save, it found nothing to hide, so saving now would keep what the user just took back.
    """
    later_forget = await db.scalar(
        select(ToolCall.id)
        .join(Turn, Turn.id == ToolCall.turn_id)
        .where(
            Turn.conversation_id == conversation_id,
            Turn.created_at > turn.created_at,
            ToolCall.name == "memory_forget",
        )
        .limit(1)
    )
    return later_forget is not None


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


async def _eligible_text(
    sessions: async_sessionmaker[AsyncSession], *, conversation_id: str, owner_id: str, turn_id: str, key: str
) -> str | None:
    """The user turn's text when the observer may act on it, else ``None``.

    The chat and turn still belong to the owner; the reply completed; the turn was not a command, a Wordle guess, a
    turn with a spoken proposal or one whose reply already used a memory tool; mode is ``auto``; and this turn was not
    observed before.
    """
    async with sessions() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.deleted_at is not None or conversation.owner_id != owner_id:
            return None
        turn = await db.get(Turn, turn_id)
        if turn is None or turn.conversation_id != conversation_id or turn.role != "user":
            return None
        # A Wordle guess or an answer to a lesson's check question is never a fact about the user.
        if turn_armed_memory_proposal(turn) or turn_in_wordle(turn) or turn_in_lesson(turn) or turn_in_review(turn):
            return None
        if is_app_command(turn.text):
            return None
        if not await _reply_allows_observation(db, conversation_id, turn):
            return None
        if await turn_has_memory_tool_call(db, turn_id):
            return None
        if await _already_observed(db, owner_id, key):
            return None
        if await load_effective_memory_mode(db, conversation_id) != "auto":
            return None
        return turn.text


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
    # DeepSeek words the fact Jev found; no regex decides or rewrites it (owner, 2 Dec).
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
    plan = observer_plan("auto", combine(floor, classify_sensitivity(fact, jev_checked=True)), answers, explicit=False)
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
    verdict: ReplacementVerdict,
    embedder,
    secret: str,
) -> dict | None:
    """Propose under the observer key; a SAVE commits it and returns the change the app shows with Undo.

    ``verdict`` is Jev's answer on which saved fact, if any, the new one replaces; it is signed into the proposal so
    the save replaces exactly that one (or none).
    """
    async with sessions() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.deleted_at is not None or conversation.owner_id != owner_id:
            return None
        if await load_effective_memory_mode(db, conversation_id) != "auto":
            return None
        if await _already_observed(db, owner_id, key):
            return None
        # Checked here, after the Jev and DeepSeek wait, because that wait is when the user's next words land.
        turn = await db.get(Turn, turn_id)
        if (
            turn is None
            or await _reply_status(db, conversation_id, turn_id) == "interrupted"
            and await _forget_asked_since(db, conversation_id, turn)
        ):
            return None
        proposed = await memory_propose_tool(
            db,
            owner_id=owner_id,
            conversation_id=conversation_id,
            turn_id=turn_id,
            fact=fact,
            secret=secret,
            confirmation_id=key,
            retire_pending=False,
            judged=True,
        )
        if proposed.get("status") != "proposed" or plan is not Decision.SAVE:
            return None
        proposal = proposed["proposal"]
        proposed = {
            **proposed,
            "proposal": {
                **proposal,
                "token": decided_proposal_token(
                    proposal["token"],
                    secret,
                    owner_id,
                    conversation_id,
                    replace_id=verdict.replace_id,
                    replace_version=verdict.replace_version,
                ),
            },
        }
        saved = await save_without_asking(
            db,
            embedder,
            proposed,
            owner_id=owner_id,
            conversation_id=conversation_id,
            secret=secret,
            idempotency_key=key,
        )
        change = saved.get("change")
        return change if isinstance(change, dict) else None


async def _observe(
    sessions: async_sessionmaker[AsyncSession],
    *,
    jev: ObserverJev | None,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    deepseek_api_key: str,
    budget_limit: int,
    embedder,
    secret: str,
    reserve_budget: bool,
    deepseek_transport: httpx.AsyncBaseTransport | None,
    deepseek_timeout: float,
) -> dict | None:
    if jev is None or not secret:
        return None
    key = observer_key(turn_id)
    user_text = await _eligible_text(
        sessions, conversation_id=conversation_id, owner_id=owner_id, turn_id=turn_id, key=key
    )
    if user_text is None:
        return None
    floor = classify_sensitivity(user_text, jev_checked=True)
    if floor is Sensitivity.CREDENTIAL or has_long_number(user_text) or len(user_text) > MAX_OBSERVER_CHARS:
        return None
    answers = await _jev_answers(jev, key, user_text)
    if observer_plan("auto", floor, answers, explicit=False) is Decision.SKIP:
        return None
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
        return None
    fact, plan = extracted
    # Jev compares the fact with the closest saved ones now, outside any database transaction.
    verdict = await decide_replacement(
        jev,
        MemoryService(sessions, embedder),
        owner_id=owner_id,
        conversation_id=conversation_id,
        fact=fact,
        request_id=key,
    )
    if verdict is None:
        return None
    try:
        return await _write(
            sessions,
            conversation_id=conversation_id,
            owner_id=owner_id,
            turn_id=turn_id,
            key=key,
            fact=fact,
            plan=plan,
            verdict=verdict,
            embedder=embedder,
            secret=secret,
        )
    except MemoryCaptureError as exc:
        # The fact Jev compared against changed meanwhile, or the save refused: nothing is saved, quietly.
        logger.info("memory observer skipped: %s", exc.code)
        return None


async def run_memory_observer(
    sessions: async_sessionmaker[AsyncSession],
    *,
    jev: ObserverJev | None,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    deepseek_api_key: str,
    budget_limit: int,
    embedder,
    secret: str,
    reserve_budget: bool = True,
    deepseek_transport: httpx.AsyncBaseTransport | None = None,
    deepseek_timeout: float = OBSERVER_FACT_TIMEOUT_SECONDS,
) -> dict | None:
    """Observe one finalized user turn; returns the saved change for the app, or ``None``.

    Every ordinary failure is one quiet log line and ``None``, never an exception.
    """
    try:
        return await _observe(
            sessions,
            jev=jev,
            conversation_id=conversation_id,
            owner_id=owner_id,
            turn_id=turn_id,
            deepseek_api_key=deepseek_api_key,
            budget_limit=budget_limit,
            embedder=embedder,
            secret=secret,
            reserve_budget=reserve_budget,
            deepseek_transport=deepseek_transport,
            deepseek_timeout=deepseek_timeout,
        )
    except Exception as exc:  # noqa: BLE001 - the observer must never fail the worker's request
        logger.warning(
            "memory observer skipped: %s",
            type(exc).__name__,
            extra={"conversation_id": conversation_id, "turn_id": turn_id, "owner_id": owner_id},
        )
        return None


__all__ = [
    "build_observer_fact_messages",
    "fetch_observer_fact",
    "parse_observer_fact_content",
    "run_memory_observer",
    "AUTOMATIC_MEMORY_SNAPSHOT_KEY",
    "turn_armed_memory_proposal",
    "turn_left_facts_to_observer",
    "turn_has_memory_tool_call",
    "turn_in_wordle",
]
