"""Bounded retrieval regressions for issue #81.

The assertions count materialized rows instead of timing the database, so they
remain meaningful on slow or fast machines.  PostgreSQL plans are inspected
separately and never claimed as a constant-runtime guarantee.
"""

import asyncio
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from app.domain.context import ContextCandidate, compile_turn_context, validate_assembly
from app.infrastructure.database import (
    Base,
    ContextExclusion,
    ContextOperation,
    Conversation,
    Identity,
    Memory,
    ToolCall,
    Turn,
)
from app.services.context_assembly import (
    DEPENDENCY_CLOSURE_LIMIT,
    HISTORY_LIMIT,
    HISTORY_WINDOW_MULTIPLIER,
    MEMORY_CANDIDATE_LIMIT,
    TOOL_RESULT_LIMIT,
    _dependency_closure,
    read_context_inputs,
)
from app.services.context_operations import PREVIEW_SEARCH_ROW_LIMIT, keyword_search, recent_memories
from app.services.memory import SEARCH_CANDIDATE_LIMIT, MemoryService
from sqlalchemy import event, insert, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

ROOT = Path(__file__).resolve().parents[1]
POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def stamp(offset: int) -> str:
    return (BASE_TIME + timedelta(seconds=offset)).isoformat()


class Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows

    def __iter__(self):
        return iter(self._rows)


class CountingSession:
    """Materialize results and record how many rows every statement returned.

    ``records`` counts every statement, including scalar id-discovery.  The
    closure budget governs ORM materialization, so ``entity_records`` records the
    same rows only for statements that build an ORM entity.
    """

    def __init__(self, session):
        self._session = session
        self.records: list[tuple[str, int]] = []
        self.entity_records: list[tuple[str, int]] = []

    async def scalars(self, statement):
        rows = (await self._session.scalars(statement)).all()
        self.records.append((str(statement), len(rows)))
        for table in _entity_tables(statement):
            self.entity_records.append((table, len(rows)))
        return Rows(rows)

    async def execute(self, statement):
        rows = (await self._session.execute(statement)).all()
        self.records.append((str(statement), len(rows)))
        for table in _entity_tables(statement):
            self.entity_records.append((table, len(rows)))
        return Rows(rows)

    def counts(self, table: str) -> list[int]:
        return [count for statement, count in self.records if f"FROM {table}" in statement]

    def entity_counts(self, table: str) -> list[int]:
        return [count for recorded, count in self.entity_records if recorded == table]


def _entity_tables(statement) -> set[str]:
    tables: set[str] = set()
    for description in getattr(statement, "column_descriptions", ()):
        entity = description.get("entity")
        if entity is None or description.get("expr") is not entity:
            continue
        table = getattr(entity, "__tablename__", None)
        if table:
            tables.add(table)
    return tables


