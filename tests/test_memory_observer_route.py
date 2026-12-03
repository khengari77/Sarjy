"""The background Jev memory observer route: flag, guards, Jev/DeepSeek fakes, the returned change and idempotency.

The worker calls ``POST /internal/agent/memory/observe`` after a completed finalize and publishes the returned change
(the app's "Remembered" note with Undo). Every test drives the real turn/start and turn/finalize routes first.
"""

import asyncio
import sqlite3
from contextlib import closing

import pytest
from app.domain.routing import JEV_MODEL
from app.infrastructure.database import Base, ContextOperation, Conversation, Identity, Memory, Turn
from app.main import create_app
from app.services import memory_observer, memory_producer, titles
from app.services.memory_observer import run_memory_observer, turn_in_wordle
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured, memory_rows, set_mode

OBSERVE = "/internal/agent/memory/observe"
# The regex captures none of these, so the observer must ask DeepSeek for the wording.
FREE_FORM = "Green tea has become my thing lately."


def answers(*, fact="yes", tier="normal", negation="no", confidence=0.99):
    def answer(choice):
        return {"type": "choice", "choice": choice, "confidence": confidence}

    return {
        "model": JEV_MODEL,
        "answers": {"fact": answer(fact), "tier": answer(tier), "negation": answer(negation)},
    }


def replacement_answers(body, replaces):
    """Jev's answer to a replacement request: "yes" only for the saved facts named in ``replaces``."""
    asked = body["questions"]
    saved = {key: question["instructions"] for key, question in asked.items()}
    return {
        "model": JEV_MODEL,
        "answers": {
            key: {
                "type": "choice",
                "choice": "yes" if any(f'"{fact}"' in text for fact in replaces) else "no",
                "confidence": 0.99,
            }
            for key, text in saved.items()
        },
    }


class FakeJev:
    """The observer's questions get ``response``; a replacement question says "yes" only to ``replaces``."""

    def __init__(self, response=None, error=None, *, replaces=(), replacement=None):
        self.response = response
        self.error = error
        self.replaces = replaces
        self.replacement = replacement
        self.calls = []

    async def ask(self, request_id, body):
        self.calls.append((request_id, body))
        if self.error is not None:
            raise self.error
        if any(key.startswith("replaces_") for key in body["questions"]):
            if self.replacement is not None:
                return self.replacement
            return replacement_answers(body, self.replaces)
        return self.response

    def observer_calls(self):
        return [call for call in self.calls if "fact" in call[1]["questions"]]

    def replacement_calls(self):
        return [call for call in self.calls if "replaces_0" in call[1]["questions"]]


class FakeFact:
    """Stands in for the one DeepSeek extraction call and counts it."""

    def __init__(self, fact):
        self.fact = fact
        self.calls = 0

    async def __call__(self, user_text, **kwargs):
        self.calls += 1
        return self.fact


@pytest.fixture(autouse=True)
def _no_provider_network(monkeypatch):
    """These apps carry a fake DeepSeek key, and finalize schedules a title (and possibly a temporary-fact
    pass) in the background. Without this stub each exchange sent a real request to api.deepseek.com and left
    its socket for the garbage collector, which pytest reported against whichever test was running."""

    async def no_title(*_args, **_kwargs):
        return None

    async def no_facts(*_args, **_kwargs):
        return []

    monkeypatch.setattr(titles, "fetch_title", no_title)
    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", no_facts)


def _fake_fact(monkeypatch, fact):
    fake = FakeFact(fact)
    monkeypatch.setattr(memory_observer, "fetch_observer_fact", fake)
    return fake


def app_for(settings_value, jev):
    app = create_app(settings_value, embedding_adapter=FakeEmbedder())
    app.state.ui_classifier = jev
    return app


def enabled(base, **overrides):
    return base.model_copy(update={"memory_observer_enabled": True, "deepseek_api_key": "k", **overrides})


def start(client, headers, text, request_id="once", **extra):
    started = client.post(
        "/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text, **extra}
    )
    assert started.status_code == 200, started.text
    return started.json()


