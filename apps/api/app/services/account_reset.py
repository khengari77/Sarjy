"""Reset an account to the state of a new one: every row the owner has is deleted, the login stays.

Owner, 2 Dec: "a full reset button with a confirmation. The button resets your account as if it's new." Conversations,
turns, memories, settings, Wordle games and the operation journal go; ``identities``, ``accounts`` and
``account_sessions`` stay, so the user is still signed in. ``usage_windows`` also stays: it is the spend and rate
limit, and a reset must not refill it.

One transaction under the owner's memory lock, children before parents (foreign keys are NO ACTION), refused while a
call is live so the worker never writes into rows that are being deleted.
"""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.sessions import call_is_live
from app.infrastructure.database import (
    ContextExclusion,
    ContextOperation,
    ContextRevision,
    ContextSnapshot,
    Conversation,
    Lesson,
    LessonPoint,
    Memory,
    MemoryCaptureDecision,
    MemoryTerm,
    MemoryWriteRequest,
    SettingRevision,
    SettingWriteRequest,
    ToolCall,
    Turn,
    TurnMetric,
    UserSetting,
    VoiceSession,
    WordleGame,
    WordleGuess,
)
from app.services.memory_erasure_lock import lock_owner_memories


async def _refuse_live_call(db: AsyncSession, owner_id: str) -> None:
    moment = datetime.now(UTC).isoformat()
    sessions = (await db.scalars(select(VoiceSession).where(VoiceSession.owner_id == owner_id))).all()
    if any(call_is_live(session.status, session.expires_at, moment) for session in sessions):
        raise HTTPException(409, detail={"code": "CALL_ACTIVE"})


async def reset_account(db: AsyncSession, *, owner_id: str) -> None:
    """Delete everything the owner has except the login and the usage window; one transaction, commits itself."""
    try:
        await lock_owner_memories(db, owner_id)
        await _refuse_live_call(db, owner_id)
        chats = select(Conversation.id).where(Conversation.owner_id == owner_id)
        turns = select(Turn.id).where(Turn.conversation_id.in_(chats))

        await db.execute(delete(ContextExclusion).where(ContextExclusion.owner_id == owner_id))
        await db.execute(delete(MemoryTerm).where(MemoryTerm.owner_id == owner_id))
        # A correction chain points at its earlier version; break it before the rows go.
        await db.execute(update(Memory).where(Memory.owner_id == owner_id).values(supersedes_id=None))
        await db.execute(delete(Memory).where(Memory.owner_id == owner_id))
        await db.execute(delete(ContextOperation).where(ContextOperation.owner_id == owner_id))
        await db.execute(delete(MemoryCaptureDecision).where(MemoryCaptureDecision.owner_id == owner_id))
        await db.execute(delete(MemoryWriteRequest).where(MemoryWriteRequest.owner_id == owner_id))
        await db.execute(delete(SettingWriteRequest).where(SettingWriteRequest.owner_id == owner_id))
        await db.execute(delete(SettingRevision).where(SettingRevision.owner_id == owner_id))
        await db.execute(delete(UserSetting).where(UserSetting.owner_id == owner_id))
        await db.execute(delete(WordleGuess).where(WordleGuess.owner_id == owner_id))
        await db.execute(delete(WordleGame).where(WordleGame.owner_id == owner_id))
        await db.execute(delete(LessonPoint).where(LessonPoint.owner_id == owner_id))
        await db.execute(delete(Lesson).where(Lesson.owner_id == owner_id))
        await db.execute(delete(ToolCall).where(ToolCall.turn_id.in_(turns)))
        await db.execute(delete(ContextSnapshot).where(ContextSnapshot.turn_id.in_(turns)))
        await db.execute(delete(TurnMetric).where(TurnMetric.turn_id.in_(turns)))
        await db.execute(delete(ContextRevision).where(ContextRevision.conversation_id.in_(chats)))
        await db.execute(delete(Turn).where(Turn.conversation_id.in_(chats)))
        await db.execute(delete(VoiceSession).where(VoiceSession.owner_id == owner_id))
        await db.execute(delete(Conversation).where(Conversation.owner_id == owner_id))
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
