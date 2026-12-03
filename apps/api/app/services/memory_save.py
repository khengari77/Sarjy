"""The shared ``auto`` save path: policy and safety checks before an automatic commit.

The memory-propose tool and the background observer both propose a signed fact. This module is the one place that
decides whether an ``auto`` proposal may be committed without a question, so both callers apply the same checks.
"""

from __future__ import annotations

import unicodedata
from typing import Protocol

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.memory_observer import build_tier_request, parse_tier_response
from app.domain.memory_policy import Decision, Sensitivity, has_long_number, plan_for_proposal
from app.services.memory import MemoryService
from app.services.memory_auto import auto_commit_memory, committed_change
from app.services.memory_capture import (
    MemoryCaptureError,
    proposal_summary,
)
from app.services.memory_mode import load_effective_memory_mode
from app.services.memory_tools import hidden_fact_exists

MEMORY_OFF_NOTE = "Memory is turned off, so nothing was saved. Tell the user memory is off; do not claim it was saved."
AUTO_SAVED_NOTE = (
    "Saved. Tell the user in one short sentence what you remembered; the app shows an undo. "
    "Do not ask a question and do not offer to save it again."
)
ALREADY_SAVED_NOTE = "That is already saved. Tell the user it is already saved; do not propose it again."
SAVING_NOTE = (
    "Saving now; the app shows it with an undo once it is saved. Do not claim it was saved, do not ask a question "
    "and do not offer to save it again."
)
SAVING_LINE = "Got it, saving that now."
SENSITIVE_NOTE = "Not saved: that is a password, code or other secret, and secrets are never kept."
NEEDS_CONSENT_NOTE = "Not saved: this fact now needs the user's confirmation, and the turn that could ask is over."
AUTO_SAVE_FAILED_NOTE = (
    "The save could not be confirmed. Tell the user you could not confirm it was saved; do not claim it was saved "
    "and do not ask them to confirm."
)


async def finish_background_save(
    db: AsyncSession,
    embedder,
    token: str,
    *,
    owner_id: str,
    conversation_id: str,
    secret: str,
    jev: TierJev | None = None,
) -> dict:
    """The second half of a save the propose tool answered ``saving`` for: the checks again, then the commit.

    A retry of a commit that already happened returns the same change. Memory mode, hidden or saved facts may have
    changed since the tool answered, so the checks run again; a fact that now needs consent is not saved, because the
    turn that could have asked is over.
    """
    replay = await committed_change(db, token=token, owner_id=owner_id, conversation_id=conversation_id, secret=secret)
    if replay is not None:
        return {**replay, "change_id": replay["change"]["id"], "message": AUTO_SAVED_NOTE}
    if await _jev_says_credential(db, jev, token, owner_id=owner_id, conversation_id=conversation_id, secret=secret):
        return {"status": "rejected", "error": "MEMORY_SENSITIVE", "message": SENSITIVE_NOTE}
    proposed = {"proposal": {"token": token}}
    blocked = await auto_save_blocked(db, proposed, owner_id=owner_id, conversation_id=conversation_id, secret=secret)
    if blocked is proposed:
        return {"status": "rejected", "error": "MEMORY_NEEDS_CONSENT", "message": NEEDS_CONSENT_NOTE}
    if blocked is not None:
        return blocked
    return await commit_auto_save(
        db, embedder, token, owner_id=owner_id, conversation_id=conversation_id, secret=secret
    )


class TierJev(Protocol):
    async def ask(self, request_id: str, body: dict) -> dict | None: ...


async def _jev_says_credential(
    db: AsyncSession, jev: TierJev | None, token: str, *, owner_id: str, conversation_id: str, secret: str
) -> bool:
    """Jev's tier question on a fact the reply's tool proposed; it runs after the reply, before the save transaction.

    Owner, 2 Dec: Jev judges a credential; the keyword floor (a credential with its value, a long number) only adds
    to it. No answer from Jev leaves the floor alone in charge, so a Jev outage does not stop ordinary saves.
    """
    if jev is None:
        return False
    confirmation_id, text, _, _ = proposal_summary(token, secret, owner_id, conversation_id)
    # Never wait on Jev inside a transaction: end the request's read-only transaction first.
    await db.commit()
    try:
        body = await jev.ask(f"{confirmation_id}:tier"[:100], build_tier_request(text))
    except Exception:  # noqa: BLE001 - an unanswered question falls back to the floor
        return False
    return parse_tier_response(body) is Sensitivity.CREDENTIAL