async def database(path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as db:
        db.add(Identity(id="alice", token_hash="a", expires_at="2030"))
        db.add(Identity(id="bob", token_hash="b", expires_at="2030"))
        await db.commit()
        db.add(Conversation(id="chat", owner_id="alice"))
        db.add(Conversation(id="other", owner_id="bob"))
        await db.commit()
    return engine, sessions


async def seed_turns(db, conversation_id: str, count: int, *, prefix: str = "turn") -> list[str]:
    rows = [
        {
            "id": f"{prefix}-{index:05d}",
            "conversation_id": conversation_id,
            "request_id": f"{prefix}-request-{index:05d}",
            "role": "user",
            "text": f"History {index}",
            "status": "completed",
            "created_at": stamp(index),
            "snapshot": None,
        }
        for index in range(count)
    ]
    await db.execute(insert(Turn), rows)
    return [row["id"] for row in rows]


async def seed_memories(
    db,
    owner_id: str,
    conversation_id: str,
    count: int,
    *,
    status: str = "active",
    prefix: str = "mem",
    scope: str = "global",
    content_prefix: str = "Memory",
    source_conversation_id: str | None = None,
) -> list[str]:
    source = source_conversation_id or conversation_id
    rows = [
        {
            "id": f"{prefix}-{status}-{index:05d}",
            "owner_id": owner_id,
            "content": f"{content_prefix} {index}",
            "embedding_model": "text-embedding-3-small",
            "source_conversation_id": source,
            "version": 1,
            "status": status,
            "scope": scope,
            "created_at": stamp(index),
            "updated_at": stamp(index),
        }
        for index in range(count)
    ]
    await db.execute(insert(Memory), rows)
    return [row["id"] for row in rows]


def seed_tools(turn_ids: list[str], *, prefix: str = "tool") -> list[ToolCall]:
    return [
        ToolCall(
            id=f"{prefix}-{index:03d}",
            turn_id=turn_id,
            request_id=f"{prefix}-{index:03d}-request",
            name="get_current_weather",
            state="completed",
            result={"city": "Tripoli"},
        )
        for index, turn_id in enumerate(turn_ids)
    ]


async def add_exclusion(db, memory_id: str, *, conversation_id: str, owner_id: str) -> None:
    operation_id = f"op-{memory_id}"
    db.add(
        ContextOperation(
            id=operation_id,
            owner_id=owner_id,
            conversation_id=conversation_id,
            command_type="exclude",
            payload={},
            idempotency_key=f"key-{memory_id}",
            outcome="applied",
            created_at=stamp(0),
        )
    )
    await db.flush()
    db.add(
        ContextExclusion(
            id=f"ex-{memory_id}",
            owner_id=owner_id,
            conversation_id=conversation_id,
            memory_id=memory_id,
            operation_id=operation_id,
            scope="conversation",
            active=True,
            created_at=stamp(0),
        )
    )


def update_turn_snapshot(turn_id: str, snapshot: dict):
    return Turn.__table__.update().where(Turn.id == turn_id).values(snapshot=snapshot)


def test_large_history_and_memory_sets_materialize_bounded_candidates(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "bounded.db")
        try:
            async with sessions() as db:
                await seed_memories(db, "alice", "chat", 3000)
                await seed_memories(db, "alice", "chat", 2000, status="inactive")
                await seed_memories(db, "bob", "other", 50, prefix="bob")
                await seed_turns(db, "chat", 3000)
                await seed_turns(db, "other", 500, prefix="other")
                await db.commit()
            readings = []
            for _ in range(2):
                async with sessions() as db:
                    counted = CountingSession(db)
                    inputs = await read_context_inputs(counted, owner_id="alice", conversation_id="chat")
                readings.append(inputs)
            inputs = readings[0]
            assert len(inputs.memories.included) == MEMORY_CANDIDATE_LIMIT
            assert len(inputs.memories.denied) == 0
            assert len(inputs.memories.inactive) == 0
            assert {candidate.id for candidate in inputs.memories.included} == {
                candidate.id for candidate in readings[1].memories.included
            }, "the candidate bound must be deterministic across equal timestamps"
            assert all(candidate.id.startswith("mem-active-") for candidate in inputs.memories.included)
            assert len(inputs.history) == HISTORY_LIMIT
            assert len(inputs.tool_results) <= TOOL_RESULT_LIMIT
            assert [candidate.id for candidate in inputs.history] == [
                f"turn-{index:05d}" for index in range(3000 - HISTORY_LIMIT, 3000)
            ]
            assert inputs.history[-1].id == "turn-02999", "the newest/current turn stays included"
            assert max(counted.counts("memories")) <= MEMORY_CANDIDATE_LIMIT
            assert max(counted.counts("turns")) <= (
                HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER + DEPENDENCY_CLOSURE_LIMIT + TOOL_RESULT_LIMIT
            )
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_old_excluded_source_with_recent_derived_reply_and_tool_stays_blocked(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "derived.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-source",
                            "conversation_id": "chat",
                            "request_id": "old-source-request",
                            "role": "user",
                            "text": "I live in Tripoli",
                            "status": "completed",
                            "created_at": stamp(0),
                            "snapshot": None,
                        },
                        {
                            "id": "old-deriver",
                            "conversation_id": "chat",
                            "request_id": "old-deriver-request",
                            "role": "user",
                            "text": "What is the weather?",
                            "status": "completed",
                            "created_at": stamp(1),
                            "snapshot": {"included_record_ids": ["m-old", "system"]},
                        },
                        {
                            "id": "recent-derived-reply",
                            "conversation_id": "chat",
                            "request_id": "reply:old-deriver",
                            "role": "assistant",
                            "text": "Tripoli is warm",
                            "status": "completed",
                            "created_at": stamp(700),
                            "snapshot": None,
                        },
                    ],
                )
                await db.execute(update_turn_snapshot("turn-00599", {"included_record_ids": ["m-old", "system"]}))
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "m-old",
                            "owner_id": "alice",
                            "content": "I live in Tripoli",
                            "embedding_model": "text-embedding-3-small",
                            "source_turn_id": "old-source",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "created_at": stamp(0),
                            "updated_at": stamp(0),
                        }
                    ],
                )
                await add_exclusion(db, "m-old", conversation_id="chat", owner_id="alice")
                db.add(
                    ToolCall(
                        id="tool-derived",
                        turn_id="turn-00599",
                        request_id="tool-derived-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                await db.commit()
            async with sessions() as db:
                counted = CountingSession(db)
                inputs = await read_context_inputs(counted, owner_id="alice", conversation_id="chat")
            ids = {candidate.id for candidate in inputs.history}
            assert "recent-derived-reply" not in ids
            assert "turn-00599" in ids, "independent user history remains eligible"
            assert "tool-derived" not in {candidate.id for candidate in inputs.tool_results}
            assert inputs.memories.excluded_ids == frozenset({"m-old"})
            assert max(counted.counts("turns")) <= HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER + 10
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_in_window_reply_uses_out_of_window_intermediate_derivation(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "reply-closure.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-intermediate-derivation",
                            "conversation_id": "chat",
                            "request_id": "old-intermediate-derivation-request",
                            "role": "assistant",
                            "text": "Tripoli is warm",
                            "status": "completed",
                            "created_at": stamp(2),
                            "snapshot": {
                                "derivation": {"turn_id": "turn-00000", "record_ids": ["mem-excluded", "system"]}
                            },
                        },
                        {
                            "id": "recent-reply-via-intermediate",
                            "conversation_id": "chat",
                            "request_id": "recent-reply-via-intermediate-request",
                            "role": "assistant",
                            "text": "It is warm there",
                            "status": "completed",
                            "created_at": stamp(700),
                            "snapshot": {
                                "derivation": {
                                    "turn_id": "turn-00599",
                                    "record_ids": ["old-intermediate-derivation", "system"],
                                }
                            },
                        },
                    ],
                )
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "mem-excluded",
                            "owner_id": "alice",
                            "content": "I live in Tripoli",
                            "embedding_model": "text-embedding-3-small",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "created_at": stamp(0),
                            "updated_at": stamp(0),
                        }
                    ],
                )
                await add_exclusion(db, "mem-excluded", conversation_id="chat", owner_id="alice")
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            ids = {candidate.id for candidate in inputs.history}
            assert "recent-reply-via-intermediate" not in ids
            assert "recent-reply-via-intermediate" in inputs.blocked_ids
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_old_tool_parent_outside_window_is_admitted_without_exclusions(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "tool-no-policy.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 150)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-admitted-tool-parent",
                            "conversation_id": "chat",
                            "request_id": "old-admitted-tool-parent-request",
                            "role": "user",
                            "text": "Legacy action",
                            "status": "completed",
                            "created_at": stamp(0),
                            "snapshot": None,
                        }
                    ],
                )
                db.add(
                    ToolCall(
                        id="tool-old-admitted",
                        turn_id="old-admitted-tool-parent",
                        request_id="tool-old-admitted-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            assert inputs.memories.excluded_ids == frozenset()
            assert "old-admitted-tool-parent" not in {candidate.id for candidate in inputs.history}
            assert "tool-old-admitted" in {candidate.id for candidate in inputs.tool_results}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_old_tool_parent_outside_window_still_propagates_transitive_derivation(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "tool-derived.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-tool-parent",
                            "conversation_id": "chat",
                            "request_id": "old-tool-parent-request",
                            "role": "user",
                            "text": "Take this action",
                            "status": "completed",
                            "created_at": stamp(1),
                            "snapshot": {"included_record_ids": ["old-tool-derivation", "system"]},
                        },
                        {
                            "id": "old-tool-derivation",
                            "conversation_id": "chat",
                            "request_id": "old-tool-derivation-request",
                            "role": "assistant",
                            "text": "Tripoli is warm",
                            "status": "completed",
                            "created_at": stamp(2),
                            "snapshot": {
                                "derivation": {"turn_id": "turn-00000", "record_ids": ["mem-excluded", "system"]}
                            },
                        },
                    ],
                )
                await db.execute(update_turn_snapshot("turn-00599", {"included_record_ids": ["system"]}))
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "mem-excluded",
                            "owner_id": "alice",
                            "content": "I live in Tripoli",
                            "embedding_model": "text-embedding-3-small",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "created_at": stamp(0),
                            "updated_at": stamp(0),
                        }
                    ],
                )
                await add_exclusion(db, "mem-excluded", conversation_id="chat", owner_id="alice")
                db.add_all(
                    [
                        ToolCall(
                            id="tool-old-transitive",
                            turn_id="old-tool-parent",
                            request_id="tool-old-transitive-request",
                            name="get_current_weather",
                            state="completed",
                            result={"city": "Tripoli"},
                        ),
                        ToolCall(
                            id="tool-recent-independent",
                            turn_id="turn-00599",
                            request_id="tool-recent-independent-request",
                            name="get_current_weather",
                            state="completed",
                            result={"city": "Paris"},
                        ),
                    ]
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            tool_ids = {candidate.id for candidate in inputs.tool_results}
            assert "tool-old-transitive" not in tool_ids
            assert "tool-recent-independent" in tool_ids
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_old_tool_parent_with_unknown_provenance_is_blocked(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "tool-unknown.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-unknown-tool-parent",
                            "conversation_id": "chat",
                            "request_id": "old-unknown-tool-parent-request",
                            "role": "user",
                            "text": "Legacy action",
                            "status": "completed",
                            "created_at": stamp(1),
                            "snapshot": None,
                        }
                    ],
                )
                await seed_memories(db, "alice", "chat", 1)
                await add_exclusion(db, "mem-active-00000", conversation_id="chat", owner_id="alice")
                db.add(
                    ToolCall(
                        id="tool-old-unknown",
                        turn_id="old-unknown-tool-parent",
                        request_id="tool-old-unknown-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            assert "tool-old-unknown" not in {candidate.id for candidate in inputs.tool_results}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_unknown_provenance_fails_closed_while_exclusions_exist(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "unknown.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 50)
                await seed_memories(db, "alice", "chat", 1)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "assistant-unknown",
                            "conversation_id": "chat",
                            "request_id": "reply:missing-turn",
                            "role": "assistant",
                            "text": "Unverifiable suggestion",
                            "status": "completed",
                            "created_at": stamp(100),
                            "snapshot": None,
                        }
                    ],
                )
                await add_exclusion(db, "mem-active-00000", conversation_id="chat", owner_id="alice")
                db.add(
                    ToolCall(
                        id="tool-unknown",
                        turn_id="turn-00049",
                        request_id="tool-unknown-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            ids = {candidate.id for candidate in inputs.history}
            assert "assistant-unknown" not in ids
            assert "tool-unknown" not in {candidate.id for candidate in inputs.tool_results}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_equal_timestamp_ties_are_deterministic(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "ties.db")
        try:
            fixed = stamp(0)
            async with sessions() as db:
                await seed_memories(db, "alice", "chat", 300)
                await db.execute(update(Memory).where(Memory.owner_id == "alice").values(updated_at=fixed))
                await seed_turns(db, "chat", 30 + HISTORY_LIMIT)
                await db.execute(update(Turn).where(Turn.conversation_id == "chat").values(created_at=fixed))
                await db.commit()
            reads = []
            for _ in range(2):
                async with sessions() as db:
                    inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
                reads.append(({candidate.id for candidate in inputs.memories.included}, inputs.history))
            memory_ids, history = reads[0]
            assert memory_ids == reads[1][0]
            assert memory_ids == {f"mem-active-{index:05d}" for index in range(100, 300)}
            assert [candidate.id for candidate in history] == [
                f"turn-{index:05d}" for index in range(30, 30 + HISTORY_LIMIT)
            ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_exhausted_dependency_closure_fails_closed(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "closure.db")
        try:
            async with sessions() as db:
                referenced = await seed_turns(db, "chat", DEPENDENCY_CLOSURE_LIMIT + 200)
                await seed_memories(db, "alice", "chat", 1)
                await add_exclusion(db, "mem-active-00000", conversation_id="chat", owner_id="alice")
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "assistant-closure",
                            "conversation_id": "chat",
                            "request_id": "assistant-closure-request",
                            "role": "assistant",
                            "text": "Derived from too much history",
                            "status": "completed",
                            "created_at": stamp(10_000),
                            "snapshot": {"derivation": {"turn_id": "turn-00000", "record_ids": referenced}},
                        }
                    ],
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            assert "assistant-closure" not in {candidate.id for candidate in inputs.history}
            assert inputs.tool_results == ()
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_tool_provenance_shares_the_dependency_closure_budget(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "tool-budget.db")
        try:
            async with sessions() as db:
                parents = await seed_turns(db, "chat", 5)
                tool_ids: list[str] = []
                for parent, index in zip(parents, range(5), strict=True):
                    turn_tool_ids = [f"tool-{index:02d}-{offset:02d}" for offset in range(50)]
                    db.add_all(
                        [
                            ToolCall(
                                id=tool_id,
                                turn_id=parent,
                                request_id=f"{tool_id}-request",
                                name="get_current_weather",
                                state="completed",
                                result={"city": "Tripoli"},
                            )
                            for tool_id in turn_tool_ids
                        ]
                    )
                    tool_ids.extend(turn_tool_ids)
                    await db.execute(update_turn_snapshot(parent, {"included_record_ids": [*turn_tool_ids, "system"]}))
                await seed_memories(db, "alice", "chat", 1)
                await add_exclusion(db, "mem-active-00000", conversation_id="chat", owner_id="alice")
                db.add(
                    Turn(
                        id="derived-from-tools",
                        conversation_id="chat",
                        request_id="reply:turn-00000",
                        role="assistant",
                        text="Derived from too many tool results",
                        status="completed",
                        created_at=stamp(100),
                        snapshot={"derivation": {"turn_id": "turn-00000", "record_ids": ["tool-00-00", "system"]}},
                    )
                )
                await db.commit()

            # All five tool parents are already loaded; only tool provenance is new.
            async with sessions() as db:
                loaded = {turn.id: turn for turn in (await db.scalars(select(Turn).where(Turn.id.in_(parents)))).all()}
                exceeded, tools = await _dependency_closure(db, owner_id="alice", conversation_id="chat", loaded=loaded)
            assert exceeded is True
            assert len(tools) == DEPENDENCY_CLOSURE_LIMIT
            assert len(set(tools) & set(tool_ids)) == DEPENDENCY_CLOSURE_LIMIT
            assert len(loaded) == len(parents), "tool provenance must not grow the loaded turn set"

            async with sessions() as db:
                counted = CountingSession(db)
                inputs = await read_context_inputs(counted, owner_id="alice", conversation_id="chat")
            assert "derived-from-tools" not in {candidate.id for candidate in inputs.history}
            assert "derived-from-tools" in inputs.blocked_ids
            assert inputs.tool_results == ()
            assert max(counted.counts("tool_calls")) <= DEPENDENCY_CLOSURE_LIMIT
            assert sum(counted.entity_counts("tool_calls")) <= TOOL_RESULT_LIMIT + DEPENDENCY_CLOSURE_LIMIT
            assert sum(counted.entity_counts("turns")) <= (
                HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER + DEPENDENCY_CLOSURE_LIMIT
            )
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_distinct_unloaded_tool_parents_fail_closed_within_the_closure_budget(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "distinct-tool-parents.db")
        try:
            async with sessions() as db:
                parents = await seed_turns(db, "chat", 200, prefix="parent")
                tools = seed_tools(parents, prefix="tool-distinct")
                db.add_all(tools)
                db.add(
                    Turn(
                        id="anchor-distinct",
                        conversation_id="chat",
                        request_id="anchor-distinct-request",
                        role="assistant",
                        text="Derived from many distinct tool parents",
                        status="completed",
                        created_at=stamp(500),
                        snapshot={
                            "derivation": {
                                "turn_id": parents[0],
                                "record_ids": [*[tool.id for tool in tools], "system"],
                            }
                        },
                    )
                )
                await db.commit()

            async with sessions() as db:
                anchor = await db.get(Turn, "anchor-distinct")
                counted = CountingSession(db)
                loaded: dict[str, Turn] = {"anchor-distinct": anchor}
                exceeded, closure_tools = await _dependency_closure(
                    counted, owner_id="alice", conversation_id="chat", loaded=loaded
                )
            loaded_parents = {turn_id for turn_id in loaded if turn_id != "anchor-distinct"}
            assert exceeded is True
            assert len(closure_tools) + len(loaded_parents) <= DEPENDENCY_CLOSURE_LIMIT
            assert loaded_parents == {call.turn_id for call, _ in closure_tools.values()}
            materialized = sum(counted.entity_counts("turns")) + sum(counted.entity_counts("tool_calls"))
            assert materialized == len(closure_tools) + len(loaded_parents)
            assert materialized <= DEPENDENCY_CLOSURE_LIMIT
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_shared_tool_parent_is_charged_once_and_exact_budget_succeeds(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "shared-tool-parent.db")
        try:
            async with sessions() as db:
                parent = (await seed_turns(db, "chat", 1, prefix="shared-parent"))[0]
                tools = seed_tools([parent] * 200, prefix="tool-shared")
                db.add_all(tools)
                exact_ids = [tool.id for tool in tools[:199]]
                over_ids = [tool.id for tool in tools]
                db.add_all(
                    [
                        Turn(
                            id="anchor-exact",
                            conversation_id="chat",
                            request_id="anchor-exact-request",
                            role="assistant",
                            text="Exactly the closure budget",
                            status="completed",
                            created_at=stamp(500),
                            snapshot={"derivation": {"turn_id": parent, "record_ids": [*exact_ids, "system"]}},
                        ),
                        Turn(
                            id="anchor-over",
                            conversation_id="chat",
                            request_id="anchor-over-request",
                            role="assistant",
                            text="One record over the closure budget",
                            status="completed",
                            created_at=stamp(501),
                            snapshot={"derivation": {"turn_id": parent, "record_ids": [*over_ids, "system"]}},
                        ),
                    ]
                )
                await db.commit()

            async with sessions() as db:
                anchor = await db.get(Turn, "anchor-exact")
                counted = CountingSession(db)
                loaded: dict[str, Turn] = {"anchor-exact": anchor}
                exceeded, closure_tools = await _dependency_closure(
                    counted, owner_id="alice", conversation_id="chat", loaded=loaded
                )
            assert exceeded is False
            assert len(closure_tools) == 199
            assert parent in loaded, "the shared parent is materialized once"
            materialized = sum(counted.entity_counts("turns")) + sum(counted.entity_counts("tool_calls"))
            assert materialized == 200
            assert materialized <= DEPENDENCY_CLOSURE_LIMIT

            async with sessions() as db:
                anchor = await db.get(Turn, "anchor-over")
                counted = CountingSession(db)
                loaded = {"anchor-over": anchor}
                exceeded, closure_tools = await _dependency_closure(
                    counted, owner_id="alice", conversation_id="chat", loaded=loaded
                )
            assert exceeded is True
            materialized = sum(counted.entity_counts("turns")) + sum(counted.entity_counts("tool_calls"))
            assert materialized <= DEPENDENCY_CLOSURE_LIMIT
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_mixed_turn_and_tool_references_share_one_exact_budget(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "mixed-budget.db")
        try:
            async with sessions() as db:
                plain = await seed_turns(db, "chat", 101, prefix="plain")
                parent = (await seed_turns(db, "chat", 1, prefix="mixed-parent"))[0]
                tools = seed_tools([parent] * 99, prefix="tool-mixed")
                db.add_all(tools)
                tool_ids = [tool.id for tool in tools]
                db.add_all(
                    [
                        Turn(
                            id="anchor-mixed-exact",
                            conversation_id="chat",
                            request_id="anchor-mixed-exact-request",
                            role="assistant",
                            text="Mixed references at the exact budget",
                            status="completed",
                            created_at=stamp(500),
                            snapshot={
                                "derivation": {
                                    "turn_id": plain[0],
                                    "record_ids": [*plain[:100], *tool_ids, "system"],
                                }
                            },
                        ),
                        Turn(
                            id="anchor-mixed-over",
                            conversation_id="chat",
                            request_id="anchor-mixed-over-request",
                            role="assistant",
                            text="Mixed references one over budget",
                            status="completed",
                            created_at=stamp(501),
                            snapshot={
                                "derivation": {
                                    "turn_id": plain[0],
                                    "record_ids": [*plain, *tool_ids, "system"],
                                }
                            },
                        ),
                    ]
                )
                await db.commit()

            async with sessions() as db:
                anchor = await db.get(Turn, "anchor-mixed-exact")
                counted = CountingSession(db)
                loaded: dict[str, Turn] = {"anchor-mixed-exact": anchor}
                exceeded, closure_tools = await _dependency_closure(
                    counted, owner_id="alice", conversation_id="chat", loaded=loaded
                )
            assert exceeded is False
            assert len(closure_tools) == 99
            materialized = sum(counted.entity_counts("turns")) + sum(counted.entity_counts("tool_calls"))
            assert materialized == 200
            assert materialized <= DEPENDENCY_CLOSURE_LIMIT

            async with sessions() as db:
                anchor = await db.get(Turn, "anchor-mixed-over")
                counted = CountingSession(db)
                loaded = {"anchor-mixed-over": anchor}
                exceeded, closure_tools = await _dependency_closure(
                    counted, owner_id="alice", conversation_id="chat", loaded=loaded
                )
            assert exceeded is True
            materialized = sum(counted.entity_counts("turns")) + sum(counted.entity_counts("tool_calls"))
            assert materialized <= DEPENDENCY_CLOSURE_LIMIT
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_bounded_inputs_preserve_compiler_revision_and_hash_invariants(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "compile.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 100)
                await seed_memories(db, "alice", "chat", 10)
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            compiled = compile_turn_context(
                revision=4,
                instructions="Rules",
                history=inputs.history,
                memories=inputs.memories.included,
                tool_results=inputs.tool_results,
                current_turn=ContextCandidate(id="current", role="user", text="Now", origin="history"),
                excluded_ids=inputs.excluded_ids,
            )
            snapshot = compiled.to_snapshot()
            validate_assembly(4, compiled.manifest, snapshot)
            assert compiled.manifest["context_revision"] == 4
            assert compiled.included_ids[-1] == "current"
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_exact_id_and_closure_reads_hide_another_conversations_temporary_memory(tmp_path):
    from app.domain.context import ContextCandidate
    from app.routes.worker import _model_request_memories
    from app.services.context_assembly import MemoryCandidates, _closure_page, _memory_rows_for_ids

    async def run():
        engine, sessions = await database(tmp_path / "scope-ids.db")
        try:
            async with sessions() as db:
                db.add(Conversation(id="chat-b", owner_id="alice"))
                await db.flush()
                await seed_memories(
                    db,
                    "alice",
                    "chat-b",
                    1,
                    prefix="temp",
                    scope="conversation",
                    source_conversation_id="chat-b",
                )
                await db.commit()
            async with sessions() as db:
                assert await _memory_rows_for_ids(db, "alice", "chat", ["temp-active-00000"]) == []
                visible = await _memory_rows_for_ids(db, "alice", "chat-b", ["temp-active-00000"])
                assert [row.id for row in visible] == ["temp-active-00000"]

                hidden, _ = await _closure_page(
                    db,
                    owner_id="alice",
                    conversation_id="chat",
                    chunk=["temp-active-00000"],
                    loaded={},
                    tools={},
                    frontier=set(),
                    budget=100,
                    fetched=0,
                )
                assert hidden is True
                resolved, _ = await _closure_page(
                    db,
                    owner_id="alice",
                    conversation_id="chat-b",
                    chunk=["temp-active-00000"],
                    loaded={},
                    tools={},
                    frontier=set(),
                    budget=100,
                    fetched=0,
                )
                assert resolved is False

                candidate = ContextCandidate(
                    id="temp-active-00000",
                    role="memory",
                    text="Temporary",
                    origin="memory",
                    status="active",
                )
                candidates = MemoryCandidates(included=(candidate,))
                assert await _model_request_memories(db, "alice", "chat", [candidate.id], candidates) == []
                unread = await _model_request_memories(db, "alice", "chat-b", [candidate.id], candidates)
                assert [row.id for row in unread] == [candidate.id]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_scope_predicate_precedes_the_preview_window(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "scope-window.db")
        try:
            async with sessions() as db:
                db.add(Conversation(id="chat-b", owner_id="alice"))
                await db.flush()
                # 600 newer temporary rows in another conversation would fill the
                # 500-row preview window before an older visible global row.
                await seed_memories(
                    db,
                    "alice",
                    "chat-b",
                    600,
                    prefix="foreign",
                    scope="conversation",
                    content_prefix="Trip foreign",
                    source_conversation_id="chat-b",
                )
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "global-old",
                            "owner_id": "alice",
                            "content": "Trip global old",
                            "embedding_model": "text-embedding-3-small",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "scope": "global",
                            "created_at": stamp(-1),
                            "updated_at": stamp(-1),
                        }
                    ],
                )
                await db.commit()
            async with sessions() as db:
                hits = await keyword_search(db, owner_id="alice", conversation_id="chat", query="trip", limit=20)
                assert [hit.id for hit in hits] == ["global-old"]
                recent = await recent_memories(db, owner_id="alice", conversation_id="chat", limit=20)
                assert [item.id for item in recent] == ["global-old"]
                mirror = await keyword_search(db, owner_id="alice", conversation_id="chat-b", query="trip", limit=20)
                assert mirror and all(hit.id.startswith("foreign-") for hit in mirror)
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_keyword_search_applies_sql_row_cap_before_scoring(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "keyword-cap.db")
        try:
            async with sessions() as db:
                await seed_memories(db, "alice", "chat", 1000)
                await db.commit()
            async with sessions() as db:
                counted = CountingSession(db)
                hits = await keyword_search(counted, owner_id="alice", conversation_id="chat", query="memory", limit=20)
            assert len(hits) == 20
            assert max(counted.counts("memories")) <= PREVIEW_SEARCH_ROW_LIMIT
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_sqlite_semantic_search_applies_candidate_cap(tmp_path):
    class ConstantEmbedder:
        async def embed(self, db, text):
            return (1.0,) + (0.0,) * 1535

    async def run():
        engine, sessions = await database(tmp_path / "semantic-cap.db")
        statements: list[str] = []

        def capture(connection, cursor, statement, parameters, context, executemany):
            statements.append(statement)

        event.listen(engine.sync_engine, "before_cursor_execute", capture)
        try:
            async with sessions() as db:
                await seed_memories(db, "alice", "chat", 1000)
                await db.execute(
                    update(Memory).where(Memory.owner_id == "alice").values(embedding=[1.0] + [0.0] * 1535)
                )
                await db.commit()
            hits = await MemoryService(engine, ConstantEmbedder()).search_memories("alice", "chat", "memory", 5)
            assert len(hits) == 5
            assert any("FROM memories" in statement and "LIMIT" in statement.upper() for statement in statements), (
                "SQLite semantic search must cap candidate rows in SQL"
            )
            assert SEARCH_CANDIDATE_LIMIT >= 5
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", capture)
            await engine.dispose()

    asyncio.run(run())