def finalize(client, headers, turn_id, *, reply="A reply.", status="completed"):
    response = client.post(
        "/internal/agent/turn/finalize",
        headers=headers,
        json={"turn_id": turn_id, "text": reply, "status": status},
    )
    assert response.status_code == 200, response.text


def observe(client, headers, turn_id):
    response = client.post(OBSERVE, headers=headers, json={"turn_id": turn_id})
    assert response.status_code == 200, response.text
    return response.json()["change"]


def exchange(client, headers, text, *, status="completed", request_id="once", **extra):
    """One user turn through start, finalize and observe, exactly as the worker drives it."""
    turn_id = start(client, headers, text, request_id, **extra)["turn_id"]
    finalize(client, headers, turn_id, status=status)
    return turn_id, observe(client, headers, turn_id)


def chat_with(client, file, mode="auto"):
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    headers = add_turn_session(file, chat, owner)
    set_mode(file, owner, mode)
    return headers


def _rows(file, table, columns="*"):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(f"SELECT {columns} FROM {table}").fetchall()


def test_flag_off_answers_no_change_and_calls_nothing(tmp_path, monkeypatch):
    fake = _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base, memory_observer_enabled=False), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM)

    assert change is None
    assert jev.calls == [] and fake.calls == 0
    assert memory_rows(file) == []


def test_finalize_alone_never_runs_the_observer(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        turn_id = start(client, headers, FREE_FORM)["turn_id"]
        finalize(client, headers, turn_id)

    assert jev.calls == []
    assert memory_rows(file) == []


def test_a_saved_fact_returns_the_change_the_app_shows_and_undo_removes_it(tmp_path, monkeypatch):
    fake = _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM)

        assert change["kind"] == "memory_saved"
        assert change["label"] == "Remembered: I like green tea"
        assert change["undoable"] is True and change["memory_id"]
        assert fake.calls == 1 and len(jev.calls) == 1
        assert [(row[0], row[2]) for row in memory_rows(file)] == [("I like green tea", "active")]
        assert _rows(file, "context_operations", "command_type, outcome") == [("memory_auto_save", "applied")]

        undone = client.post(f"/v1/changes/{change['id']}/undo")
        assert undone.status_code == 200, undone.text
        assert undone.json()["changed"] is True
    assert _rows(file, "context_operations", "outcome") == [("undone",)]


def test_deepseek_words_every_fact_even_one_the_regex_would_capture(tmp_path, monkeypatch):
    fake = _fake_fact(monkeypatch, "I live in Benghazi.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, "I live in Benghazi.")

    assert fake.calls == 1
    assert change is not None
    assert [row[0] for row in memory_rows(file)] == ["I live in Benghazi"]


def test_auto_mode_never_arms_a_spoken_question_at_turn_start(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        started = start(client, headers, "Remember that my name is Sam.")
        assert started["memory_proposal"] is None
        assert "Ask the user to confirm" not in str(started["context"])
        finalize(client, headers, started["turn_id"])
        change = observe(client, headers, started["turn_id"])

    assert change is not None and change["kind"] == "memory_saved"
    assert [row[0] for row in memory_rows(file)] == ["My name is Sam"]


def test_ask_mode_still_arms_the_spoken_question_and_the_observer_stays_out(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "My name is Sam.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file, "ask")
        started = start(client, headers, "Remember that my name is Sam.")
        assert started["memory_proposal"] is not None
        finalize(client, headers, started["turn_id"])
        assert observe(client, headers, started["turn_id"]) is None

    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("text", ["My password is hunter2", "My phone number is 4155552671"])
def test_credential_or_long_number_never_calls_jev(tmp_path, monkeypatch, text):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, text)

    assert change is None
    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_ask_and_off_modes_never_call_jev(tmp_path, monkeypatch, mode):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file, mode)
        _, change = exchange(client, headers, FREE_FORM)

    assert change is None
    assert jev.calls == []
    assert memory_rows(file) == []


def test_a_wordle_turn_is_never_observed(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM, wordle_open=True)

    assert change is None
    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("status", ["interrupted", "failed"])
def test_an_unfinished_reply_is_never_observed(tmp_path, monkeypatch, status):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM, status=status)

    assert change is None
    assert jev.calls == []


