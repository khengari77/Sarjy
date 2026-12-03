"""Transactional shell for D2.7 context proposals, exclusions and Undo.

Wire format and authorization
-----------------------------
* Preview writes no memory, exclusion, operation or revision rows: it signs an
  opaque proposal token containing the exact candidate ids and the conversation
  revision.  Semantic preview may commit one conservative embedding reservation
  through the shared ledger; that is a provider-cost boundary, not context state.
* Confirmation and Undo change context state without provider calls or new
  spending reservations.
* Confirmation trusts only the signed token.  Ids supplied by a client are
  never read, and every id is re-authorized against the owner's active
  memories before the single transaction commits.
* Idempotency is stored on ``ContextOperation.idempotency_key`` (a namespaced
  SHA-256 digest, so owner/conversation scopes cannot collide).  A repeat
  returns the stored outcome without adding exclusions or advancing revisions.
"""

import hashlib
import re
from collections.abc import Sequence
from typing import Protocol
from uuid import uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.context_operations import (
    MemoryCandidate,
    classify,
    restore_diff,
    select_candidates,
    sign_proposal,
)
from app.infrastructure.database import (
    ContextExclusion,
    ContextOperation,
    ContextRevision,
    Memory,
    SessionGate,
    now,
)
from app.services.authorization import owned_conversation
from app.services.memory_eligibility import blocked_memory_ids
from app.services.memory_scope import visible_in
from app.services.memory_terms import REFERENTIAL, STOPWORDS

SCOPE = "conversation"
EXCLUDE = "exclude"
RESTORE = "restore"
# Preview scoring is bounded at the database boundary.  This cap is larger than
# the proposal result limit but prevents a lifetime owner-memory load.
PREVIEW_SEARCH_ROW_LIMIT = 500
TOKEN = re.compile(r"\d+(?:\.\d+)+|[0-9A-Za-z\u0600-\u06ff]+")


class ContextOperationError(Exception):
    """Typed failure mapped to an API error code by the route layer."""

    def __init__(self, code: str, status: int = 409):
        super().__init__(code)
        self.code = code
        self.status = status


class MemorySearcher(Protocol):
    """Narrow seam for #5's MemoryService.search_memories."""

    async def __call__(
        self,
        db: AsyncSession,
        *,
        owner_id: str,
        conversation_id: str,
        query: str,
        limit: int,
    ) -> Sequence[MemoryCandidate]: ...


_CONTRACTION_SUFFIX = re.compile(r"['\u2019](?:s|t|d|m|re|ve|ll)\b", re.IGNORECASE)


def _tokens(text: str) -> set[str]:
    # One tokenizer for the guard and the search: contraction suffixes are removed ("it's" -> "it"), so a
    # stray "s" can never match every possessive memory, and "3.5" stays one token.
    cleaned = _CONTRACTION_SUFFIX.sub("", text.casefold())
    return {token for token in TOKEN.findall(cleaned) if token not in STOPWORDS}


def query_tokens(query: str) -> set[str]:
    """Tokens a keyword search may match on: the guard's content rule applied to the query itself.

    A single character never elects a memory next to other words ("vitamin D" must not match "got a D in
    math" on the "d"); it is a search term only when it is the whole query ("X").
    """
    tokens = _tokens(query) - REFERENTIAL
    if len(query.strip()) == 1:
        return tokens
    return {token for token in tokens if len(token) > 1}


def has_content_words(text: str) -> bool:
    """Whether ``text`` names anything a search could match on ("all of them" and "it's" do not)."""
    return bool(query_tokens(text))


async def keyword_search(
    db: AsyncSession,
    *,
    owner_id: str,
    conversation_id: str,
    query: str,
    limit: int,
) -> Sequence[MemoryCandidate]:
    """Deterministic fallback retrieval against the shared memory table.

    Applies the same owner-scoped correction-lineage exclusions as semantic
    retrieval so injected/test adapters cannot drift from production policy.
    """
    wanted = query_tokens(query)
    if not wanted:
        # A query that names nothing matches nothing. "Browse everything" is not a keyword search, and
        # recall, preview and exclusion proposals must never present arbitrary memories as matches.
        return ()
    rows = (
        await db.scalars(
            select(Memory)
            .where(Memory.owner_id == owner_id, Memory.status == "active", visible_in(conversation_id))
            .order_by(Memory.created_at.desc(), Memory.id.desc())
            .limit(PREVIEW_SEARCH_ROW_LIMIT)
        )
    ).all()
    scored: list[MemoryCandidate] = []
    for row in rows:
        content_tokens = _tokens(row.content)
        overlap = len(wanted & content_tokens)
        if overlap:
            score = float(overlap)
            scored.append(
                MemoryCandidate(
                    id=row.id,
                    content=row.content,
                    source_turn_id=row.source_turn_id,
                    score=score,
                    kind=classify(row.content),
                )
            )
    scored.sort(key=lambda candidate: (-candidate.score, candidate.id))
    excluded = await blocked_memory_ids(db, owner_id, conversation_id)
    return tuple(item for item in scored if item.id not in excluded)[:limit]