@pytest.mark.skipif(not POSTGRES_URL, reason="TEST_POSTGRES_URL is not set (disposable PostgreSQL only)")
def test_postgres_retrieval_plans_use_additive_indexes_with_bounded_rows():
    asyncio.run(_postgres_plan_and_bounds())


async def _postgres_plan_and_bounds():
    env = os.environ | {"DATABASE_URL": POSTGRES_URL}
    upgraded = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), "upgrade", "head"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert upgraded.returncode == 0, upgraded.stdout + upgraded.stderr
    engine = create_async_engine(POSTGRES_URL)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    owner, chat = f"pg-{uuid4()}", str(uuid4())
    run = uuid4().hex[:8]
    try:
        async with sessions() as db:
            db.add(Identity(id=owner, token_hash=owner, expires_at="2030"))
            await db.commit()
            db.add(Conversation(id=chat, owner_id=owner))
            await db.commit()
            await seed_memories(db, owner, chat, 3000, prefix=f"m-{run}")
            await seed_turns(db, chat, 3000, prefix=f"t-{run}")
            await db.commit()
            await db.execute(text("ANALYZE turns"))
            await db.execute(text("ANALYZE memories"))
            await db.execute(text("SET LOCAL enable_seqscan = off"))
            turn_plan = (
                await db.execute(
                    text(
                        "EXPLAIN (FORMAT JSON) SELECT id FROM turns "
                        "WHERE conversation_id = :chat AND status = 'completed' "
                        "ORDER BY created_at DESC, id DESC LIMIT :limit"
                    ),
                    {"chat": chat, "limit": HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER},
                )
            ).scalar_one()
            memory_plan = (
                await db.execute(
                    text(
                        "EXPLAIN (FORMAT JSON) SELECT id FROM memories "
                        "WHERE owner_id = :owner AND status = 'active' "
                        "ORDER BY updated_at DESC, id DESC LIMIT :limit"
                    ),
                    {"owner": owner, "limit": MEMORY_CANDIDATE_LIMIT},
                )
            ).scalar_one()
            indexes = set(
                (
                    await db.execute(
                        text("SELECT indexname FROM pg_indexes WHERE tablename IN ('turns','memories','tool_calls')")
                    )
                ).scalars()
            )
            await db.rollback()
        assert "ix_turns_conversation_status_created" in indexes
        assert "ix_memories_owner_status_updated" in indexes
        assert "ix_memories_supersedes_id" in indexes
        assert "ix_tool_calls_turn_state" in indexes
        assert "ix_turns_conversation_status_created" in str(turn_plan)
        assert "ix_memories_owner_status_updated" in str(memory_plan)
        for plan in (turn_plan, memory_plan):
            assert "Limit" in str(plan)
        async with sessions() as db:
            counted = CountingSession(db)
            inputs = await read_context_inputs(counted, owner_id=owner, conversation_id=chat)
        assert len(inputs.memories.included) <= MEMORY_CANDIDATE_LIMIT
        assert len(inputs.history) <= HISTORY_LIMIT
        assert max(counted.counts("memories")) <= MEMORY_CANDIDATE_LIMIT
        assert max(counted.counts("turns")) <= (
            HISTORY_LIMIT * HISTORY_WINDOW_MULTIPLIER + DEPENDENCY_CLOSURE_LIMIT + TOOL_RESULT_LIMIT
        )
    finally:
        await engine.dispose()


