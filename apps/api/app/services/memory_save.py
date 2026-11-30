"""The shared ``auto`` save path: policy and safety checks before an automatic commit.

The memory-propose tool and the background observer both propose a signed fact. This module is the one place that
decides whether an ``auto`` proposal may be committed without a question, so both callers apply the same checks.
"""

from __future__ import annotations

import unicodedata

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.memory_policy import Decision, has_long_number, plan_for_proposal
from app.services.memory import MemoryService
from app.services.memory_auto import auto_commit_memory
from app.services.memory_capture import (
    MemoryCaptureError,
    proposal_conflicts,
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
AUTO_SAVE_FAILED_NOTE = (
    "The save could not be confirmed. Tell the user you could not confirm it was saved; do not claim it was saved "
    "and do not ask them to confirm."
)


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

    Anything doubtful keeps its proposal, so the app asks as before: a fact the policy asks about (a model-proposed
    fact is never ``explicit``, so another person's detail asks), one that contradicts a saved fact (the user decides
    in every mode), one the owner hid (a forgotten fact is never silently re-added), and one the English-only
    keyword net cannot judge (another script). The mode is re-read just before the write. Once a save was attempted
    a failure never falls back to a question or to a claim that it was saved.
    """
    proposal = proposed["proposal"]
    _, fact, _, negated = proposal_summary(proposal["token"], secret, owner_id, conversation_id)
    if (
        plan_for_proposal("auto", fact, explicit=False, negated=negated) is not Decision.SAVE
        or not latin_only(fact)
        or has_long_number(fact)
    ):
        return proposed
    if await proposal_conflicts(
        db, token=proposal["token"], secret=secret, owner_id=owner_id, conversation_id=conversation_id
    ):
        return proposed
    if await hidden_fact_exists(db, owner_id, fact):
        return proposed
    mode = await load_effective_memory_mode(db, conversation_id)
    if mode == "off":
        return {"status": "rejected", "error": "MEMORY_OFF", "message": MEMORY_OFF_NOTE}
    if mode != "auto":
        return proposed
    try:
        saved = await auto_commit_memory(
            db,
            MemoryService(db, embedder),
            token=proposal["token"],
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