def latin_only(text: str) -> bool:
    """The keyword safety net only knows English, so a fact in another script is never judged safe by it."""
    letters = [char for char in text if char.isalpha()]
    return bool(letters) and all(unicodedata.name(char, "").startswith("LATIN") for char in letters)


async def save_without_asking(
    db: AsyncSession,
    embedder,
    proposed: dict,
    *,
    owner_id: str,
    conversation_id: str,
    secret: str,
    idempotency_key: str | None = None,
) -> dict:
    """``auto`` mode: a fact the policy and the keyword safety net both clear is saved now, not asked about.

    Automatic mode never asks (owner, 2 Dec): a fact that contradicts a saved one replaces it, and the app shows
    "Updated" with Undo, which restores the earlier fact. Only these keep their proposal instead: a retraction (the
    policy never retracts silently), a fact the owner hid (a forgotten fact is never silently re-added), and one the
    English-only keyword net cannot judge (another script) or that holds a long number. The mode is re-read just
    before the write. Once a save was attempted a failure never falls back to a question or to a claim that it was
    saved.
    """
    blocked = await auto_save_blocked(db, proposed, owner_id=owner_id, conversation_id=conversation_id, secret=secret)
    if blocked is not None:
        return blocked
    return await commit_auto_save(
        db,
        embedder,
        proposed["proposal"]["token"],
        owner_id=owner_id,
        conversation_id=conversation_id,
        secret=secret,
        idempotency_key=idempotency_key,
    )


async def auto_save_blocked(
    db: AsyncSession,
    proposed: dict,
    *,
    owner_id: str,
    conversation_id: str,
    secret: str,
    mode: str | None = None,
) -> dict | None:
    """The checks before an automatic commit. ``None`` means it may be committed now; otherwise the response to give.

    Reads only: nothing is written, so a caller may run these now and the commit later (the commit runs them again).
    ``mode`` is the memory mode the caller read in this same request; only a caller whose commit re-reads it before
    writing (the background save) may pass it. Otherwise it is read here, just before the write.
    """
    proposal = proposed["proposal"]
    _, fact, _, negated = proposal_summary(proposal["token"], secret, owner_id, conversation_id)
    if (
        plan_for_proposal("auto", fact, explicit=False, negated=negated) is not Decision.SAVE
        or not latin_only(fact)
        or has_long_number(fact)
    ):
        return proposed
    if await hidden_fact_exists(db, owner_id, fact):
        return proposed
    if mode is None:
        mode = await load_effective_memory_mode(db, conversation_id)
    if mode == "off":
        return {"status": "rejected", "error": "MEMORY_OFF", "message": MEMORY_OFF_NOTE}
    if mode != "auto":
        return proposed
    return None


async def commit_auto_save(
    db: AsyncSession,
    embedder,
    token: str,
    *,
    owner_id: str,
    conversation_id: str,
    secret: str,
    idempotency_key: str | None = None,
) -> dict:
    """Commit a proposal that ``auto_save_blocked`` cleared. Idempotent per proposal (or per ``idempotency_key``)."""
    try:
        saved = await auto_commit_memory(
            db,
            MemoryService(db, embedder),
            token=token,
            owner_id=owner_id,
            conversation_id=conversation_id,
            secret=secret,
            mode="auto",
            idempotency_key=idempotency_key,
        )
    except (MemoryCaptureError, ValueError, HTTPException):
        await db.rollback()
        return {"status": "rejected", "error": "MEMORY_SAVE_FAILED", "message": AUTO_SAVE_FAILED_NOTE}
    change = saved.get("change")
    if not change:
        # A concurrent save of the same fact won: there is nothing to undo and nothing new was written.
        return {"status": "rejected", "error": "MEMORY_ALREADY_SAVED", "message": ALREADY_SAVED_NOTE}
    # ``change`` is for the worker to publish (the app's "Remembered" note with Undo); the model reads ``message``.
    return {"status": "saved", "change_id": change.get("id"), "change": change, "message": AUTO_SAVED_NOTE}
