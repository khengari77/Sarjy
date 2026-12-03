"""The automatic temporary-memory producer: flag, guards, strict JSON, budget and background safety."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from action_harness import say as worker_say
from app.config import Settings
from app.domain.contracts import SCOPE_CONVERSATION, SCOPE_GLOBAL
from app.infrastructure.database import Base, Conversation, Identity, Memory, Turn, now
from app.main import create_app
from app.routes import worker as worker_module
from app.services import memory_producer
from app.services.budget import reserve
from app.services.memory_producer import parse_facts_content, produce_temporary_facts
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest.fixture(autouse=True)
def _no_title_network(monkeypatch):
    async def no_title(*args, **kwargs):
        return None

    monkeypatch.setattr(worker_module, "generate_conversation_title", no_title)


async def _seed(tmp_path):
    file = tmp_path / "producer.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{file}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        db.add(Identity(id="owner", token_hash="hash", expires_at="2999-01-01T00:00:00+00:00"))
        db.add(Conversation(id="chat", owner_id="owner", title="Chat", revision=0))
        db.add(
            Turn(
                id="turn-user",
                conversation_id="chat",
                request_id="request-user",
                role="user",
                text="Hello, my name is Sam.",
                status="completed",
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        db.add(
            Turn(
                id="turn-assistant",
                conversation_id="chat",
                request_id="request-assistant",
                role="assistant",
                text="Nice to meet you, Sam.",
                status="completed",
                created_at="2026-01-01T00:00:01+00:00",
            )
        )
        await db.commit()
    return file, engine, sessions


def _transport(content: str, calls: list | None = None) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if calls is not None:
            calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.MockTransport(handler)


async def _memories(sessions) -> list[Memory]:
    async with sessions() as db:
        return list((await db.scalars(select(Memory).order_by(Memory.created_at, Memory.id))).all())


def _worker_settings(tmp_path, *, enabled: bool) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'worker.db'}",
        agent_service_secret="test-service-secret",
        temporary_memory_producer_enabled=enabled,
        deepseek_api_key="test-key",
        _env_file=None,
    )


def _worker_session(client, file):
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline)"
            " VALUES (?,?,?,?,?,?,?)",
            (
                "session",
                chat,
                owner,
                "room",
                "active",
                (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                json.dumps({}),
            ),
        )
    headers = {"x-agent-secret": "test-service-secret", "x-session-id": "session", "x-room-name": "room"}
    return owner, chat, headers


def _finalize(client, headers, text, *, status="completed", request_id="once", reply="A reply."):
    started = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text})
    assert started.status_code == 200, started.text
    turn_id = started.json()["turn_id"]
    response = client.post(
        "/internal/agent/turn/finalize",
        headers=headers,
        json={"turn_id": turn_id, "text": reply, "status": status},
    )
    return turn_id, response


def _memory_rows(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT scope, source_turn_id, content FROM memories").fetchall()


def test_flag_off_runs_nothing_and_writes_nothing(tmp_path, monkeypatch):
    calls = []

    async def fake_fetch(turns, **kwargs):
        calls.append(turns)
        return ["My name is Sam."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=False))) as client:
        _, _, headers = _worker_session(client, file)
        _, response = _finalize(client, headers, "Hello, my name is Sam.")
        assert response.status_code == 200

    assert calls == []
    assert _memory_rows(file) == []


def test_flag_on_finalize_writes_conversation_facts_with_the_source_turn(tmp_path, monkeypatch):
    async def fake_fetch(turns, **kwargs):
        return ["My name is Sam.", "I live in Benghazi."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        owner, chat, headers = _worker_session(client, file)
        _, response = _finalize(client, headers, "Hello, my name is Sam.", reply="Nice to meet you.")
        assert response.status_code == 200
        assistant_id = response.json()["id"]

    rows = _memory_rows(file)
    assert {content for _, _, content in rows} == {"My name is Sam.", "I live in Benghazi."}
    assert all(scope == SCOPE_CONVERSATION for scope, _, _ in rows)
    assert all(source_turn_id == assistant_id for _, source_turn_id, _ in rows)


@pytest.mark.parametrize("content", ["not json", '{"facts": "nope"}', '["My name is Sam."]', ""])
def test_malformed_model_json_writes_nothing(tmp_path, content):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        try:
            result = await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
                transport=_transport(content),
            )
            assert result == []
            assert await _memories(sessions) == []
        finally:
            await engine.dispose()

    asyncio.run(run())


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ('{"facts": ["I am one", "I am two", "I am three", "I am four"]}', ["I am one", "I am two", "I am three"]),
        ('{"facts": []}', []),
        ('{"facts": ["I am one", 2]}', []),
        # A third-person rewording is dropped; the first-person facts beside it are kept.
        ('{"facts": ["The user is called Sam", "My name is Sam", "Sam lives in the US"]}', ["My name is Sam"]),
        ('{"facts": ["اسمي سام"]}', ["اسمي سام"]),
    ],
)
def test_parse_facts_is_strict_and_truncates_to_three(content, expected):
    assert parse_facts_content(content) == expected


def test_the_prompt_keeps_today_only_facts_because_the_context_keeps_only_recent_turns():
    """Temporary memory stands in for turns that fell out of the context window, so a passing detail such as
    breakfast must be extracted; only the permanent path asks whether a fact lasts."""
    prompt = memory_producer.build_facts_messages([])[0]["content"]
    assert "durable" not in prompt.casefold()
    assert "only today" in prompt and "breakfast today" in prompt
    assert "Skip greetings, questions, requests and commands" in prompt


def test_more_than_three_facts_write_only_three(tmp_path):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        try:
            facts = ["I live in Benghazi", "My name is Sam", "I work as a teacher", "I have a cat named Tom"]
            result = await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
                transport=_transport(json.dumps({"facts": facts})),
            )
            assert len(result) == 3
            assert {row.content for row in await _memories(sessions)} == set(facts[:3])
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_credential_fact_is_rejected_without_breaking_the_others(tmp_path):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        try:
            body = json.dumps({"facts": ["my password is hunter2", "I live in Benghazi"]})
            await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
                transport=_transport(body),
            )
            assert [row.content for row in await _memories(sessions)] == ["I live in Benghazi"]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_exhausted_budget_is_a_quiet_no_op(tmp_path):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        calls = []
        try:
            async with sessions() as db:
                await reserve(db, "memory_producer", units=1, limit=1)
            result = await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
                transport=_transport('{"facts": ["I live in Benghazi"]}', calls),
                budget_limit=1,
            )
            assert result == []
            assert calls == []
            assert await _memories(sessions) == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_chat_deleted_during_the_model_call_writes_nothing_and_does_not_raise(tmp_path, monkeypatch):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        try:

            async def delete_then_return(turns, **kwargs):
                async with sessions() as db:
                    conversation = await db.get(Conversation, "chat")
                    conversation.deleted_at = now()
                    await db.commit()
                return ["I live in Benghazi"]

            monkeypatch.setattr(memory_producer, "fetch_temporary_facts", delete_then_return)
            result = await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
            )
            assert len(result) == 1
            assert await _memories(sessions) == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_repeating_the_same_pass_is_idempotent(tmp_path):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        try:
            for _ in range(2):
                await produce_temporary_facts(
                    sessions,
                    conversation_id="chat",
                    owner_id="owner",
                    turn_id="turn-assistant",
                    api_key="test-key",
                    transport=_transport('{"facts": ["I live in Benghazi"]}'),
                )
            assert len(await _memories(sessions)) == 1
        finally:
            await engine.dispose()

    asyncio.run(run())


# A chat rename names things ("my sister's wedding") but is a command, not news about the user (#42).
@pytest.mark.parametrize("command", ["turn memory off", "rename this chat to my sister's wedding"])
def test_a_command_turn_schedules_nothing(tmp_path, monkeypatch, command):
    calls = []

    async def fake_fetch(turns, **kwargs):
        calls.append(turns)
        return ["My name is Sam."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        _, _, headers = _worker_session(client, file)
        _, response = _finalize(client, headers, command)
        assert response.status_code == 200

    assert calls == []
    assert _memory_rows(file) == []


def test_a_failed_turn_schedules_nothing(tmp_path, monkeypatch):
    calls = []

    async def fake_fetch(turns, **kwargs):
        calls.append(turns)
        return ["My name is Sam."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        _, _, headers = _worker_session(client, file)
        _, response = _finalize(client, headers, "Hello there", status="failed", reply="")
        assert response.status_code == 200

    assert calls == []
    assert _memory_rows(file) == []


def test_a_producer_error_never_affects_finalize(tmp_path, monkeypatch):
    async def explode(*args, **kwargs):
        raise RuntimeError("producer failed")

    monkeypatch.setattr(memory_producer, "produce_temporary_facts", explode)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        _, _, headers = _worker_session(client, file)
        _, response = _finalize(client, headers, "Hello there")
        assert response.status_code == 200
        assert response.json()["id"]

    assert _memory_rows(file) == []


def test_memory_off_still_produces_only_temporary_facts(tmp_path, monkeypatch):
    async def fake_fetch(turns, **kwargs):
        return ["My name is Sam."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        _, chat, headers = _worker_session(client, file)
        assert client.put(f"/v1/conversations/{chat}/memory-mode", json={"mode": "off"}).status_code == 200
        _, response = _finalize(client, headers, "Hello, my name is Sam.")
        assert response.status_code == 200

    rows = _memory_rows(file)
    assert [scope for scope, _, _ in rows] == [SCOPE_CONVERSATION]
    assert SCOPE_GLOBAL not in {scope for scope, _, _ in rows}


def test_memory_off_copy_is_flag_aware(tmp_path, monkeypatch):
    async def no_facts(*args, **kwargs):
        return []

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", no_facts)

    def off_spoken(enabled):
        settings = Settings(
            database_url=f"sqlite+aiosqlite:///{tmp_path / f'copy-{enabled}.db'}",
            temporary_memory_producer_enabled=enabled,
            agent_service_secret="test-service-secret",
            _env_file=None,
        )
        with TestClient(create_app(settings)) as client:
            client.post("/v1/demo-session")
            chat = client.post("/v1/conversations").json()["id"]
            response = worker_say(client, chat, "Turn memory off.", request="r1")
            assert response.status_code == 200, response.text
            return response.json()["result"]["spoken"]

    assert off_spoken(False) == "Memory is off for this chat."
    assert off_spoken(True) == (
        "Memory off for this chat. I'll still keep facts from this conversation until you delete it."
    )


def test_a_wordle_turn_schedules_nothing(tmp_path, monkeypatch):
    calls = []

    async def fake_fetch(turns, **kwargs):
        calls.append(turns)
        return ["I like the word crane."]

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    file = tmp_path / "worker.db"
    with TestClient(create_app(_worker_settings(tmp_path, enabled=True))) as client:
        _, _, headers = _worker_session(client, file)
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "guess", "text": "crane", "wordle_open": True},
        )
        assert started.status_code == 200, started.text
        response = client.post(
            "/internal/agent/turn/finalize",
            headers=headers,
            json={"turn_id": started.json()["turn_id"], "text": "Not quite.", "status": "completed"},
        )
        assert response.status_code == 200

    assert calls == []
    assert _memory_rows(file) == []


def test_the_model_reads_only_the_user_turns_and_is_asked_for_first_person_facts(tmp_path):
    async def run():
        _, engine, sessions = await _seed(tmp_path)
        calls = []
        try:
            await produce_temporary_facts(
                sessions,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-assistant",
                api_key="test-key",
                transport=_transport('{"facts": ["The user is called Sam.", "My name is Sam."]}', calls),
            )
            [request] = calls
            system, user = request["messages"]
            assert "first person" in system["content"]
            assert user["content"] == "User: Hello, my name is Sam."
            # The third-person rewording is dropped before the writer; only the user's own wording is kept.
            assert [row.content for row in await _memories(sessions)] == ["My name is Sam."]
        finally:
            await engine.dispose()

    asyncio.run(run())