# A chat rename names things ("my sister's wedding") but is a command, not news about the user (#42).
@pytest.mark.parametrize("command", ["dark mode", "rename this chat to my sister's wedding"])
def test_a_voice_command_is_never_observed(tmp_path, monkeypatch, command):
    _fake_fact(monkeypatch, "My sister is getting married.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, command)

    assert change is None
    assert jev.calls == []


def test_a_turn_that_already_used_a_memory_tool_is_skipped(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        turn_id = start(client, headers, FREE_FORM)["turn_id"]
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO tool_calls (id,turn_id,request_id,name,state) VALUES (?,?,?,?,?)",
                ("call", turn_id, "request", "memory_propose", "completed"),
            )
        finalize(client, headers, turn_id)
        assert observe(client, headers, turn_id) is None

    assert jev.calls == []
    assert memory_rows(file) == []


def test_a_save_the_tool_refused_still_leaves_the_turn_to_the_observer(tmp_path, monkeypatch):
    # Hosted 3 Dec: on "I also really like espresso" the model re-sent "I live in Dubai"; the tool answered "already
    # saved" and the espresso fact was lost because any memory tool call skipped the observer.
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        turn_id = start(client, headers, FREE_FORM)["turn_id"]
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO tool_calls (id,turn_id,request_id,name,state,result) VALUES (?,?,?,?,?,?)",
                (
                    "call",
                    turn_id,
                    "request",
                    "memory_propose",
                    "completed",
                    '{"status": "rejected", "error": "MEMORY_ALREADY_SAVED"}',
                ),
            )
        finalize(client, headers, turn_id)
        assert observe(client, headers, turn_id) is not None

    assert jev.calls
    assert [row for row in memory_rows(file) if "green tea" in str(row)]


def test_a_turn_from_another_chat_is_never_observed(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        first = chat_with(client, file)
        turn_id = start(client, first, FREE_FORM)["turn_id"]
        finalize(client, first, turn_id)
        chat = client.post("/v1/conversations").json()["id"]
        owner = _rows(file, "conversations", "owner_id")[0][0]
        other = add_turn_session(file, chat, owner, identifier="other-session")
        response = client.post(OBSERVE, headers=other, json={"turn_id": turn_id})
        assert response.status_code == 200 and response.json()["change"] is None

    assert jev.calls == []
    assert memory_rows(file) == []


@pytest.mark.parametrize("response", [None, {"model": JEV_MODEL, "answers": {}}])
def test_jev_none_or_malformed_writes_nothing(tmp_path, monkeypatch, response):
    fake = _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(response)
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM)

    assert change is None
    assert len(jev.calls) == 1 and fake.calls == 0
    assert memory_rows(file) == []


def test_jev_timeout_exception_writes_nothing(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(error=TimeoutError())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, FREE_FORM)

    assert change is None
    assert len(jev.calls) == 1
    assert memory_rows(file) == []


def test_a_fact_jev_is_unsure_about_is_still_saved_with_undo(tmp_path, monkeypatch):
    # 2 Dec: "I've built Sergei", "I have a project called Electrosolve" and others were rated below 0.85, left
    # pending and never asked about, so nothing became permanent. Automatic mode now saves them with Undo.
    _fake_fact(monkeypatch, "I have a project called Electrosolve.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers(confidence=0.6))
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, "I have a project called Electrosolve.")

    assert change is not None and change["label"].startswith("Remembered:")
    assert [content for (content,) in _rows(file, "memories", "content")] == ["I have a project called Electrosolve"]


def test_a_health_fact_is_saved_with_undo_in_automatic_mode(tmp_path, monkeypatch):
    # Owner, 2 Dec: Automatic mode never asks; health details are saved too and the app shows Undo.
    _fake_fact(monkeypatch, "I take metformin for diabetes.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers(tier="normal"))
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, "I take metformin for diabetes.")

    assert change is not None and change["label"].startswith("Remembered:")
    assert len(jev.calls) == 1
    states = [row[0] for row in _rows(file, "memory_write_requests", "state")]
    assert "saved" in states and "proposed" not in states and "claimed" not in states