async def recent_memories(
    db: AsyncSession, *, owner_id: str, conversation_id: str, limit: int
) -> Sequence[MemoryCandidate]:
    """The newest active, visible memories: a bounded "what do you remember" listing.

    Read-only on purpose. Anything that hides, excludes or deletes must use ``keyword_search`` and its strict
    matching; only the recall tool, which hands data to the model, may browse.
    """
    rows = (
        await db.scalars(
            select(Memory)
            .where(Memory.owner_id == owner_id, Memory.status == "active", visible_in(conversation_id))
            .order_by(Memory.created_at.desc(), Memory.id.desc())
            .limit(PREVIEW_SEARCH_ROW_LIMIT)
        )
    ).all()
    excluded = await blocked_memory_ids(db, owner_id, conversation_id)
    return tuple(
        MemoryCandidate(
            id=row.id,
            content=row.content,
            source_turn_id=row.source_turn_id,
            score=0.0,
            kind=classify(row.content),
        )
        for row in rows
        if row.id not in excluded
    )[:limit]


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()


def _operation_key(owner_id: str, conversation_id: str, kind: str, idempotency_key: str) -> str:
    return _digest("context-operation", owner_id, conversation_id, kind, idempotency_key)


async def _replay(db: AsyncSession, key: str, owner_id: str, conversation_id: str, request_hash: str) -> dict | None:
    existing = await db.scalar(select(ContextOperation).where(ContextOperation.idempotency_key == key))
    if existing is None:
        return None
    if existing.owner_id != owner_id or existing.conversation_id != conversation_id:
        # Namespaced keys make this unreachable, but never leak another scope.
        raise ContextOperationError("OPERATION_NOT_FOUND", 404)
    payload = existing.payload or {}
    if payload.get("request_hash") != request_hash:
        raise ContextOperationError("IDEMPOTENCY_KEY_REUSED")
    response = dict(payload.get("response") or {})
    response["idempotent"] = True
    return response


async def create_proposal(
    db: AsyncSession,
    *,
    owner_id: str,
    conversation_id: str,
    query: str,
    keep: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
    limit: int = 20,
    secret: str,
    search: MemorySearcher = keyword_search,
) -> dict:
    """Build a preview without changing context state.

    Semantic retrieval may reserve one embedding request in the shared ledger;
    no memory, exclusion, operation or revision rows are written.
    """
    if not secret:
        raise ContextOperationError("CONTEXT_PROPOSALS_NOT_CONFIGURED", 503)
    conversation = await owned_conversation(db, owner_id, conversation_id)
    candidates = tuple(await search(db, owner_id=owner_id, conversation_id=conversation_id, query=query, limit=limit))
    # The owner filter is re-applied defensively for adapters that might return
    # foreign rows; preview must never surface another tenant's memory.
    rows = (
        await db.scalars(
            select(Memory).where(
                Memory.id.in_([candidate.id for candidate in candidates] or ["-"]),
                Memory.owner_id == owner_id,
                Memory.status == "active",
                visible_in(conversation_id),
            )
        )
    ).all()
    owned = {row.id for row in rows}
    candidates = tuple(candidate for candidate in candidates if candidate.id in owned)
    selection = select_candidates(candidates, keep, exclude)
    revision = conversation.revision
    token = sign_proposal(
        {
            "v": 1,
            "owner_id": owner_id,
            "conversation_id": conversation_id,
            "revision": revision,
            "query": query,
            "keep": list(keep),
            "exclude": list(exclude),
            "excluded_ids": sorted(selection.excluded_ids),
            "kept_ids": sorted(selection.kept_ids),
        },
        secret,
    )
    return {
        "conversation_id": conversation_id,
        "query": query,
        "revision": revision,
        "proposal": token,
        "matches": [
            {
                "id": candidate.id,
                "content": candidate.content,
                "source_turn_id": candidate.source_turn_id,
                "score": candidate.score,
                "kind": "budget" if candidate.is_budget else candidate.kind,
            }
            for candidate in selection.matches
        ],
        "preserved": [
            {"id": record.id, "content": record.content, "reason": record.reason} for record in selection.preserved
        ],
        "ambiguous": [
            {"id": record.id, "content": record.content, "reason": record.reason} for record in selection.ambiguous
        ],
        "requires_clarification": selection.requires_clarification,
        "diff": selection.diff(revision, revision),
    }