def test_reply_derived_from_a_blocked_tool_result_is_blocked(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "tool-reply.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-source",
                            "conversation_id": "chat",
                            "request_id": "old-source-request",
                            "role": "user",
                            "text": "I live in Tripoli",
                            "status": "completed",
                            "created_at": stamp(0),
                            "snapshot": None,
                        },
                        {
                            "id": "tool-parent",
                            "conversation_id": "chat",
                            "request_id": "tool-parent-request",
                            "role": "user",
                            "text": "What is the weather?",
                            "status": "completed",
                            "created_at": stamp(1),
                            "snapshot": {"included_record_ids": ["m-old", "system"]},
                        },
                        {
                            "id": "tool-consumer",
                            "conversation_id": "chat",
                            "request_id": "tool-consumer-request",
                            "role": "user",
                            "text": "And tomorrow?",
                            "status": "completed",
                            "created_at": stamp(700),
                            "snapshot": {"included_record_ids": ["tool-derived", "system"]},
                        },
                        {
                            "id": "derived-from-tool",
                            "conversation_id": "chat",
                            "request_id": "reply:tool-consumer",
                            "role": "assistant",
                            "text": "Tomorrow stays warm",
                            "status": "completed",
                            "created_at": stamp(701),
                            "snapshot": {"derivation": {"record_ids": ["tool-derived", "system"]}},
                        },
                    ],
                )
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "m-old",
                            "owner_id": "alice",
                            "content": "I live in Tripoli",
                            "embedding_model": "text-embedding-3-small",
                            "source_turn_id": "old-source",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "created_at": stamp(0),
                            "updated_at": stamp(0),
                        }
                    ],
                )
                await add_exclusion(db, "m-old", conversation_id="chat", owner_id="alice")
                db.add(
                    ToolCall(
                        id="tool-derived",
                        turn_id="tool-parent",
                        request_id="tool-derived-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            ids = {candidate.id for candidate in inputs.history}
            assert "derived-from-tool" not in ids
            assert "tool-consumer" in ids, "independent user history remains eligible"
            assert "tool-derived" not in {candidate.id for candidate in inputs.tool_results}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_reply_from_a_tool_outside_the_provider_window_is_blocked(tmp_path):
    async def run():
        engine, sessions = await database(tmp_path / "old-tool.db")
        try:
            async with sessions() as db:
                await seed_turns(db, "chat", 600)
                await db.execute(
                    insert(Turn),
                    [
                        {
                            "id": "old-tool-parent",
                            "conversation_id": "chat",
                            "request_id": "old-tool-parent-request",
                            "role": "user",
                            "text": "I live in Tripoli",
                            "status": "completed",
                            "created_at": stamp(0),
                            "snapshot": {"included_record_ids": ["m-old", "system"]},
                        },
                        {
                            "id": "reply-from-old-tool",
                            "conversation_id": "chat",
                            "request_id": "reply:old-tool-parent",
                            "role": "assistant",
                            "text": "Tripoli is still warm",
                            "status": "completed",
                            "created_at": stamp(800),
                            "snapshot": {"derivation": {"record_ids": ["tool-old", "system"]}},
                        },
                        {
                            "id": "unrelated-reply",
                            "conversation_id": "chat",
                            "request_id": "reply:turn-00599",
                            "role": "assistant",
                            "text": "Unrelated answer",
                            "status": "completed",
                            "created_at": stamp(801),
                            "snapshot": {"derivation": {"record_ids": ["turn-00599", "system"]}},
                        },
                    ],
                )
                await db.execute(
                    insert(Memory),
                    [
                        {
                            "id": "m-old",
                            "owner_id": "alice",
                            "content": "I live in Tripoli",
                            "embedding_model": "text-embedding-3-small",
                            "source_turn_id": "old-tool-parent",
                            "source_conversation_id": "chat",
                            "version": 1,
                            "status": "active",
                            "created_at": stamp(0),
                            "updated_at": stamp(0),
                        }
                    ],
                )
                await add_exclusion(db, "m-old", conversation_id="chat", owner_id="alice")
                db.add(
                    ToolCall(
                        id="tool-old",
                        turn_id="old-tool-parent",
                        request_id="tool-old-request",
                        name="get_current_weather",
                        state="completed",
                        result={"city": "Tripoli"},
                    )
                )
                # Push the old tool result outside the provider's latest-50 window.
                for index in range(55):
                    db.add(
                        ToolCall(
                            id=f"tool-new-{index:03d}",
                            turn_id="turn-00599",
                            request_id=f"tool-new-{index:03d}-request",
                            name="get_current_weather",
                            state="completed",
                            result={"city": "Tripoli"},
                        )
                    )
                await db.commit()
            async with sessions() as db:
                inputs = await read_context_inputs(db, owner_id="alice", conversation_id="chat")
            history_ids = {candidate.id for candidate in inputs.history}
            assert "reply-from-old-tool" not in history_ids
            assert "unrelated-reply" in history_ids
            assert "tool-old" not in {candidate.id for candidate in inputs.tool_results}
        finally:
            await engine.dispose()

    asyncio.run(run())