def test_a_non_latin_fact_is_not_saved(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "أنا أعيش في بنغازي.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base), jev)) as client:
        headers = chat_with(client, file)
        _, change = exchange(client, headers, "أنا أعيش في بنغازي.")

    assert change is None
    assert memory_rows(file) == []


async def _seed(tmp_path, *, deleted=False, snapshot=None):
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
                text=FREE_FORM,
                status="completed",
                snapshot=snapshot,
                created_at="2026-01-01T00:00:00+00:00",
            )
        )
        db.add(
            Turn(
                id="turn-reply",
                conversation_id="chat",
                request_id="reply:turn-user",
                role="assistant",
                text="Nice.",
                status="completed",
                created_at="2026-01-01T00:00:01+00:00",
            )
        )
        await db.commit()
    return engine, sessions


async def _observe_seeded(sessions, jev):
    return await run_memory_observer(
        sessions,
        jev=jev,
        conversation_id="chat",
        owner_id="owner",
        turn_id="turn-user",
        deepseek_api_key="k",
        budget_limit=1000,
        embedder=FakeEmbedder(),
        secret="proposal-secret",
        reserve_budget=False,
    )


def test_the_same_turn_twice_writes_one_memory_and_one_change(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")

    async def run():
        engine, sessions = await _seed(tmp_path)
        try:
            jev = FakeJev(answers())
            first = await _observe_seeded(sessions, jev)
            second = await _observe_seeded(sessions, jev)
            async with sessions() as db:
                memories = list((await db.scalars(select(Memory))).all())
                operations = int(await db.scalar(select(func.count()).select_from(ContextOperation)))
            assert first is not None and second is None
            assert len(memories) == 1
            assert operations == 1
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_deleted_conversation_writes_nothing(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")

    async def run():
        engine, sessions = await _seed(tmp_path, deleted=True)
        try:
            jev = FakeJev(answers())
            assert await _observe_seeded(sessions, jev) is None
            assert jev.calls == []
            async with sessions() as db:
                assert list((await db.scalars(select(Memory))).all()) == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_a_turn_with_an_armed_spoken_proposal_is_never_observed(tmp_path, monkeypatch):
    _fake_fact(monkeypatch, "I like green tea.")

    async def run():
        engine, sessions = await _seed(
            tmp_path, snapshot={"memory_proposal": {"confirmation_id": "c1", "confirmation_revision": 1}}
        )
        try:
            jev = FakeJev(answers())
            assert await _observe_seeded(sessions, jev) is None
            assert jev.calls == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_turn_in_wordle_reads_only_a_true_flag():
    assert turn_in_wordle(Turn(snapshot={"wordle_open": True})) is True
    assert turn_in_wordle(Turn(snapshot={"wordle_open": False})) is False
    assert turn_in_wordle(Turn(snapshot=None)) is False


def test_observer_failure_never_escapes(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(memory_observer, "_observe", boom)

    async def run():
        return await run_memory_observer(
            None,  # type: ignore[arg-type]
            jev=FakeJev(answers()),
            conversation_id="chat",
            owner_id="owner",
            turn_id="turn-user",
            deepseek_api_key="k",
            budget_limit=1,
            embedder=None,
            secret="secret",
        )

    assert asyncio.run(run()) is None


def test_an_observer_save_never_retires_a_pending_forget_preview(tmp_path, monkeypatch):
    """The observer's proposal is never asked aloud, so a forget the user is confirming stays armed."""
    from app.services import memory_tools

    _fake_fact(monkeypatch, "I like green tea.")
    retired: list[str] = []

    async def counting_discard(db, *, owner_id, conversation_id):
        retired.append(conversation_id)

    monkeypatch.setattr(memory_tools, "discard_pending", counting_discard)

    async def run():
        engine, sessions = await _seed(tmp_path)
        try:
            assert await _observe_seeded(sessions, FakeJev(answers())) is not None
        finally:
            await engine.dispose()

    asyncio.run(run())
    assert retired == []
