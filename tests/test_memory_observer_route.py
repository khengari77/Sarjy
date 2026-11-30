"""The background Jev memory observer: flag, guards, Jev/DeepSeek fakes, save/ask and idempotency."""

import asyncio
import sqlite3
from contextlib import closing

import pytest
from app.domain.routing import JEV_MODEL
from app.infrastructure.database import Base, ContextOperation, Conversation, Identity, Memory, Turn
from app.main import create_app
from app.services import memory_observer
from app.services.memory_observer import run_memory_observer
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured, memory_rows, set_mode


def answers(*, fact="yes", tier="normal", negation="no", confidence=0.99):
    def answer(choice):
        return {"type": "choice", "choice": choice, "confidence": confidence}

    return {
        "model": JEV_MODEL,
        "answers": {"fact": answer(fact), "tier": answer(tier), "negation": answer(negation)},
    }


class FakeJev:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def ask(self, request_id, body):
        self.calls.append((request_id, body))
        if self.error is not None:
            raise self.error
        return self.response


def app_for(settings_value, jev):
    app = create_app(settings_value, embedding_adapter=FakeEmbedder())
    app.state.ui_classifier = jev
    return app


def start_turn(client, headers, text, request_id="once"):
    started = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text})
    assert started.status_code == 200, started.text
    return started.json()["turn_id"]


def finalize(client, headers, turn_id, *, reply="A reply.", status="completed"):
    return client.post(
        "/internal/agent/turn/finalize",
        headers=headers,
        json={"turn_id": turn_id, "text": reply, "status": status},
    )


def _rows(file, table, columns="*"):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(f"SELECT {columns} FROM {table}").fetchall()


def _fake_fact(monkeypatch, fact):
    async def fake(user_text, **kwargs):
        return fact

    monkeypatch.setattr(memory_observer, "fetch_observer_fact", fake)


def test_flag_off_runs_nothing(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    app = app_for(base.model_copy(update={"memory_observer_enabled": False, "deepseek_api_key": "test-key"}), jev)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        turn_id = start_turn(client, headers, "My name is Sam.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert jev.calls == []
    assert memory_rows(file) == []


def test_auto_mode_saves_a_normal_fact_with_a_journal_entry(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "My name is Sam.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert len(jev.calls) == 1
    assert [row[0] for row in memory_rows(file)] == ["My name is Sam"]
    assert _rows(file, "context_operations", "command_type") == [("memory_auto_save",)]


@pytest.mark.parametrize("text", ["My password is hunter2", "My phone number is 4155552671"])
def test_credential_or_long_number_never_calls_jev(tmp_path, monkeypatch, text):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, text)
        assert finalize(client, headers, turn_id).status_code == 200

    assert jev.calls == []
    assert memory_rows(file) == []


def test_a_declined_spoken_proposal_is_never_saved_by_the_observer(tmp_path, monkeypatch):
    """Turn start armed "should I remember?"; the user's "no" must win over the background observer."""
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "r1", "text": "Remember that my name is Sam."},
        ).json()
        proposal = started["memory_proposal"]
        assert proposal is not None
        assert finalize(client, headers, started["turn_id"]).status_code == 200
        declined = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": proposal["token"], "decision": "discard"},
        )
        assert declined.status_code == 200, declined.text

    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_ask_and_off_modes_never_call_jev(tmp_path, monkeypatch, mode):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, mode)
        turn_id = start_turn(client, headers, "My name is Sam.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert jev.calls == []
    assert memory_rows(file) == []


def test_a_turn_that_already_used_a_memory_tool_is_skipped(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "My name is Sam.")
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO tool_calls (id,turn_id,request_id,name,state) VALUES (?,?,?,?,?)",
                ("call", turn_id, "request", "memory_propose", "completed"),
            )
        assert finalize(client, headers, turn_id).status_code == 200

    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("response", [None, {"model": JEV_MODEL, "answers": {}}])
def test_jev_none_or_malformed_writes_nothing(tmp_path, monkeypatch, response):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(response)
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "My name is Sam.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert len(jev.calls) == 1
    assert memory_rows(file) == []


def test_jev_timeout_exception_writes_nothing(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(error=TimeoutError())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "My name is Sam.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert len(jev.calls) == 1
    assert memory_rows(file) == []


def test_a_health_keyword_floor_is_not_saved_silently(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I take metformin for diabetes.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers(tier="normal"))
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "I take metformin for diabetes.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert len(jev.calls) == 1
    assert memory_rows(file) == []
    # ASK keeps one pending proposal for the browser card instead of saving without consent.
    assert [row[0] for row in _rows(file, "memory_write_requests", "state")] == ["proposed"]


def test_a_non_latin_fact_is_not_saved(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "أنا أعيش في بنغازي.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(
        app_for(base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k"}), jev)
    ) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "auto")
        turn_id = start_turn(client, headers, "أنا أعيش في بنغازي.")
        assert finalize(client, headers, turn_id).status_code == 200

    assert memory_rows(file) == []


async def _seed(tmp_path, *, deleted=False):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'observer.db'}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        db.add(Identity(id="owner", token_hash="hash", expires_at="2999-01-01T00:00:00+00:00"))
        db.add(
            Conversation(
                id="chat",
                owner_id="owner",
                title="Chat",
                revision=0,
                memory_mode="auto",
                deleted_at="2026-01-01T00:00:00+00:00" if deleted else None,
            )
        )
        db.add(
            Turn(
                id="turn-user",
                conversation_id="chat",
                request_id="request-user",
                role="user",
                text="My name is Sam.",
                status="completed",
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        await db.commit()
    return engine, sessions


def test_the_same_turn_twice_writes_one_memory(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")

    async def run():
        engine, sessions = await _seed(tmp_path)
        try:
            jev = FakeJev(answers())
            for _ in range(2):
                await run_memory_observer(
                    sessions,
                    jev=jev,
                    conversation_id="chat",
                    owner_id="owner",
                    turn_id="turn-user",
                    user_text="My name is Sam.",
                    deepseek_api_key="k",
                    budget_limit=1000,
                    embedder=FakeEmbedder(),
                    secret="proposal-secret",
                    reserve_budget=False,
                )
            async with sessions() as db:
                memories = list((await db.scalars(select(Memory))).all())
                operations = int(await db.scalar(select(func.count()).select_from(ContextOperation)))
            assert len(memories) == 1
            assert operations == 1
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_deleted_conversation_writes_nothing(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")

    async def run():
        engine, sessions = await _seed(tmp_path, deleted=True)
        try:
            jev = FakeJev(answers())
            await run_memory_observer(
                sessions,
                jev=jev,
                conversation_id="chat",
                owner_id="owner",
                turn_id="turn-user",
                user_text="My name is Sam.",
                deepseek_api_key="k",
                budget_limit=1000,
                embedder=FakeEmbedder(),
                secret="proposal-secret",
                reserve_budget=False,
            )
            assert jev.calls == []
            async with sessions() as db:
                assert list((await db.scalars(select(Memory))).all()) == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_observer_failure_never_escapes(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(memory_observer, "_observe", boom)

    async def run():
        await run_memory_observer(
            None,  # type: ignore[arg-type]
            jev=FakeJev(answers()),
            conversation_id="chat",
            owner_id="owner",
            turn_id="turn-user",
            user_text="hello",
            deepseek_api_key="k",
            budget_limit=1,
            embedder=None,
            secret="secret",
        )

    asyncio.run(run())
