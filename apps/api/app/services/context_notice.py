"""Tell a live voice call that something its next prompt is built from changed outside the call (#264).

The voice worker may start the model from a context it predicts from the previous turn, before ``turn/start`` has
compiled the real one. A memory hidden, deleted or edited in the app, or a setting changed there, between two turns
would not be in that prediction. Every successful app request that can change what a prompt is built from therefore
sends a short ``sarjy.context`` message into each of the owner's live calls, and the worker skips its prediction for
the next turn. Server-sent only: a data packet from a participant never carries this topic's authority.

Best effort and off the request path: the response is never delayed or failed by a notice.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select

from app.domain.sessions import call_is_live
from app.infrastructure.database import VoiceSession

CONTEXT_TOPIC = "sarjy.context"
NOTICE = json.dumps({"type": "context_changed"}).encode()
# App routes whose success can change what a prompt is built from: memories (save, hide, unhide, delete, correct),
# undo of a change, context exclusions and proposals, memory mode, conversation edits, settings and UI actions, Wordle.
_PREFIXES = ("/v1/actions", "/v1/changes/", "/v1/conversations/", "/v1/memories/", "/v1/settings/", "/v1/wordle/")
# Reads that use POST.
_READ_ONLY = frozenset({"/v1/memories/search", "/v1/wordle/guesses/check"})
# Shutdown waits at most this long for notices still being sent.
DRAIN_SECONDS = 5.0
_MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})

logger = logging.getLogger("sarjy.context_notice")


def changes_context(method: str, path: str, status: int) -> bool:
    return method in _MUTATING and status < 400 and path.startswith(_PREFIXES) and path not in _READ_ONLY


async def live_rooms(db, owner_id: str, now: datetime | None = None) -> list[str]:
    """Room names of the owner's calls that can still take a turn."""
    moment = (now or datetime.now(UTC)).isoformat()
    rows = (
        await db.execute(
            select(VoiceSession.room_name, VoiceSession.status, VoiceSession.expires_at).where(
                VoiceSession.owner_id == owner_id
            )
        )
    ).all()
    return [room for room, status, expires_at in rows if room and call_is_live(status, expires_at, moment)]


async def send_notices(rooms: list[str], client_factory: Callable[[], object]) -> None:
    if not rooms:
        return
    from livekit import api

    client = client_factory()
    for room in rooms:
        try:
            await client.room.send_data(
                api.SendDataRequest(room=room, data=NOTICE, kind=api.DataPacket.Kind.RELIABLE, topic=CONTEXT_TOPIC)
            )
        except Exception:
            logger.warning("context notice failed for one call", exc_info=True)


class NoticeTasks:
    """Running notice tasks, held so the loop does not drop them, and awaited at shutdown."""

    def __init__(self) -> None:
        self.tasks: set[asyncio.Task] = set()

    def start(self, coroutine) -> None:
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def drain(self) -> None:
        if self.tasks:
            _, pending = await asyncio.wait(list(self.tasks), timeout=DRAIN_SECONDS)
            for task in pending:
                task.cancel()