async def _undo_operation(
    db: AsyncSession,
    *,
    owner_id: str,
    conversation_id: str,
    operation_id: str,
    expected_revision: int,
    idempotency_key: str,
    commit: bool = True,
) -> dict:
    await db.execute(update(SessionGate).where(SessionGate.id == 1).values(marker=1))
    conversation = await owned_conversation(db, owner_id, conversation_id, lock=True)
    original = await db.scalar(
        select(ContextOperation).where(
            ContextOperation.id == operation_id,
            ContextOperation.owner_id == owner_id,
            ContextOperation.conversation_id == conversation_id,
        )
    )
    if original is None:
        raise ContextOperationError("OPERATION_NOT_FOUND", 404)
    request_hash = _digest(RESTORE, operation_id, str(expected_revision))
    key = _operation_key(owner_id, conversation_id, RESTORE, idempotency_key)
    replayed = await _replay(db, key, owner_id, conversation_id, request_hash)
    if replayed is not None:
        return replayed

    if original.command_type != EXCLUDE:
        raise ContextOperationError("OPERATION_NOT_RESTORABLE")
    if conversation.revision != expected_revision or original.revision_after is None:
        raise ContextOperationError("REVISION_CONFLICT")

    exclusions = (
        await db.scalars(
            select(ContextExclusion).where(
                ContextExclusion.operation_id == original.id,
                ContextExclusion.owner_id == owner_id,
                ContextExclusion.conversation_id == conversation_id,
            )
        )
    ).all()
    active = [row for row in exclusions if row.active]
    if not active:
        raise ContextOperationError("OPERATION_ALREADY_RESTORED")

    for row in active:
        row.active = False
    restored_ids = frozenset(row.memory_id for row in active)

    before = conversation.revision
    after = before + 1
    conversation.revision = after
    # Same source as the compiler: raw exclusion rows miss correction lineage,
    # so a superseded descendant of a still-excluded fact would be reported as
    # restored while the next compiled request keeps omitting it.
    still_excluded = await blocked_memory_ids(db, owner_id, conversation_id)
    diff = restore_diff(restored_ids, still_excluded, before, after)
    restore_id = str(uuid4())
    response = {
        "operation_id": restore_id,
        "restored_operation_id": original.id,
        "status": "restored",
        "idempotent": False,
        "restored_ids": sorted(restored_ids - still_excluded),
        "revision_before": before,
        "revision_after": after,
        "diff": diff,
    }
    db.add(
        ContextOperation(
            id=restore_id,
            owner_id=owner_id,
            conversation_id=conversation_id,
            command_type=RESTORE,
            payload={
                "restored_operation_id": original.id,
                "restored_ids": sorted(restored_ids - still_excluded),
                "diff": diff,
                "request_hash": request_hash,
                "response": response,
            },
            revision_before=before,
            revision_after=after,
            idempotency_key=key,
            outcome="applied",
            created_at=now(),
        )
    )
    # Flush the operation first so PostgreSQL satisfies the exclusion FK order.
    await db.flush()
    db.add(
        ContextRevision(
            id=str(uuid4()), conversation_id=conversation_id, revision=after, created_by=owner_id, created_at=now()
        )
    )
    try:
        await db.flush()
        if commit:
            await db.commit()
    except IntegrityError:
        if not commit:
            raise
        await db.rollback()
        replayed = await _replay(db, key, owner_id, conversation_id, request_hash)
        if replayed is None:
            raise
        return replayed
    return response


async def undo_operation(db, *, owner_id, conversation_id, operation_id, expected_revision, idempotency_key):
    """Public transaction-owning entrypoint."""
    return await _undo_operation(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        operation_id=operation_id,
        expected_revision=expected_revision,
        idempotency_key=idempotency_key,
    )


async def undo_operation_in_transaction(
    db, *, owner_id, conversation_id, operation_id, expected_revision, idempotency_key
):
    """Restricted dispatcher core: the caller alone owns commit/rollback."""
    return await _undo_operation(
        db,
        owner_id=owner_id,
        conversation_id=conversation_id,
        operation_id=operation_id,
        expected_revision=expected_revision,
        idempotency_key=idempotency_key,
        commit=False,
    )
