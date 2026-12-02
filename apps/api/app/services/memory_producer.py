"""Background producer of conversation-scoped (temporary) facts.

Temporary memory is the key facts of one conversation, saved automatically with no consent step. This module runs
after a finalized assistant reply, off the reply path, and writes only through
:func:`app.services.temporary_memory.write_temporary_fact`. That writer owns the safety floor, permanent dedupe,
idempotency and the per-chat cap. The producer never writes a permanent memory and never changes the chat's mode.

One small JSON call asks the same DeepSeek model used for titles for at most three facts. Jev's option-only
classifier does not fit a free-form keep/skip decision, so it is not called here. Every failure (missing key,
timeout, malformed JSON, budget exhaustion, deleted chat) is a quiet no-op.

Only the user's own recent turns are sent, and a fact must read in the first person ("My name is Sam"), the same
wording the observer and an explicit save use. A third-person fact ("The user is called Sam") would be a near
duplicate of the observer's permanent save that the subject slots do not recognise, and an assistant line is not
something the user said.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Final

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.domain.budget import MEMORY_PRODUCER_DAILY_UNITS
from app.infrastructure.database import Conversation, Turn
from app.services.budget import reserve
from app.services.temporary_memory import (
    MAX_TEMPORARY_CHARS,
    TemporaryFactResult,
    write_temporary_fact,
)
from app.services.titles import (
    DEEPSEEK_TITLE_MODEL,
    DEEPSEEK_TITLE_URL,
    _message_content,
)

MAX_FACTS: Final = 3
MAX_SOURCE_TURNS: Final = 3
MAX_SOURCE_CHARS: Final = 2_000
PRODUCER_TIMEOUT_SECONDS: Final = 8.0
MEMORY_PRODUCER_PROVIDER: Final = "memory_producer"

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = (
    "Extract at most 3 facts the user stated about themselves, their life or their day in these user messages. "
    "Include details that matter only today or only in this conversation, such as what they ate, how they feel, "
    "where they are, or what they are doing or planning; keep time words as said, for example "
    '"I had an egg for breakfast today". '
    "Skip greetings, questions, requests and commands: only the user's own statements of fact count. "
    'Return only JSON of the form {"facts": ["..."]}. '
    'Write each fact in the first person, exactly as the user would say it, for example "My name is Sam" or '
    '"I live in Benghazi"; never write "the user", "the speaker", "they" or the user\'s name in the third person. '
    "Each fact is one plain statement of at most 200 characters, taken only from what the user said. "
    "Never include credentials, passwords, tokens, identity or card numbers, phone numbers or email addresses. "
    'If there are no such facts, return {"facts": []}.'
)

# A Latin-script fact must carry one of these words; another script is left to the prompt and the writer's floor.
# "I'm" and "I've" match on their "I"; "us" is left out because "the US" is not a person.
_FIRST_PERSON = re.compile(r"\b(?:i|me|my|mine|myself|we|our|ours)\b", re.IGNORECASE)
_LATIN_LETTER = re.compile(r"[A-Za-z]")


def is_first_person(fact: str) -> bool:
    """Whether a fact reads as the user's own words; a third-person rewording is dropped, never written."""
    if _LATIN_LETTER.search(fact) is None:
        return True
    return _FIRST_PERSON.search(fact) is not None


def parse_facts_content(content: object) -> list[str]:
    """Strictly read the model's JSON; anything malformed produces no facts."""
    if not isinstance(content, str):
        return []
    try:
        payload = json.loads(content)
    except (TypeError, ValueError):
        return []
    if not isinstance(payload, dict):
        return []
    raw_facts = payload.get("facts")
    if not isinstance(raw_facts, list):
        return []
    selected = raw_facts[:MAX_FACTS]
    if not all(
        isinstance(fact, str) and fact.strip() and len(fact.strip()) <= MAX_TEMPORARY_CHARS for fact in selected
    ):
        return []
    return [fact.strip() for fact in selected if is_first_person(fact.strip())]


