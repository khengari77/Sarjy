"""Ask-first call controls: the pending question a Jev-routed end call / new chat / mute waits on.

An exact phrase ("end the call") acts at once. When only Jev heard the request ("I think we're done, hang up"), the
command result is a spoken question and one pending ``ContextOperation`` row (``CALL_CONTROL_PROPOSAL``); the very
next user turn answers it. "Yes" hands the stored action back to the caller, which runs it through the normal path
(publish, fixed line, client effect); "no" says nothing changed; any other utterance retires the question in the same
supersede statement that retires a pending memory proposal (``voice_exclusions.discard_pending``), so the common turn
costs no extra statement.

Only one pending kind exists at a time: recording a memory proposal supersedes this question, and a question is only
recorded after the turn discarded any memory proposal. The call-control answer is still checked first, so a "yes"
can never reach a memory proposal while a call question is open. State lives in the database, so a worker restart
loses nothing; the ask turn and the answer turn are both idempotent by their request ids.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.commands import (
    CommandResult,
    call_declined_result,
    call_expired_result,
    call_question_result,
    parse_call_confirmation,
)
from app.domain.contracts import Action, EndCall, MuteMicrophone, NewConversation
from app.domain.ui_routing import CALL_CONTROL_FAMILIES
from app.infrastructure.database import ContextOperation, Turn, now

CALL_CONTROL_PROPOSAL = "call_control_proposal"
# The answer is the next turn, normally a few seconds after the question; a stale question must never fire.
CONFIRM_TTL_SECONDS = 30
_PENDING = "proposed"
_APPLIED = "applied"
_DECLINED = "declined"
_EXPIRED = "expired"
_SUPERSEDED = "superseded"
_ANSWERED = (_PENDING, _APPLIED, _DECLINED, _EXPIRED)
# Jev's yes or no to an open question, and the request family it also heard, if any (see ui_routing.answer_decision).
HeardAnswer = Callable[[], Awaitable[tuple[bool | None, str | None]]]
# The Jev family that names each call control, so "yeah, end it" still confirms "End the call?".
_CALL_FAMILY: dict[str, str] = {action.kind: family for family, action in CALL_CONTROL_FAMILIES.items()}
_CALL_CONTROLS: dict[str, Action] = {
    "EndCall": EndCall(),
    "MuteMicrophone": MuteMicrophone(),
    "NewConversation": NewConversation(),
}


def call_question_key(owner_id: str, conversation_id: str, request_id: str) -> str:
    """The idempotency key of the question one ask turn records."""
    digest = hashlib.sha256("\x1f".join((owner_id, conversation_id, request_id)).encode()).hexdigest()
    return f"call:{digest}"[:100]


def _response(row: ContextOperation, field: str = "response") -> CommandResult | None:
    stored = (row.payload or {}).get(field)
    return CommandResult.model_validate(stored) if isinstance(stored, dict) else None


def replayed_question(payload: Mapping[str, Any] | None) -> CommandResult | None:
    """The question a still-pending row asked, for a replay of the turn that asked it."""
    stored = payload.get("question") if payload is not None else None
    return CommandResult.model_validate(stored) if isinstance(stored, dict) else None


def _stored_action(row: ContextOperation) -> Action | None:
    return _CALL_CONTROLS.get(str((row.payload or {}).get("action")))


async def ask_first(
    db: AsyncSession,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    action: Action,
    asked_at: str | None = None,
) -> CommandResult:
    """Record the question for ``action`` and return it; a replayed ask turn returns the same question.

    ``asked_at`` is the ask turn's stored time. A slow classification can store the question after the user's next
    turn; counting from the ask turn keeps "the very next user turn" exact in that case.
    """
    key = call_question_key(owner_id, conversation_id, request_id)
    existing = await db.scalar(select(ContextOperation).where(ContextOperation.idempotency_key == key))
    if existing is not None:
        replay = _response(existing, "question")
        if replay is not None:
            return replay
    question = call_question_result(request_id=request_id, action=action)
    expires_at = int((datetime.now(UTC) + timedelta(seconds=CONFIRM_TTL_SECONDS)).timestamp())
    db.add(
        ContextOperation(
            id=str(uuid4()),
            owner_id=owner_id,
            conversation_id=conversation_id,
            command_type=CALL_CONTROL_PROPOSAL,
            payload={
                "action": action.kind,
                "expires_at": expires_at,
                "question": question.model_dump(mode="json"),
                "asked_at": asked_at,
            },
            revision_before=None,
            revision_after=None,
            idempotency_key=key,
            outcome=_PENDING,
            created_at=now(),
        )
    )
    await db.commit()
    return question


async def answer_question(
    db: AsyncSession,
    *,
    owner_id: str,
    conversation_id: str,
    request_id: str,
    text: str,
    heard: HeardAnswer | None = None,
) -> CommandResult | Action | None:
    """Answer the open call question with this turn, if it is a yes or no.

    Returns the action to run for a yes (also on a replay of that yes: dispatch is idempotent by request id), a
    spoken result for a no or a timed-out question, or ``None`` when there is nothing to answer, so the turn keeps
    its normal path (memory consent next).

    The exact yes/no words decide first. When they miss, ``heard`` gives Jev's answer from the turn's one
    classification ("yeah sure", "uh yeah go ahead", "nah"): a confident yes or no decides, unless Jev also heard a
    request for a different call control ("yeah, mute me" to "End the call?"), which retires the question instead.
    Jev is awaited only when a question is actually open, after the table read (which overlaps Jev's flight), so a
    turn with no open question waits for nothing new.
    """
    exact = parse_call_confirmation(text)
    if exact is None and heard is None:
        return None
    rows = (
        await db.scalars(
            select(ContextOperation)
            .where(
                ContextOperation.owner_id == owner_id,
                ContextOperation.conversation_id == conversation_id,
                ContextOperation.command_type == CALL_CONTROL_PROPOSAL,
                ContextOperation.outcome.in_(_ANSWERED),
            )
            .order_by(ContextOperation.created_at.desc(), ContextOperation.id.desc())
            .limit(5)
        )
    ).all()
    for row in rows:
        if (row.payload or {}).get("answered_by") == request_id:
            return _stored_action(row) if row.outcome == _APPLIED else _response(row)
    pending = next((row for row in rows if row.outcome == _PENDING), None)
    if pending is None:
        return None
    action = _stored_action(pending)
    if exact is not None:
        decision = parse_call_confirmation(text, asked=action)
    else:
        if pending.idempotency_key == call_question_key(owner_id, conversation_id, request_id):
            return None  # this turn asked the question (a replay): it never answers itself
        jev, jev_family = await heard() if heard is not None else (None, None)
        named = jev_family is not None and jev_family != _CALL_FAMILY.get(action.kind if action is not None else "")
        if named or jev is None:
            return None  # not an answer: the turn goes on, and _retire_questions drops the question
        decision = jev
    if action is None or decision is None or not await _next_user_turn(db, pending):
        # "Yes, mute" to "End the call?", or a question some other turn already moved past.
        await _finish(db, pending, _SUPERSEDED, request_id, None)
        return None
    if not decision:
        declined = call_declined_result(request_id=request_id, action=action)
        await _finish(db, pending, _DECLINED, request_id, declined)
        return declined
    expires_at = (pending.payload or {}).get("expires_at")
    if not isinstance(expires_at, int) or expires_at < int(datetime.now(UTC).timestamp()):
        expired = call_expired_result(request_id=request_id, action=action)
        await _finish(db, pending, _EXPIRED, request_id, expired)
        return expired
    # Claim the question before acting: a concurrent duplicate "yes" with another request id cannot run it twice.
    return action if await _finish(db, pending, _APPLIED, request_id, None) else None


async def _next_user_turn(db: AsyncSession, pending: ContextOperation) -> bool:
    """Only the very next stored user turn may answer; the answering turn itself is already stored.

    This catches a turn that reached turn/start but never /command (a Wordle guess the worker records and answers
    itself). A client-owned exact Wordle command never reaches turn/start, so it stores no turn and is not seen
    here; the TTL bounds that case.
    """
    asked_at = (pending.payload or {}).get("asked_at")
    newer = await db.scalar(
        select(func.count(Turn.id)).where(
            Turn.conversation_id == pending.conversation_id,
            Turn.role == "user",
            Turn.created_at > (asked_at if isinstance(asked_at, str) and asked_at else pending.created_at),
        )
    )
    return (newer or 0) <= 1


async def _finish(
    db: AsyncSession, row: ContextOperation, outcome: str, request_id: str, response: CommandResult | None
) -> bool:
    payload = dict(row.payload or {})
    payload["answered_by"] = request_id
    payload["response"] = response.model_dump(mode="json") if response is not None else None
    changed = await db.execute(
        update(ContextOperation)
        .where(ContextOperation.id == row.id, ContextOperation.outcome == _PENDING)
        .values(payload=payload, outcome=outcome)
    )
    await db.commit()
    return changed.rowcount == 1


__all__ = [
    "CALL_CONTROL_PROPOSAL",
    "CONFIRM_TTL_SECONDS",
    "answer_question",
    "ask_first",
    "call_question_key",
    "replayed_question",
]
