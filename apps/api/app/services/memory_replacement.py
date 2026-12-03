"""Jev decides whether a new fact replaces a saved one (owner, 2 Dec: Jev decides, regex only guards).

The background save finds the owner's closest saved facts with the ordinary recall search and asks Jev, in one
request, one yes/no question per candidate: "does the new fact replace this one?". Only a "yes" replaces; otherwise
every saved fact is kept next to the new one ("I like espresso" no longer replaces "I prefer tea"). The verdict is
signed into the proposal, so the save path uses that target instead of the regex subject slot.

It runs after the reply, before the save opens its transaction: no Jev call ever happens inside a database
transaction. Any failure (search, Jev, an invalid answer) is "undecided", and the caller saves nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy import select

from app.domain.memory_observer import (
    MAX_REPLACEMENT_CANDIDATES,
    build_replacement_request,
    parse_replacement_response,
)
from app.infrastructure.database import Memory
from app.services.context_operations import keyword_search
from app.services.memory import MemoryService

logger = logging.getLogger(__name__)


class ReplacementJev(Protocol):
    async def ask(self, request_id: str, body: dict) -> dict | None: ...


@dataclass(frozen=True)
class ReplacementVerdict:
    """The saved fact the new one replaces (``replace_id``/``replace_version``), or both ``None`` to keep all."""

    replace_id: str | None = None
    replace_version: int | None = None


KEEP_ALL = ReplacementVerdict()


@dataclass(frozen=True)
class SavedFact:
    """One saved fact Jev compares the new fact with."""

    id: str
    content: str
    version: int


def _interleave(*lists: list[SavedFact]) -> list[SavedFact]:
    """Alternate between the searches, closest first, without repeats."""
    merged: dict[str, SavedFact] = {}
    for index in range(max((len(items) for items in lists), default=0)):
        for items in lists:
            if index < len(items):
                merged.setdefault(items[index].id, items[index])
    return list(merged.values())


async def closest_saved_facts(
    memory_service: MemoryService, *, owner_id: str, conversation_id: str, fact: str
) -> list[SavedFact]:
    """Up to ``MAX_REPLACEMENT_CANDIDATES`` of the owner's active facts visible in this chat, closest first.

    The ordinary recall searches: the embedding search (permanent facts carry a vector) and the keyword search, which
    also finds this chat's temporary facts (they carry none) and still works when embeddings are down. An exact copy
    of the new fact is left out: the save path already reports it as saved or promotes it in place.
    """
    wanted = fact.strip().casefold()
    semantic: list[SavedFact] = []
    try:
        found = await memory_service.search_memories(
            owner_id, conversation_id, fact, limit=MAX_REPLACEMENT_CANDIDATES + 1
        )
        semantic = [SavedFact(item.id, item.content, item.version) for item in found]
    except Exception as exc:  # noqa: BLE001 - the keyword search still finds candidates
        logger.info("memory replacement: embedding search unavailable (%s)", type(exc).__name__)
    async with memory_service.sessions() as db:
        hits = await keyword_search(
            db, owner_id=owner_id, conversation_id=conversation_id, query=fact, limit=MAX_REPLACEMENT_CANDIDATES + 1
        )
        versions = dict(
            (await db.execute(select(Memory.id, Memory.version).where(Memory.id.in_([hit.id for hit in hits])))).all()
        )
    lexical = [SavedFact(hit.id, hit.content, versions[hit.id]) for hit in hits if hit.id in versions]
    merged = _interleave(semantic, lexical)
    return [item for item in merged if item.content.strip().strip(".").casefold() != wanted.strip(".")][
        :MAX_REPLACEMENT_CANDIDATES
    ]


async def decide_replacement(
    jev: ReplacementJev,
    memory_service: MemoryService,
    *,
    owner_id: str,
    conversation_id: str,
    fact: str,
    request_id: str,
) -> ReplacementVerdict | None:
    """Jev's verdict for one new fact; ``None`` when it could not be decided. Never raises."""
    try:
        candidates = await closest_saved_facts(
            memory_service, owner_id=owner_id, conversation_id=conversation_id, fact=fact
        )
    except Exception as exc:  # noqa: BLE001 - a background save that cannot compare must not guess
        logger.warning("memory replacement undecided: SEARCH %s", type(exc).__name__)
        return None
    if not candidates:
        return KEEP_ALL
    try:
        body = await jev.ask(
            f"{request_id}:replace"[:100], build_replacement_request(fact, [c.content for c in candidates])
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("memory replacement undecided: JEV %s", type(exc).__name__)
        return None
    answer = parse_replacement_response(body, len(candidates))
    if answer is None:
        logger.warning("memory replacement undecided: JEV_ANSWER")
        return None
    if answer.index is None:
        return KEEP_ALL
    chosen = candidates[answer.index]
    return ReplacementVerdict(chosen.id, chosen.version)


__all__ = [
    "KEEP_ALL",
    "ReplacementJev",
    "ReplacementVerdict",
    "SavedFact",
    "closest_saved_facts",
    "decide_replacement",
]