def _bounded(text: str) -> str:
    return text[:MAX_SOURCE_CHARS]


def build_facts_messages(turns: list[Turn]) -> list[dict[str, str]]:
    """One ``User:`` line per user turn; an assistant turn is never sent, so a fact cannot come from a reply."""
    lines = [f"User: {_bounded(turn.text)}" for turn in turns if turn.role == "user"]
    return [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": "\n".join(lines)},
    ]


async def fetch_temporary_facts(
    turns: list[Turn],
    *,
    api_key: str,
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = PRODUCER_TIMEOUT_SECONDS,
) -> list[str]:
    """Ask the title model once for JSON facts; any provider or parse failure is an empty list."""
    if not api_key.strip() or not turns:
        return []
    payload: dict[str, object] = {
        "model": DEEPSEEK_TITLE_MODEL,
        "messages": build_facts_messages(turns),
        "temperature": 0,
        "max_tokens": 400,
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
        return []
    return parse_facts_content(_message_content(data))


async def _source_turns(
    sessions: async_sessionmaker[AsyncSession],
    *,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
) -> list[Turn] | None:
    """The bounded recent user turns, or ``None`` when the chat is gone/foreign or the turn does not belong to it."""
    async with sessions() as db:
        conversation = await db.get(Conversation, conversation_id)
        if conversation is None or conversation.owner_id != owner_id or conversation.deleted_at is not None:
            return None
        recent = list(
            (
                await db.scalars(
                    select(Turn)
                    .where(Turn.conversation_id == conversation_id, Turn.role == "user")
                    .order_by(Turn.created_at.desc(), Turn.id.desc())
                    .limit(MAX_SOURCE_TURNS)
                )
            ).all()
        )
        current = await db.get(Turn, turn_id)
        if current is None or current.conversation_id != conversation_id or current.role != "assistant":
            return None

    recent.reverse()
    return recent


async def produce_temporary_facts(
    sessions: async_sessionmaker[AsyncSession],
    *,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    user_text: str | None = None,
    assistant_text: str | None = None,
    api_key: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
    timeout: float = PRODUCER_TIMEOUT_SECONDS,
    reserve_budget: bool = True,
    budget_limit: int = MEMORY_PRODUCER_DAILY_UNITS,
) -> list[TemporaryFactResult]:
    """Produce and write the facts of one finalized reply; never raises for ordinary failures."""
    turns = await _source_turns(
        sessions,
        conversation_id=conversation_id,
        owner_id=owner_id,
        turn_id=turn_id,
    )
    if turns is None:
        return []
    if reserve_budget:
        try:
            async with sessions() as db:
                await reserve(db, MEMORY_PRODUCER_PROVIDER, units=1, limit=budget_limit)
        except ValueError:
            return []
    facts = await fetch_temporary_facts(turns, api_key=api_key, transport=transport, timeout=timeout)
    results = []
    for fact in facts:
        results.append(
            await write_temporary_fact(
                sessions,
                owner_id=owner_id,
                conversation_id=conversation_id,
                turn_id=turn_id,
                text=fact,
                subject=None,
            )
        )
    return results


async def run_temporary_memory_producer(
    sessions: async_sessionmaker[AsyncSession],
    *,
    conversation_id: str,
    owner_id: str,
    turn_id: str,
    user_text: str | None = None,
    assistant_text: str | None = None,
    api_key: str = "",
    budget_limit: int = MEMORY_PRODUCER_DAILY_UNITS,
) -> None:
    """Background boundary: open its own sessions and never let an error reach the reply path."""
    try:
        await produce_temporary_facts(
            sessions,
            conversation_id=conversation_id,
            owner_id=owner_id,
            turn_id=turn_id,
            user_text=user_text,
            assistant_text=assistant_text,
            api_key=api_key,
            budget_limit=budget_limit,
        )
    except Exception:  # noqa: BLE001 - fire-and-forget boundary must never escape
        logger.exception(
            "temporary memory producer failed",
            extra={"conversation_id": conversation_id, "turn_id": turn_id, "owner_id": owner_id},
        )
