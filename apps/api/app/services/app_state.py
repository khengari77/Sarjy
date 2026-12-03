"""The server part of the app-state block, read at turn start (see app/domain/app_state.py).

Everything but the Wordle game is already loaded by the locked turn-start statement. The game is read only while the
worker reports the popup open, so an ordinary turn costs no extra statement.
"""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.app_state import ServerState, server_state
from app.domain.contracts import UserSettings
from app.domain.wordle import MAX_ATTEMPTS
from app.infrastructure.database import WordleGame, WordleGuess
from app.services.memory_mode import effective_memory_mode


async def wordle_progress(db: AsyncSession, owner_id: str) -> dict[str, Any]:
    """Status and guesses left of the owner's most recently played game; empty when there is none."""
    row = (
        await db.execute(
            select(WordleGame.status, func.count(WordleGuess.id))
            .outerjoin(WordleGuess, WordleGuess.game_id == WordleGame.id)
            .where(WordleGame.owner_id == owner_id)
            .group_by(WordleGame.id, WordleGame.status, WordleGame.updated_at)
            .order_by(WordleGame.updated_at.desc(), WordleGame.id.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return {}
    status, guesses = row
    return {"wordle_status": status, "wordle_guesses_left": max(0, MAX_ATTEMPTS - int(guesses))}


async def server_app_state(
    db: AsyncSession,
    *,
    owner_id: str,
    settings: UserSettings,
    pipeline: Mapping[str, Any],
    conversation_mode: str | None,
    account_mode: str | None,
    wordle_open: bool,
    default_voice_id: str | None = None,
) -> ServerState:
    """The server's own records for this turn, validated like any other input.

    ``saved_voice_id`` is the voice the user will hear: the saved choice, or the server default when none is saved
    ("Server default voice"). The worker switches the live voice to it before the reply (#112).
    """
    tts = pipeline.get("tts")
    return server_state(
        {
            "captions_visible": settings.captions_visible,
            "speaking_speed": settings.speaking_speed,
            "call_voice_id": tts.get("voice_id") if isinstance(tts, Mapping) else None,
            "saved_voice_id": settings.approved_voice_id or default_voice_id,
            "memory_mode": effective_memory_mode(conversation_mode, account_mode),
            "memory_default": effective_memory_mode(None, account_mode),
            **(await wordle_progress(db, owner_id) if wordle_open else {}),
        }
    )


__all__ = ["server_app_state", "wordle_progress"]
