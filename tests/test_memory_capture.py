import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from action_harness import create_memory
from app.config import Settings
from app.domain.budget import OPENAI_DAILY_MICRO_USD, budget_day
from app.domain.memory_capture import parse_capture
from app.infrastructure.database import Memory
from app.main import create_app
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder


def configured(tmp_path, **overrides):
    file = tmp_path / "capture.db"
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
        **overrides,
    )
    return file, settings


def add_turn_session(file, chat, owner, identifier="session"):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) VALUES (?,?,?,?,?,?,?)",
            (
                identifier,
                chat,
                owner,
                f"room-{identifier}",
                "active",
                (datetime.now(UTC) + timedelta(minutes=10)).isoformat(),
                json.dumps({}),
            ),
        )
        db.commit()
    return {"x-agent-secret": "test-service-secret", "x-session-id": identifier, "x-room-name": f"room-{identifier}"}


def turn(client, headers, text, request_id):
    return client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text})


def set_mode(file, owner, mode):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO user_settings (owner_id,speaking_speed,captions_visible,response_preference,"
            "memory_mode,revision,updated_at) VALUES (?,?,?,?,?,?,?)",
            (owner, 1.0, 1, "automatic", mode, 1, "2026-11-25T00:00:00+00:00"),
        )


@contextmanager
def ask_mode(file):
    """Briefly put every account and chat in ``ask`` mode, then restore exactly what was stored.

    Auto mode never arms a spoken proposal at turn start (act, show, undo), so a test that needs a recorded, signed
    proposal for the auto route mints it in ask mode. The token itself carries no mode.
    """
    with closing(sqlite3.connect(file)) as db, db:
        accounts = db.execute("SELECT owner_id, memory_mode FROM user_settings").fetchall()
        chats = db.execute("SELECT id, owner_id, memory_mode FROM conversations").fetchall()
        missing = {owner for _, owner, _ in chats} - {owner for owner, _ in accounts}
        for owner in missing:
            db.execute(
                "INSERT INTO user_settings (owner_id,speaking_speed,captions_visible,response_preference,"
                "memory_mode,revision,updated_at) VALUES (?,1.0,1,'automatic','ask',1,'2026-11-25T00:00:00+00:00')",
                (owner,),
            )
        db.execute("UPDATE user_settings SET memory_mode = 'ask'")
        db.execute("UPDATE conversations SET memory_mode = NULL")
    try:
        yield
    finally:
        with closing(sqlite3.connect(file)) as db, db:
            for owner in missing:
                db.execute("DELETE FROM user_settings WHERE owner_id = ?", (owner,))
            for owner, mode in accounts:
                db.execute("UPDATE user_settings SET memory_mode = ? WHERE owner_id = ?", (mode, owner))
            for chat, _, mode in chats:
                db.execute("UPDATE conversations SET memory_mode = ? WHERE id = ?", (mode, chat))


def memory_rows(file):
    with closing(sqlite3.connect(file)) as db, db:
        return db.execute(
            "SELECT content, version, status, source_turn_id FROM memories ORDER BY created_at"
        ).fetchall()


def seed_memory(file, owner, chat, memory_id, content, subject, scope="conversation"):
    stamp = "2026-11-27T00:00:00+00:00"
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO memories (id,owner_id,content,subject,scope,embedding_model,"
            "source_conversation_id,version,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,1,'active',?,?)",
            (memory_id, owner, content, subject, scope, "text-embedding-3-small", chat, stamp, stamp),
        )
        db.commit()


def confirm_replace(client, headers, detail):
    assert detail["code"] == "MEMORY_CLARIFICATION_REQUIRED"
    return client.post(
        "/internal/agent/memory/confirm",
        headers=headers,
        json={"token": detail["token"], "decision": "replace"},
    )


def test_parse_explicit_and_ordinary_but_not_negated_or_quoted():
    assert parse_capture("Remember that I prefer tea").text == "I prefer tea"
    assert parse_capture("Don't forget my budget is 300 USD").subject == "attribute:budget"
    assert parse_capture("I live in Tripoli").subject == "location"
    assert parse_capture("My name is Sam").subject == "attribute:name"
    assert parse_capture("I don't remember that") is None
    assert parse_capture("Remember that if I win I prefer tea") is None
    assert parse_capture('"I prefer tea"') is None
    assert parse_capture("Do I prefer tea?") is None
    assert parse_capture("I prefer tea?") is None
    assert parse_capture("I like it") is None
    assert parse_capture("I love this") is None
    assert parse_capture("My point is that we should leave") is None


def test_finalized_fact_requires_confirmation_then_recalls_corrects_and_isolates(tmp_path):
    file, settings = configured(tmp_path)
    embedder = FakeEmbedder()
    with TestClient(create_app(settings, embedding_adapter=embedder)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        # This test covers the ask-first flow; the default (auto) saves an ordinary fact without a question.
        set_mode(file, owner, "ask")

        started = turn(client, headers, "I prefer tea with mint", "fact-1").json()
        proposal = started["memory_proposal"]
        assert proposal is not None and proposal["text"] == "I prefer tea with mint"
        assert "pending" in started["context"]["model_request"]["instructions"].lower()
        assert memory_rows(file) == []

        saved = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        rows = memory_rows(file)
        assert len(rows) == 1 and rows[0][0] == "I prefer tea with mint"
        assert rows[0][3] == started["turn_id"]

        duplicate = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert duplicate.status_code == 200 and duplicate.json()["status"] == "saved"
        assert duplicate.json().get("idempotent") is True
        assert len(memory_rows(file)) == 1

        # A different conversation under the same owner recalls the confirmed fact.
        recalled_chat = client.post("/v1/conversations").json()["id"]
        recalled_headers = add_turn_session(file, recalled_chat, owner, identifier="session-2")
        recalled = turn(client, recalled_headers, "What do I prefer?", "recall-1").json()
        messages = recalled["context"]["model_request"]["messages"]
        recalled_memory = [message for message in messages if "tea with mint" in message["content"]]
        assert recalled_memory and all(message["role"] != "system" for message in recalled_memory)

        corrected = turn(client, recalled_headers, "I prefer coffee now", "fact-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm",
            headers=recalled_headers,
            json={"token": corrected["token"], "decision": "save"},
        )
        assert clarify.status_code == 409, clarify.text
        result = confirm_replace(client, recalled_headers, clarify.json()["detail"])
        assert result.status_code == 200, result.text
        assert result.json()["status"] == "corrected" and result.json()["memory"]["version"] == 2
        active = [row for row in memory_rows(file) if row[2] == "active"]
        assert [row[0] for row in active] == ["I prefer coffee now"]

        # Another owner cannot consume the signed proposal.
        other = TestClient(client.app)
        other.post("/v1/demo-session")
        other_chat = other.post("/v1/conversations").json()["id"]
        other_headers = add_turn_session(file, other_chat, "someone-else", identifier="session-3")
        forged = other.post(
            "/internal/agent/memory/confirm",
            headers=other_headers,
            json={"token": corrected["token"], "decision": "save"},
        )
        assert forged.status_code == 404


def test_preference_correction_targets_the_same_topic_and_can_be_restored(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        def save(text, request_id):
            proposal = turn(client, headers, text, request_id).json()["memory_proposal"]
            response = client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": proposal["token"], "decision": "save"},
            )
            if response.status_code == 409:
                response = confirm_replace(client, headers, response.json()["detail"])
            assert response.status_code == 200, response.text
            return response.json()

        assert save("I prefer tea", "pref-1")["status"] == "saved"
        assert save("I love jazz", "pref-2")["status"] == "saved"
        changed = save("I prefer coffee now", "pref-3")
        assert changed["status"] == "corrected" and changed["memory"]["version"] == 2
        active = {row[0]: row[1] for row in memory_rows(file) if row[2] == "active"}
        assert active == {"I love jazz": 1, "I prefer coffee now": 2}

        without_marker = turn(client, headers, "I prefer juice", "pref-4").json()["memory_proposal"]
        conflict = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": without_marker["token"], "decision": "save"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "MEMORY_CLARIFICATION_REQUIRED"
        replaced = confirm_replace(client, headers, conflict.json()["detail"])
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["status"] == "corrected" and replaced.json()["memory"]["version"] == 3

        restored = save("I prefer tea", "pref-5")
        assert restored["status"] == "corrected" and restored["memory"]["version"] == 4
        active = {row[0]: row[1] for row in memory_rows(file) if row[2] == "active"}
        assert active == {"I love jazz": 1, "I prefer tea": 4}


def test_replacement_marker_corrects_a_preference_without_a_topic_keyword(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        def save(text, request_id):
            proposal = turn(client, headers, text, request_id).json()["memory_proposal"]
            response = client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": proposal["token"], "decision": "save"},
            )
            if response.status_code == 409:
                response = confirm_replace(client, headers, response.json()["detail"])
            assert response.status_code == 200, response.text
            return response.json()

        assert save("I prefer the blue one", "fallback-1")["status"] == "saved"
        changed = save("I prefer the red one now", "fallback-2")
        assert changed["status"] == "corrected" and changed["memory"]["version"] == 2
        active = {row[0]: row[1] for row in memory_rows(file) if row[2] == "active"}
        assert active == {"I prefer the red one now": 2}


def test_unrelated_preferences_and_allergies_are_not_destroyed(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        for index, text in enumerate(
            [
                "I prefer tea",
                "I love jazz",
                "I love my wife",
                "I love my dog",
                "I am allergic to peanuts",
                "I am allergic to shellfish",
                "I am allergic to tree nuts",
                "I am allergic to tree pollen",
            ]
        ):
            proposal = turn(client, headers, text, f"additive-{index}").json()["memory_proposal"]
            result = client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": proposal["token"], "decision": "save"},
            )
            assert result.status_code == 200, result.text
            assert result.json()["status"] == "saved"
        active = sorted(row[0] for row in memory_rows(file) if row[2] == "active")
        assert active == [
            "I am allergic to peanuts",
            "I am allergic to shellfish",
            "I am allergic to tree nuts",
            "I am allergic to tree pollen",
            "I love jazz",
            "I love my dog",
            "I love my wife",
            "I prefer tea",
        ]


def test_discard_negation_and_quotation_write_nothing(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        for index, text in enumerate(["I don't remember that", '"I prefer tea"', "If I win I would like tea"]):
            response = turn(client, headers, text, f"none-{index}")
            assert response.status_code == 200
            assert response.json()["memory_proposal"] is None
        assert memory_rows(file) == []

        proposal = turn(client, headers, "I like short answers", "discard-1").json()["memory_proposal"]
        discarded = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "discard"}
        )
        assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"
        assert memory_rows(file) == []


def test_budget_denial_writes_nothing_and_reports_429(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        proposal = turn(client, headers, "My budget is 300 USD", "budget-1").json()["memory_proposal"]
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "INSERT INTO development_budgets (day,provider,reserved_units) VALUES (?,?,?)",
                (budget_day(datetime.now(UTC)), "openai", OPENAI_DAILY_MICRO_USD),
            )
            db.commit()
        denied = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert denied.status_code == 429
        assert memory_rows(file) == []


# The client part of the app-state block a worker sends with no browser report yet.
IDLE_UI = {"wordle_open": False}


def test_worker_confirms_pending_memory_only_on_explicit_affirmative():
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    async def exchange(text, new_proposal=None):
        paths = []

        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": new_proposal})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {
                "token": "signed",
                "text": "I prefer tea",
                "confirmation_id": "cid",
                "confirmation_revision": 1,
            }
            agent.memory_prompted_key = ("cid", 1)
            await agent.compile(SimpleNamespace(id="message", text_content=text))
            return paths, agent.memory_proposal, agent.memory_outcome

    paths, remaining, _ = asyncio.run(exchange("save it"))
    assert remaining is None
    assert paths == [
        (
            "/internal/agent/turn/start",
            {"request_id": "message", "text": "save it", "wordle_open": False, "ui_state": IDLE_UI},
        ),
        ("/internal/agent/memory/confirm", {"token": "signed", "decision": "save"}),
    ]

    paths, remaining, _ = asyncio.run(exchange("Yes."))
    assert remaining is None
    assert paths[-1] == ("/internal/agent/memory/confirm", {"token": "signed", "decision": "save"})

    # The exact words miss: Jev's answer is read from the turn's classification (here it has none), nothing confirmed.
    paths, remaining, outcome = asyncio.run(exchange("maybe later"))
    assert paths == [
        (
            "/internal/agent/turn/start",
            {"request_id": "message", "text": "maybe later", "wordle_open": False, "ui_state": IDLE_UI},
        ),
        ("/internal/agent/command/peek", {"turn_id": "turn"}),
    ]
    assert remaining is None and outcome == "not_saved"

    paths, remaining, outcome = asyncio.run(exchange("okay what's the weather"))
    assert paths == [
        (
            "/internal/agent/turn/start",
            {"request_id": "message", "text": "okay what's the weather", "wordle_open": False, "ui_state": IDLE_UI},
        ),
        ("/internal/agent/command/peek", {"turn_id": "turn"}),
    ]
    assert remaining is None and outcome == "not_saved"

    paths, remaining, _ = asyncio.run(exchange("No thanks."))
    assert remaining is None
    assert paths[-1] == ("/internal/agent/memory/confirm", {"token": "signed", "decision": "discard"})


@pytest.mark.parametrize(
    ("text", "answer", "decision"),
    [
        ("yeah sure", {"choice": "yes", "probability": 0.99}, "save"),
        ("uh yeah go ahead", {"choice": "yes", "probability": 0.97}, "save"),
        ("nah", {"choice": "no", "probability": 0.99}, "discard"),
        ("hmm not now", {"choice": "no", "probability": 0.95}, "discard"),
        ("yeah sure", {"choice": "yes", "probability": 0.6}, None),  # unsure: the exact words decide, and miss
        ("tell me a joke", {"choice": "other", "probability": 0.99}, None),
        ("yeah sure", None, None),  # Jev missing, or it also heard a request
        ("yeah sure", "error", None),  # the peek failed
    ],
)
def test_worker_takes_jevs_answer_when_the_exact_words_miss(text, answer, decision):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    async def exchange(clarify):
        paths = []

        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            if request.url.path.endswith("/command/peek"):
                if answer == "error":
                    return httpx.Response(503)
                return httpx.Response(200, json={"memory_op": None, "answer": answer})
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {"token": "signed", "text": "I prefer tea", "confirmation_id": "cid"}
            agent.memory_proposal["confirmation_revision"] = 1
            agent.memory_prompted_key = ("cid", 1)
            agent.memory_clarify = clarify
            await agent.compile(SimpleNamespace(id="message", text_content=text))
            return paths, agent.memory_outcome

    for clarify in (False, True):
        paths, outcome = asyncio.run(exchange(clarify))
        assert ("/internal/agent/command/peek", {"turn_id": "turn"}) in paths
        confirms = [body for path, body in paths if path.endswith("/memory/confirm")]
        if decision is None:
            assert confirms == [] and outcome == "not_saved"
        else:
            expected = "replace" if clarify and decision == "save" else decision
            assert confirms == [{"token": "signed", "decision": expected}]


def test_worker_decides_once_when_a_message_is_compiled_twice():
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    paths = []

    async def run():
        def backend(request):
            paths.append(request.url.path)
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {
                "token": "signed",
                "confirmation_id": "cid",
                "confirmation_revision": 1,
            }
            agent.memory_prompted_key = ("cid", 1)
            message = SimpleNamespace(id="message", text_content="save it")
            await agent.compile(message)
            await agent.compile(message)

    asyncio.run(run())
    assert paths.count("/internal/agent/memory/confirm") == 1


SECRET = "capture-secret"


class _PausingEmbedder(FakeEmbedder):
    """Pause inside the embedding boundary to force an overlapping decision."""

    def __init__(self):
        super().__init__()
        self.pause = False
        self.entered = None
        self.release = None

    async def embed(self, db, text):
        if self.pause:
            self.entered.set()
            await self.release.wait()
        return await super().embed(db, text)


def _capture_harness(tmp_path):
    """Seed a SQLite capture store and return sessions plus proposal helpers."""

    import asyncio

    from app.infrastructure.database import Base, Conversation, Identity, Turn
    from app.services.memory import MemoryService
    from app.services.memory_capture import MemoryCaptureError, confirm_memory, propose_memory
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    async def open_store(name, texts):
        file = tmp_path / name
        engine = create_async_engine(f"sqlite+aiosqlite:///{file}")
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as db:
            await db.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add(Identity(id="owner", token_hash="owner", expires_at="2030"))
            await db.commit()
            db.add(Conversation(id="chat", owner_id="owner"))
            await db.commit()
            for index, text in enumerate(texts):
                db.add(
                    Turn(
                        id=f"turn-{index}",
                        conversation_id="chat",
                        request_id=f"request-{index}",
                        role="user",
                        text=text,
                    )
                )
            await db.commit()
        return engine, sessions

    def proposal(text, index):
        return propose_memory(
            text,
            owner_id="owner",
            conversation_id="chat",
            source_turn_id=f"turn-{index}",
            secret=SECRET,
        )

    async def decision(sessions, embedder, token, value):
        async with sessions() as db:
            try:
                return "ok", await confirm_memory(
                    db,
                    MemoryService(db, embedder),
                    token=token,
                    decision=value,
                    owner_id="owner",
                    conversation_id="chat",
                    source_turn_id=None,
                    secret=SECRET,
                )
            except MemoryCaptureError as exc:
                return "error", exc

    async def rows(sessions):
        from app.infrastructure.database import MemoryCaptureDecision
        from sqlalchemy import select

        async with sessions() as db:
            memories = list(
                await db.scalars(select(Memory).where(Memory.owner_id == "owner").order_by(Memory.created_at))
            )
            decisions = list(
                await db.scalars(
                    select(MemoryCaptureDecision).order_by(
                        MemoryCaptureDecision.revision, MemoryCaptureDecision.created_at
                    )
                )
            )
        return (
            [(row.content, row.version, row.status) for row in memories],
            [(row.revision, row.decision, row.outcome, row.target_id, row.target_version) for row in decisions],
        )

    return asyncio, open_store, proposal, decision, rows, MemoryCaptureError


def test_concurrent_confirms_never_leave_contradictory_active_rows(tmp_path):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        engine, sessions = await open_store("concurrent.db", ["I prefer tea", "I prefer coffee now"])
        embedder = FakeEmbedder()
        try:
            tea = proposal("I prefer tea", 0)
            coffee = proposal("I prefer coffee now", 1)
            outcomes = await asyncio.gather(
                decision(sessions, embedder, tea["token"], "save"),
                decision(sessions, embedder, coffee["token"], "save"),
            )
            successes = [value for kind, value in outcomes if kind == "ok"]
            conflicts = [value for kind, value in outcomes if kind == "error"]
            assert len(successes) == 1 and successes[0]["status"] == "saved"
            assert len(conflicts) == 1
            assert isinstance(conflicts[0], MemoryCaptureError)
            assert conflicts[0].code == "MEMORY_CLARIFICATION_REQUIRED"
            memories, decisions = await rows(sessions)
            assert len([row for row in memories if row[2] == "active"]) == 1
            outcomes = {(revision, outcome) for revision, _, outcome, _, _ in decisions}
            assert outcomes == {(1, "saved"), (2, "awaiting_confirmation")}
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_concurrent_save_and_discard_claim_one_revision(tmp_path, monkeypatch):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        from app.services import memory_capture as capture_service

        # Save claims first, then pauses in the embedder; discard must lose.
        engine, sessions = await open_store("save-wins.db", ["I prefer tea"])
        embedder = _PausingEmbedder()
        embedder.entered, embedder.release = asyncio.Event(), asyncio.Event()
        request = proposal("I prefer tea", 0)
        try:
            embedder.pause = True
            saving = asyncio.create_task(decision(sessions, embedder, request["token"], "save"))
            await embedder.entered.wait()
            kind, value = await decision(sessions, embedder, request["token"], "discard")
            assert kind == "error" and isinstance(value, MemoryCaptureError)
            assert value.code in {"MEMORY_DECISION_IN_PROGRESS", "MEMORY_PROPOSAL_RESOLVED"}
            embedder.release.set()
            kind, value = await saving
            assert kind == "ok" and value["status"] == "saved"
            memories, decisions = await rows(sessions)
            assert memories == [("I prefer tea", 1, "active")]
            assert [(revision, choice, outcome) for revision, choice, outcome, _, _ in decisions] == [
                (1, "save", "saved")
            ]
        finally:
            await engine.dispose()

        # Discard claims first; the paused save must observe a terminal receipt.
        engine, sessions = await open_store("discard-wins.db", ["I prefer coffee"])
        embedder = _PausingEmbedder()
        embedder.entered, embedder.release = asyncio.Event(), asyncio.Event()
        request = proposal("I prefer coffee", 0)
        original = capture_service._claim_decision

        async def gated_claim(db, *, decision, **kwargs):
            if decision == "save":
                embedder.entered.set()
                await embedder.release.wait()
            return await original(db, decision=decision, **kwargs)

        monkeypatch.setattr(capture_service, "_claim_decision", gated_claim)
        try:
            saving = asyncio.create_task(decision(sessions, embedder, request["token"], "save"))
            await embedder.entered.wait()
            kind, value = await decision(sessions, embedder, request["token"], "discard")
            assert kind == "error" and isinstance(value, MemoryCaptureError)
            assert value.code == "MEMORY_PROPOSAL_RESOLVED"
            embedder.release.set()
            kind, value = await saving
            assert kind == "ok" and value["status"] == "saved"
            memories, decisions = await rows(sessions)
            assert memories == [("I prefer coffee", 1, "active")]
            assert [(revision, choice, outcome) for revision, choice, outcome, _, _ in decisions] == [
                (1, "save", "saved")
            ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_concurrent_replace_and_discard_claim_one_clarification(tmp_path, monkeypatch):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def clarification(sessions, embedder):
        first = proposal("I prefer tea", 0)
        kind, value = await decision(sessions, embedder, first["token"], "save")
        assert kind == "ok" and value["status"] == "saved"
        second = proposal("I prefer coffee", 1)
        kind, value = await decision(sessions, embedder, second["token"], "save")
        assert kind == "error" and isinstance(value, MemoryCaptureError)
        assert value.code == "MEMORY_CLARIFICATION_REQUIRED"
        return value.details

    async def run():
        from app.services import memory_capture as capture_service

        # Replace claims first, then pauses in the embedder; discard must lose.
        engine, sessions = await open_store("replace-wins.db", ["I prefer tea", "I prefer coffee"])
        embedder = _PausingEmbedder()
        embedder.entered, embedder.release = asyncio.Event(), asyncio.Event()
        try:
            detail = await clarification(sessions, embedder)
            embedder.pause = True
            replacing = asyncio.create_task(decision(sessions, embedder, detail["token"], "replace"))
            await embedder.entered.wait()
            kind, value = await decision(sessions, embedder, detail["token"], "discard")
            assert kind == "error" and isinstance(value, MemoryCaptureError)
            assert value.code == "MEMORY_DECISION_IN_PROGRESS"
            embedder.release.set()
            kind, value = await replacing
            assert kind == "ok" and value["status"] == "corrected"
            memories, decisions = await rows(sessions)
            assert [(content, status) for content, _, status in memories] == [
                ("I prefer tea", "superseded"),
                ("I prefer coffee", "active"),
            ]
            assert [(revision, choice, outcome, target) for revision, choice, outcome, target, _ in decisions] == [
                (1, "save", "saved", None),
                (2, "replace", "corrected", detail["target_id"]),
            ]
            assert all(outcome != "discarded" for _, _, outcome, _, _ in decisions)
        finally:
            await engine.dispose()

        # Discard claims first; the paused replace must report a typed conflict.
        engine, sessions = await open_store("replace-loses.db", ["I prefer tea", "I prefer coffee"])
        embedder = _PausingEmbedder()
        embedder.entered, embedder.release = asyncio.Event(), asyncio.Event()
        detail = await clarification(sessions, embedder)
        original = capture_service._claim_decision

        async def gated_claim(db, *, decision, **kwargs):
            if decision == "replace":
                embedder.entered.set()
                await embedder.release.wait()
            return await original(db, decision=decision, **kwargs)

        monkeypatch.setattr(capture_service, "_claim_decision", gated_claim)
        try:
            replacing = asyncio.create_task(decision(sessions, embedder, detail["token"], "replace"))
            await embedder.entered.wait()
            kind, value = await decision(sessions, embedder, detail["token"], "discard")
            assert kind == "error" and isinstance(value, MemoryCaptureError)
            assert value.code == "MEMORY_PROPOSAL_RESOLVED"
            embedder.release.set()
            kind, value = await replacing
            assert kind == "ok" and value["status"] == "corrected"
            memories, decisions = await rows(sessions)
            assert [(content, status) for content, _, status in memories] == [
                ("I prefer tea", "superseded"),
                ("I prefer coffee", "active"),
            ]
            assert [(revision, choice, outcome) for revision, choice, outcome, _, _ in decisions] == [
                (1, "save", "saved"),
                (2, "replace", "corrected"),
            ]
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_worker_retains_a_clarifying_proposal_and_replaces_on_confirmation():
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    paths = []

    async def run():
        state = {"clarified": False}

        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            if request.url.path.endswith("/memory/confirm"):
                if not state["clarified"]:
                    state["clarified"] = True
                    return httpx.Response(
                        409,
                        json={
                            "detail": {
                                "code": "MEMORY_CLARIFICATION_REQUIRED",
                                "token": "clarified",
                                "confirmation_id": "cid",
                                "confirmation_revision": 2,
                                "target_id": "target",
                                "target_version": 1,
                            }
                        },
                    )
                return httpx.Response(200, json={"status": "corrected"})
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {
                "token": "signed",
                "confirmation_id": "cid",
                "confirmation_revision": 1,
            }
            agent.memory_prompted_key = ("cid", 1)
            await agent.compile(SimpleNamespace(id="one", text_content="save it"))
            assert agent.memory_proposal is not None and agent.memory_clarify is True
            agent.memory_prompted_key = (
                agent.memory_proposal.get("confirmation_id"),
                agent.memory_proposal.get("confirmation_revision"),
            )
            await agent.compile(SimpleNamespace(id="two", text_content="replace it"))
            assert agent.memory_proposal is None

    asyncio.run(run())
    confirmations = [body for path, body in paths if path.endswith("/memory/confirm")]
    assert [body["decision"] for body in confirmations] == ["save", "replace"]


def test_worker_replies_after_a_successful_replacement(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent
    from test_generation import request

    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: SimpleNamespace(current_speech=None, llm=None)))

    async def run():
        written = request()
        from app.domain.context import prompt_sha256

        messages = [message.model_dump() for message in written.messages]
        context = {
            "revision": 7,
            "messages": messages,
            "canonical_prompt_sha256": prompt_sha256(messages),
            "model_request": written.model_dump(mode="json"),
        }

        async def backend(request):
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.prepared["message"] = {"turn_id": written.turn_id, "context": context}
            agent.current_turn = written.turn_id
            agent.memory_message = "message"
            agent.memory_outcome = "replace"
            seen = []

            async def stream(request, tools, tool_choice):
                from generation import _build_context

                context = _build_context(request)
                seen.append("\n".join(str(item.content or "") for item in context.items if item.role == "system"))
                yield llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content="updated"))

            agent._stream_reply = stream
            chat = llm.ChatContext()
            chat.add_message(role="user", content="yes", id="message")
            chunks = [chunk async for chunk in agent.llm_node(chat, [], None)]
            assert chunks and "replaced" in seen[0]
            assert agent.memory_outcome is None

    asyncio.run(run())


def test_memory_note_is_a_new_trailing_system_message_and_keeps_the_cached_prefix():
    from generation import _build_context
    from main import _with_memory_note
    from test_generation import request

    written = request()
    noted = _with_memory_note(written, "The memory save succeeded.")

    assert noted.instructions == written.instructions
    assert noted.messages[: len(written.messages)] == written.messages
    assert noted.messages[0].content == written.messages[0].content
    assert noted.messages[-1].role == "system"
    assert noted.messages[-1].content == "The memory save succeeded."
    seen = [item.text_content for item in _build_context(noted).items]
    assert seen[-1] == "The memory save succeeded."


def test_explicit_remember_accepts_non_first_person_content(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        for index, text in enumerate(("Remember to renew the passport", "Remember buy oat milk")):
            started = turn(client, headers, text, f"explicit-{index}").json()
            proposal = started["memory_proposal"]
            assert proposal is not None
            saved = client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": proposal["token"], "decision": "save"},
            )
            assert saved.status_code == 200, saved.text
            assert saved.json()["status"] == "saved"

    contents = [row[0] for row in memory_rows(file)]
    assert "to renew the passport" in contents
    assert "buy oat milk" in contents


def test_non_preference_conflicts_require_explicit_replacement(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        def propose(text, request_id):
            return turn(client, headers, text, request_id).json()["memory_proposal"]

        first = propose("I live in Riyadh", "loc-1")
        assert (
            client.post(
                "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
            ).json()["status"]
            == "saved"
        )

        second = propose("I stay in Jeddah", "loc-2")
        blocked = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "MEMORY_CLARIFICATION_REQUIRED"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I live in Riyadh"]

        replaced = confirm_replace(client, headers, blocked.json()["detail"])
        assert replaced.status_code == 200 and replaced.json()["status"] == "corrected"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I stay in Jeddah"]


def test_negated_corrections_and_vegetarian_are_captured(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I live in Riyadh", "neg-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )

        negated = turn(client, headers, "I no longer live in Riyadh", "neg-2").json()["memory_proposal"]
        assert negated is not None
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": negated["token"], "decision": "save"}
        )
        assert clarify.status_code == 409
        result = confirm_replace(client, headers, clarify.json()["detail"])
        assert result.status_code == 200 and result.json()["status"] == "retracted"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == []

        vegetarian = turn(client, headers, "I am vegetarian", "neg-3").json()["memory_proposal"]
        assert vegetarian is not None
        assert parse_capture("I am vegetarian").subject == "diet:vegetarian"


def test_discard_is_durable_and_replay_cannot_save(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        proposal = turn(client, headers, "I prefer tea", "discard-1").json()["memory_proposal"]
        discarded = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "discard"}
        )
        assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"
        replay = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert replay.status_code == 409
        assert memory_rows(file) == []


def test_turn_replay_preserves_proposal_identity_and_terminal_state(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        proposal = turn(client, headers, "I prefer tea", "replay-discard").json()["memory_proposal"]
        confirmation_id = proposal["confirmation_id"]
        discarded = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "discard"}
        )
        assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"

        with closing(sqlite3.connect(file)) as db:
            before = db.execute(
                "SELECT id,text,status,created_at,snapshot FROM turns WHERE request_id='replay-discard'"
            ).fetchone()

        replayed = turn(client, headers, "I prefer tea", "replay-discard")
        assert replayed.status_code == 200
        replayed_proposal = replayed.json()["memory_proposal"]
        assert replayed_proposal["confirmation_id"] == confirmation_id
        assert replayed_proposal["confirmation_revision"] == proposal["confirmation_revision"]
        assert replayed_proposal["token"] is None
        assert replayed_proposal["state"] == "discarded"
        assert replayed_proposal["outcome"] == "discarded"

        # The replayed turn cannot be saved: the original token stays terminal
        # and there is no new writable token.
        late_save = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert late_save.status_code == 409
        assert late_save.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert memory_rows(file) == []

        with closing(sqlite3.connect(file)) as db:
            after = db.execute(
                "SELECT id,text,status,created_at,snapshot FROM turns WHERE request_id='replay-discard'"
            ).fetchone()
        assert after == before

        saved_proposal = turn(client, headers, "I prefer coffee", "replay-save").json()["memory_proposal"]
        saved_id = saved_proposal["confirmation_id"]
        saved = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": saved_proposal["token"], "decision": "save"},
        )
        assert saved.status_code == 200 and saved.json()["status"] == "saved"

        replayed_saved = turn(client, headers, "I prefer coffee", "replay-save").json()["memory_proposal"]
        assert replayed_saved["confirmation_id"] == saved_id
        assert replayed_saved["token"] is None
        assert replayed_saved["state"] == "saved"
        assert replayed_saved["outcome"] == "saved"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer coffee"]
        assert len([row for row in memory_rows(file) if row[0] == "I prefer coffee"]) == 1


def test_discarded_proposal_stays_terminal_after_its_receipt_is_deleted(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        proposal = turn(client, headers, "I prefer tea", "terminal-race").json()["memory_proposal"]
        discarded = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "discard"}
        )
        assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"

        with closing(sqlite3.connect(file)) as db, db:
            db.execute("DELETE FROM memory_capture_decisions")
            db.commit()

        replay = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert replay.status_code == 409
        assert replay.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert memory_rows(file) == []
        with closing(sqlite3.connect(file)) as db:
            state = db.execute(
                "SELECT state FROM memory_write_requests WHERE request_key=?", (proposal["confirmation_id"],)
            ).fetchone()[0]
        assert state == "discarded"


def test_older_token_cannot_discard_a_completed_replacement(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I prefer tea", "old-token-1").json()["memory_proposal"]
        assert (
            client.post(
                "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
            ).status_code
            == 200
        )
        second = turn(client, headers, "I prefer coffee", "old-token-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        detail = clarify.json()["detail"]
        replaced = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": detail["token"], "decision": "replace"}
        )
        assert replaced.status_code == 200 and replaced.json()["status"] == "corrected"

        # Replaying the older revision-1 token must not rewrite the completed
        # replacement as discarded.
        older = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "discard"}
        )
        assert older.status_code == 409
        assert older.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer coffee"]

        replay = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": detail["token"], "decision": "replace"}
        )
        assert replay.status_code == 200
        assert replay.json()["status"] == "corrected"
        with closing(sqlite3.connect(file)) as db:
            state = db.execute(
                "SELECT state FROM memory_write_requests WHERE request_key = ?", (detail["confirmation_id"],)
            ).fetchone()[0]
        assert state == "saved"


def test_replacement_marker_must_be_final_not_an_idiom():
    assert parse_capture("I prefer tea now").replaces is True
    assert parse_capture("I prefer tea instead").replaces is True
    assert parse_capture("I prefer tea now and then").replaces is False


def test_old_revision_and_changed_target_cannot_replace(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I prefer tea", "rev-1").json()["memory_proposal"]
        assert (
            client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": first["token"], "decision": "save"},
            ).json()["status"]
            == "saved"
        )

        second = turn(client, headers, "I prefer coffee", "rev-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "save"},
        )
        assert clarify.status_code == 409
        detail = clarify.json()["detail"]

        # The pre-clarification token cannot authorize a replacement.
        stale = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "replace"},
        )
        assert stale.status_code == 409
        assert stale.json()["detail"]["code"] == "CONFIRMATION_STALE"

        # A changed target version invalidates the clarification too.
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE memories SET version = version + 1 WHERE id = ?", (detail["target_id"],))
            db.commit()
        changed = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert changed.status_code == 409
        assert changed.json()["detail"]["code"] == "TARGET_CHANGED"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer tea"]


def test_missing_confirmation_state_cannot_authorize_replacement(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I prefer tea", "missing-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        second = turn(client, headers, "I prefer coffee", "missing-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        detail = clarify.json()["detail"]
        assert detail["code"] == "MEMORY_CLARIFICATION_REQUIRED"

        # A lost awaiting row means the signed token no longer carries consent.
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "DELETE FROM memory_capture_decisions WHERE confirmation_id = ? AND revision = ?",
                (detail["confirmation_id"], detail["confirmation_revision"]),
            )
            db.commit()

        blocked = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "MEMORY_FRESH_CONFIRMATION_REQUIRED"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer tea"]
        assert all(row[0] != "I prefer coffee" for row in memory_rows(file))

        # A fresh save/clarify cycle still works after the rejected replay.
        fresh = turn(client, headers, "I prefer juice", "missing-3").json()["memory_proposal"]
        fresh_clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": fresh["token"], "decision": "save"}
        )
        assert fresh_clarify.status_code == 409
        replaced = confirm_replace(client, headers, fresh_clarify.json()["detail"])
        assert replaced.status_code == 200 and replaced.json()["status"] == "corrected"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer juice"]


def test_spoken_replace_refuses_a_permanent_fact_saved_in_another_chat(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_memory(file, owner, chat_a, "temp-location", "I live in Benghazi", "location")
        headers = add_turn_session(file, chat_a, owner)
        proposal = turn(client, headers, "I live in Paris", "spoken-two-chat").json()["memory_proposal"]
        assert proposal is not None

        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert clarify.status_code == 409, clarify.text
        detail = clarify.json()["detail"]
        assert detail["code"] == "MEMORY_CLARIFICATION_REQUIRED"

        # Chat B saves a different permanent fact of the same subject while the question is open.
        created = create_memory(client, chat_b, "I live in Tripoli", "spoken-two-chat-tripoli")
        assert created.status_code == 201, created.text

        refused = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": detail["token"], "decision": "replace"}
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "MEMORY_MULTIPLE_TARGETS"
        active = [row[0] for row in memory_rows(file) if row[2] == "active"]
        assert set(active) == {"I live in Benghazi", "I live in Tripoli"}
        assert "I live in Paris" not in active


def test_spoken_replace_refuses_a_superseded_target_with_a_different_permanent_value(tmp_path, monkeypatch):
    from app.services import memory_capture

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_memory(file, owner, chat, "temp-location", "I live in Benghazi", "location")
        headers = add_turn_session(file, chat, owner)
        proposal = turn(client, headers, "I live in Paris", "spoken-reconcile").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        detail = clarify.json()["detail"]
        assert detail["code"] == "MEMORY_CLARIFICATION_REQUIRED"

        def supersede_and_replace_elsewhere():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET status='superseded', version=version+1 WHERE id='temp-location'")
            seed_memory(file, owner, chat, "global-tripoli", "I live in Tripoli", "location", scope="global")

        async def conflict(*args, **kwargs):
            supersede_and_replace_elsewhere()
            raise memory_capture.PromotionConflict()

        monkeypatch.setattr(memory_capture, "promote_temporary_memory", conflict)
        refused = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": detail["token"], "decision": "replace"}
        )
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "MEMORY_MULTIPLE_TARGETS"
        active = [row[0] for row in memory_rows(file) if row[2] == "active"]
        assert active == ["I live in Tripoli"]
        assert "I live in Paris" not in [row[0] for row in memory_rows(file)]


def test_clarification_question_names_the_existing_fact(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        first = turn(client, headers, "I prefer tea", "q-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        second = turn(client, headers, "I prefer coffee", "q-2").json()["memory_proposal"]
        detail = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "save"},
        ).json()["detail"]
        assert detail["question"] == (
            'You already have "I prefer tea". Should I replace it with "I prefer coffee"? '
            'Say "replace it" to update, or "keep it" to keep the old fact.'
        )


def test_missing_confirmation_state_cannot_save_a_rev2_token(tmp_path):
    file, settings = configured(tmp_path)
    embedder = FakeEmbedder()
    with TestClient(create_app(settings, embedding_adapter=embedder)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I prefer tea", "rev2-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        second = turn(client, headers, "I prefer coffee", "rev2-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "save"},
        )
        detail = clarify.json()["detail"]

        # Lose the awaiting row and retire the target: the shape that used to
        # fall through to a brand-new save through the clarification token.
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "DELETE FROM memory_capture_decisions WHERE confirmation_id = ? AND revision = ?",
                (detail["confirmation_id"], detail["confirmation_revision"]),
            )
            db.execute(
                "UPDATE memories SET status = 'superseded', version = version + 1 WHERE id = ?",
                (detail["target_id"],),
            )
            db.commit()

        before_rows = memory_rows(file)
        before_calls = list(embedder.calls)
        blocked = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "save"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "MEMORY_FRESH_CONFIRMATION_REQUIRED"
        assert memory_rows(file) == before_rows
        assert embedder.calls == before_calls, "a denied clarification must not embed"

        # Revision 1 keeps the ordinary save path.
        unrelated = turn(client, headers, "My name is Sam", "rev2-3").json()["memory_proposal"]
        saved = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": unrelated["token"], "decision": "save"},
        )
        assert saved.status_code == 200 and saved.json()["status"] == "saved"
        assert any(row[0] == "My name is Sam" and row[2] == "active" for row in memory_rows(file))


def test_rev2_save_recovers_only_a_committed_effect(tmp_path):
    file, settings = configured(tmp_path)
    embedder = FakeEmbedder()
    with TestClient(create_app(settings, embedding_adapter=embedder)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        first = turn(client, headers, "I prefer tea", "recsave-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        second = turn(client, headers, "I prefer coffee", "recsave-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "save"},
        )
        detail = clarify.json()["detail"]
        replaced = confirm_replace(client, headers, detail)
        assert replaced.status_code == 200 and replaced.json()["status"] == "corrected"

        # A ``save`` replay of the clarification token must report the committed
        # replacement rather than write again.
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("DELETE FROM memory_capture_decisions")
            db.commit()
        before_rows = memory_rows(file)
        before_calls = list(embedder.calls)
        retried = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "save"},
        )
        assert retried.status_code == 409
        assert retried.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert memory_rows(file) == before_rows
        assert embedder.calls == before_calls


def test_discard_clarification_is_terminal(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        first = turn(client, headers, "I prefer tea", "disc-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )

        second = turn(client, headers, "I prefer coffee", "disc-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        detail = clarify.json()["detail"]
        discarded = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "discard"},
        )
        assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"

        replay = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert replay.status_code == 409
        assert replay.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"

        # Even the pre-clarification token cannot reopen a discarded revision.
        reopened = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": second["token"], "decision": "save"},
        )
        assert reopened.status_code == 409
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer tea"]


def test_legacy_contradiction_beyond_one_page_is_found(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        with closing(sqlite3.connect(file)) as db, db:
            # The contradiction sorts behind a full page of unrelated rows, so
            # it is only reachable by exhausting the first legacy page.
            db.execute(
                "INSERT INTO memories (id,owner_id,content,embedding_model,source_conversation_id,version,status,"
                "created_at,updated_at) VALUES ('zzzz-old', ?, 'I live in Tripoli', 'text-embedding-3-small', ?, 1, "
                "'active', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
                (owner, chat),
            )
            db.executemany(
                "INSERT INTO memories (id,owner_id,content,embedding_model,source_conversation_id,version,status,"
                "created_at,updated_at) VALUES (?, ?, ?, 'text-embedding-3-small', ?, 1, 'active', "
                "'2026-01-02T00:00:00+00:00', '2026-01-02T00:00:00+00:00')",
                [(f"aa-{index:04d}", owner, f"Unrelated note {index}", chat) for index in range(500)],
            )
            db.commit()

        new_fact = turn(client, headers, "I live in Paris", "legacy-1").json()["memory_proposal"]
        blocked = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": new_fact["token"], "decision": "save"},
        )
        assert blocked.status_code == 409
        active = [row[0] for row in memory_rows(file) if row[2] == "active"]
        assert "I live in Tripoli" in active and "I live in Paris" not in active


def test_legacy_contradiction_scan_cap_fails_closed(tmp_path, monkeypatch):
    from app.services import memory_capture

    monkeypatch.setattr(memory_capture, "LEGACY_SUBJECT_SCAN", 1)
    monkeypatch.setattr(memory_capture, "LEGACY_SUBJECT_SCAN_MAX", 2)
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        with closing(sqlite3.connect(file)) as db, db:
            db.executemany(
                "INSERT INTO memories (id,owner_id,content,embedding_model,source_conversation_id,version,status,"
                "created_at,updated_at) VALUES (?, ?, ?, 'text-embedding-3-small', ?, 1, 'active', "
                "'2026-01-02T00:00:00+00:00', '2026-01-02T00:00:00+00:00')",
                [(f"aa-{index:04d}", owner, f"Unrelated legacy note {index}", chat) for index in range(2)],
            )
            db.commit()

        new_fact = turn(client, headers, "I live in Paris", "cap-1").json()["memory_proposal"]
        blocked = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": new_fact["token"], "decision": "save"},
        )
        assert blocked.status_code == 409
        assert blocked.json()["detail"]["code"] == "MEMORY_CONTRADICTION_SCAN_INCOMPLETE"
        active = [row[0] for row in memory_rows(file) if row[2] == "active"]
        assert "I live in Paris" not in active
        assert len(active) == 2


def test_replacement_recovers_after_a_lost_decision_receipt(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only
        first = turn(client, headers, "I prefer tea", "rec-1").json()["memory_proposal"]
        client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        second = turn(client, headers, "I prefer coffee", "rec-2").json()["memory_proposal"]
        clarify = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        detail = clarify.json()["detail"]
        replaced = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert replaced.status_code == 200

        with closing(sqlite3.connect(file)) as db, db:
            db.execute("DELETE FROM memory_capture_decisions")
            db.commit()

        retried = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert retried.status_code == 200, retried.text
        assert retried.json()["status"] == "corrected"
        assert [row[0] for row in memory_rows(file) if row[2] == "active"] == ["I prefer coffee"]

        again = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": detail["token"], "decision": "replace"},
        )
        assert again.status_code == 200, again.text
        assert again.json()["status"] == "corrected"

        with closing(sqlite3.connect(file)) as db:
            # The terminal proposal row is the authority; a deliberately removed
            # receipt is not rebuilt and cannot resurrect the revision.
            receipt = db.execute(
                "SELECT outcome FROM memory_capture_decisions WHERE confirmation_id = ? AND revision = ?",
                (detail["confirmation_id"], detail["confirmation_revision"]),
            ).fetchone()
            state = db.execute(
                "SELECT state FROM memory_write_requests WHERE request_key = ?",
                (detail["confirmation_id"],),
            ).fetchone()[0]
        assert receipt is None
        assert state == "saved"


class _FakeSpeech:
    def __init__(self, *, interrupted=False, error=None, text=""):
        self.id = "speech"
        self.interrupted = interrupted
        self._error = error
        self.waited = False
        self.chat_items = ()
        if text:
            from livekit.agents import llm

            self.chat_items = (llm.ChatMessage(role="assistant", content=[text]),)

    async def wait_for_playout(self):
        self.waited = True

    def exception(self):
        return self._error


def _question_context():
    from app.domain.context import prompt_sha256
    from test_generation import request

    written = request()
    messages = [message.model_dump() for message in written.messages]
    return written.turn_id, {
        "revision": 7,
        "messages": messages,
        "canonical_prompt_sha256": prompt_sha256(messages),
        "model_request": written.model_dump(mode="json"),
    }


def _question_proposal():
    return {
        "token": "signed",
        "text": "I prefer tea",
        "confirmation_id": "cid",
        "confirmation_revision": 1,
        "question": "Should I remember this: I prefer tea?",
    }


def _session_with(handle):
    from types import SimpleNamespace

    return SimpleNamespace(current_speech=handle, llm=None)


def test_worker_arms_consent_only_after_completed_playout(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent

    handle = _FakeSpeech()
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: _session_with(handle)))
    paths = []

    async def run():
        turn_id, context = _question_context()

        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.prepared["m"] = {"turn_id": turn_id, "context": context, "memory_proposal": _question_proposal()}
            generated = []

            async def stream(request, tools, tool_choice):
                generated.append(True)
                yield llm.ChatChunk(id="r", delta=llm.ChoiceDelta(content="model"))

            agent._stream_reply = stream
            chat = llm.ChatContext()
            chat.add_message(role="user", content="I prefer tea", id="m")
            chunks = [chunk async for chunk in agent.llm_node(chat, [], None)]
            text = "".join(chunk.delta.content or "" for chunk in chunks)
            assert "Should I remember this" in text
            assert generated == [], "the model must not run before the question is delivered"
            assert agent.memory_prompted_key is None
            assert agent.memory_question_key == ("cid", 1)

            await asyncio.gather(*agent.pending)
            assert handle.waited is True
            assert agent.memory_prompted_key == ("cid", 1)

            # Repeated inference for the same revision must not re-emit or
            # re-arm the question.
            again = [chunk async for chunk in agent.llm_node(chat, [], None)]
            assert "Should I remember" not in "".join(chunk.delta.content or "" for chunk in again)
            assert generated == [True]
            assert agent.memory_question_key == ("cid", 1)
            await asyncio.gather(*agent.pending)

            # The completed playout is now valid consent for exactly this tuple.
            agent.prepared["next"] = {"turn_id": "turn-2", "context": {}, "memory_proposal": None}
            await agent.compile(SimpleNamespace(id="next", text_content="save it"))
            assert agent.memory_proposal is None

    asyncio.run(run())
    confirmations = [body for path, body in paths if path.endswith("/memory/confirm")]
    assert confirmations == [{"token": "signed", "decision": "save"}]


def test_worker_does_not_arm_consent_when_question_generator_is_stopped(monkeypatch):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent

    handle = _FakeSpeech()
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: _session_with(handle)))
    paths = []

    async def run():
        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.prepared["m"] = {"turn_id": "turn", "context": {}, "memory_proposal": _question_proposal()}
            chat = llm.ChatContext()
            chat.add_message(role="user", content="I prefer tea", id="m")
            generator = agent.llm_node(chat, [], None)
            first = await anext(generator)
            assert "Should I remember this" in (first.delta.content or "")
            # Stopped before TTS accepted the text: the code after the yield
            # never runs, so no handle is observed and no prompt is armed.
            await generator.aclose()
            assert handle.waited is False
            assert agent.memory_prompted_key is None
            assert not agent.pending

            agent.prepared["next"] = {"turn_id": "turn-2", "context": {}, "memory_proposal": None}
            await agent.compile(SimpleNamespace(id="next", text_content="save it"))
            assert agent.memory_proposal is None and agent.memory_outcome == "not_saved"

    asyncio.run(run())
    assert all(not path.endswith("/memory/confirm") for path, _ in paths)


@pytest.mark.parametrize("handle_kwargs", [{"interrupted": True}, {"error": RuntimeError("tts failed")}])
def test_worker_does_not_arm_consent_when_question_playout_is_not_clean(monkeypatch, handle_kwargs):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent

    handle = _FakeSpeech(**handle_kwargs)
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: _session_with(handle)))
    paths = []

    async def run():
        def backend(request):
            paths.append((request.url.path, json.loads(request.content or b"{}")))
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.prepared["m"] = {"turn_id": "turn", "context": {}, "memory_proposal": _question_proposal()}
            chat = llm.ChatContext()
            chat.add_message(role="user", content="I prefer tea", id="m")
            _ = [chunk async for chunk in agent.llm_node(chat, [], None)]
            await asyncio.gather(*agent.pending)
            assert handle.waited is True
            assert agent.memory_prompted_key is None

            agent.prepared["next"] = {"turn_id": "turn-2", "context": {}, "memory_proposal": None}
            await agent.compile(SimpleNamespace(id="next", text_content="save it"))
            assert agent.memory_proposal is None and agent.memory_outcome == "not_saved"

    asyncio.run(run())
    assert all(not path.endswith("/memory/confirm") for path, _ in paths)


@pytest.mark.parametrize(
    ("handle_kwargs", "expected_status"),
    [
        ({"text": "Should I remember this: I prefer tea?"}, "completed"),
        ({"text": "Should I remember this: I prefer tea?", "interrupted": True}, "interrupted"),
        ({"text": "Should I remember this: I prefer tea?", "error": RuntimeError("tts failed")}, "failed"),
    ],
)
def test_worker_persists_the_deterministic_question_once(monkeypatch, handle_kwargs, expected_status):
    import asyncio

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent

    handle = _FakeSpeech(**handle_kwargs)
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: _session_with(handle)))
    finalizes = []
    question = "Should I remember this: I prefer tea?"

    async def run():
        turn_id, context = _question_context()

        def backend(request):
            body = json.loads(request.content or b"{}")
            if request.url.path.endswith("/turn/finalize"):
                finalizes.append(body)
            return httpx.Response(200, json={})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.prepared["m"] = {"turn_id": turn_id, "context": context, "memory_proposal": _question_proposal()}

            async def stream(request, tools, tool_choice):
                if False:
                    yield None

            agent._stream_reply = stream
            chat = llm.ChatContext()
            chat.add_message(role="user", content="I prefer tea", id="m")
            first = [chunk async for chunk in agent.llm_node(chat, [], None)]
            assert question in "".join(chunk.delta.content or "" for chunk in first)
            await asyncio.gather(*agent.pending)
            assert finalizes == [{"turn_id": turn_id, "text": question, "status": expected_status}]

            # Repeated inference for the same turn must not finalize twice.
            second = [chunk async for chunk in agent.llm_node(chat, [], None)]
            assert second == []
            await asyncio.gather(*agent.pending)
            assert len(finalizes) == 1

    asyncio.run(run())


@pytest.mark.parametrize(("reply", "expected_replaces"), [("replace it", 1), ("save it", 0)])
def test_worker_speaks_the_replacement_question_and_needs_explicit_consent(monkeypatch, reply, expected_replaces):
    import asyncio
    from types import SimpleNamespace

    import httpx
    from livekit.agents import llm
    from main import SarjyAgent

    replacement_question = (
        'You already have "I prefer tea". Should I replace it with "I prefer coffee now"? '
        'Say "replace it" to update, or "keep it" to keep the old fact.'
    )
    confirmations = []
    monkeypatch.setattr(SarjyAgent, "session", property(lambda self: _session_with(None)))

    async def run():
        def backend(request):
            body = json.loads(request.content or b"{}")
            if request.url.path.endswith("/memory/confirm"):
                confirmations.append(body)
                if len(confirmations) == 1:
                    return httpx.Response(
                        409,
                        json={
                            "detail": {
                                "code": "MEMORY_CLARIFICATION_REQUIRED",
                                "token": "clarified",
                                "confirmation_id": "cid",
                                "confirmation_revision": 2,
                                "target_id": "target",
                                "target_version": 1,
                                "question": replacement_question,
                            }
                        },
                    )
                return httpx.Response(
                    200, json={"status": "corrected" if body["decision"] == "replace" else "discarded"}
                )
            return httpx.Response(
                200,
                json={"turn_id": f"turn-{body.get('request_id')}", "context": {}, "memory_proposal": None},
            )

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {
                "token": "signed",
                "text": "I prefer coffee now",
                "confirmation_id": "cid",
                "confirmation_revision": 1,
                "question": "Should I remember this: I prefer coffee now?",
            }
            agent.memory_prompted_key = ("cid", 1)

            await agent.compile(SimpleNamespace(id="one", text_content="save it"))
            assert agent.memory_clarify is True
            assert agent.memory_proposal["confirmation_revision"] == 2
            assert agent.memory_proposal["question"] == replacement_question
            assert agent.memory_prompted_key is None and agent.memory_question_key is None

            # The deterministic question names the existing fact and offers both replies.
            chat = llm.ChatContext()
            chat.add_message(role="user", content="save it", id="one")
            chunks = [chunk async for chunk in agent.llm_node(chat, [], None)]
            assert replacement_question in "".join(chunk.delta.content or "" for chunk in chunks)

            # The question played out; only an explicit reply may now replace.
            agent.memory_prompted_key = ("cid", 2)
            await agent.compile(SimpleNamespace(id="two", text_content=reply))
            assert agent.memory_proposal is None
            if not expected_replaces:
                assert agent.memory_outcome == "not_saved"

    asyncio.run(run())
    decisions = [body.get("decision") for body in confirmations]
    assert decisions.count("save") == 1
    assert decisions.count("replace") == expected_replaces


def test_worker_refuses_consent_for_an_unprompted_revision():
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    paths = []

    async def run():
        def backend(request):
            paths.append(request.url.path)
            return httpx.Response(200, json={"turn_id": "turn", "context": {}, "memory_proposal": None})

        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {"token": "signed", "confirmation_id": "cid", "confirmation_revision": 2}
            agent.memory_clarify = True
            agent.memory_prompted_key = None
            await agent.compile(SimpleNamespace(id="m", text_content="replace it"))
            assert agent.memory_proposal is None
            assert agent.memory_outcome == "not_saved"

    asyncio.run(run())
    assert paths == ["/internal/agent/turn/start"]


def test_new_memories_always_carry_a_resolved_subject(tmp_path):
    """Every new row must have a subject; NULL rows are legacy-only."""
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        for index, text in enumerate(("Remember to renew the passport", "I prefer tea", "I am allergic to peanuts")):
            proposal = turn(client, headers, text, f"subject-{index}").json()["memory_proposal"]
            saved = client.post(
                "/internal/agent/memory/confirm",
                headers=headers,
                json={"token": proposal["token"], "decision": "save"},
            )
            assert saved.status_code == 200, saved.text

        # The REST adapter can store arbitrary content that the recognizer ignores.
        arbitrary = create_memory(client, chat, "a plain note without a first-person slot", "arbitrary-note")
        assert arbitrary.status_code == 201, arbitrary.text

    with closing(sqlite3.connect(file)) as db, db:
        subjects = [row[0] for row in db.execute("SELECT subject FROM memories ORDER BY created_at")]
    assert len(subjects) == 4
    assert all(isinstance(subject, str) and subject for subject in subjects), subjects


def test_advisory_subject_lock_is_transaction_scoped(monkeypatch):
    """The lock is pg_advisory_xact_lock inside a transaction, never session-level."""
    import asyncio
    import inspect
    from types import SimpleNamespace

    from app.services import memory_capture

    events = []

    class _Transaction:
        async def __aenter__(self):
            events.append("begin")
            return self

        async def __aexit__(self, exc_type, exc, tb):
            events.append("rollback" if exc_type is not None else "commit")

    class _LockSession:
        async def __aenter__(self):
            events.append("checkout")
            return self

        async def __aexit__(self, exc_type, exc, tb):
            events.append("return-to-pool")

        def begin(self):
            return _Transaction()

        async def execute(self, statement, parameters):
            events.append(("lock", str(statement), parameters["key"]))

    class _Bind:
        dialect = SimpleNamespace(name="postgresql")
        engine = object()

    def _lock_session_factory(*args, **kwargs):
        return _LockSession

    monkeypatch.setattr(memory_capture, "async_sessionmaker", _lock_session_factory)

    async def run():
        db = SimpleNamespace(bind=_Bind())
        async with memory_capture._advisory_subject_lock(db, "owner", "location"):
            events.append("write")

    asyncio.run(run())
    lock_index = events.index("begin") + 1
    assert events[lock_index] == ("lock", "SELECT pg_advisory_xact_lock(hashtext(:key))", "memcap:owner:location")
    assert events.index("commit") > events.index("write")
    assert events[-1] == "return-to-pool", "the pooled connection must not be returned while holding the lock"

    events.clear()

    async def run_failure():
        db = SimpleNamespace(bind=_Bind())
        with pytest.raises(RuntimeError):
            async with memory_capture._advisory_subject_lock(db, "owner", "location"):
                raise RuntimeError("effect failed")

    asyncio.run(run_failure())
    assert events[-2:] == ["rollback", "return-to-pool"]

    source = inspect.getsource(memory_capture)
    assert "pg_advisory_xact_lock" in source
    assert "pg_advisory_lock" not in source, "session-level advisory locks leak across pooled connections"
    assert "pg_advisory_unlock" not in source, "a transaction-scoped lock must not be manually unlocked"


def test_memory_write_is_aborted_after_a_lease_takeover(tmp_path, monkeypatch):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        from app.infrastructure.database import MemoryCaptureDecision
        from app.services import memory_capture

        engine, sessions = await open_store("lease.db", ["I prefer tea"])
        embedder = FakeEmbedder()
        request = proposal("I prefer tea", 0)
        entered, release = asyncio.Event(), asyncio.Event()
        original = memory_capture._require_lease
        calls = {"count": 0}
        # The in-process subject lock models one worker serializing itself; a
        # takeover comes from a different process, so give each call its own.
        monkeypatch.setattr(memory_capture, "_subject_lock", lambda owner_id, subject: asyncio.Lock())

        async def gated_require(db, payload, lease_id, **kwargs):
            calls["count"] += 1
            if calls["count"] == 1:
                entered.set()
                await release.wait()
            return await original(db, payload, lease_id, **kwargs)

        monkeypatch.setattr(memory_capture, "_require_lease", gated_require)
        try:
            stalled = asyncio.create_task(decision(sessions, embedder, request["token"], "save"))
            await entered.wait()

            # The stalled worker's lease expires and a retry takes it over.
            async with sessions() as db:
                row = await db.get(MemoryCaptureDecision, (request["confirmation_id"], 1))
                row.lease_expires_at = (datetime.now(UTC) - timedelta(seconds=1)).isoformat()
                await db.commit()
            kind, value = await decision(sessions, embedder, request["token"], "save")
            assert kind == "ok" and value["status"] == "saved", getattr(value, "code", None)

            release.set()
            kind, value = await stalled
            assert kind == "error" and isinstance(value, MemoryCaptureError)
            assert value.code == "MEMORY_LEASE_LOST"
            memories, receipts = await rows(sessions)
            assert memories == [("I prefer tea", 1, "active")]
            assert receipts == [(1, "save", "saved", None, None)]
            assert embedder.calls == ["I prefer tea"], "the stale worker must not embed or write"
        finally:
            release.set()
            await engine.dispose()

    asyncio.run(run())


def test_taken_over_lease_cannot_record_a_terminal_receipt(tmp_path):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        from app.domain.context_operations import verify_proposal
        from app.infrastructure.database import MemoryCaptureDecision
        from app.services import memory_capture
        from sqlalchemy import update

        engine, sessions = await open_store("receipt-lease.db", [])
        request = proposal("I prefer tea", 0)
        payload = verify_proposal(request["token"], SECRET)
        try:
            async with sessions() as db:
                claim = await memory_capture._claim_decision(
                    db,
                    payload=payload,
                    owner_id="owner",
                    conversation_id="chat",
                    token=request["token"],
                    decision="save",
                )
                assert claim is not None and claim.replay is None
                # A takeover replaces the lease before this worker records.
                await db.execute(
                    update(MemoryCaptureDecision)
                    .where(
                        MemoryCaptureDecision.confirmation_id == payload["confirmation_id"],
                        MemoryCaptureDecision.revision == 1,
                    )
                    .values(lease_id="taken-over")
                )
                await db.commit()
                with pytest.raises(MemoryCaptureError) as raised:
                    await memory_capture._record_decision(
                        db,
                        payload=payload,
                        owner_id="owner",
                        conversation_id="chat",
                        token=request["token"],
                        decision="save",
                        outcome="saved",
                        lease_id=claim.lease_id,
                    )
                assert raised.value.code == "MEMORY_LEASE_LOST"
                receipt = await db.get(MemoryCaptureDecision, (payload["confirmation_id"], 1))
                assert receipt.outcome == "applying" and receipt.lease_id == "taken-over"
            memories, _ = await rows(sessions)
            assert memories == []
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_memory_write_transaction_refuses_a_lost_lease(tmp_path):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        from app.infrastructure.database import Memory
        from app.services.memory import MemoryService
        from sqlalchemy import select

        engine, sessions = await open_store("guard.db", [])

        async def lost(_db):
            raise MemoryCaptureError("MEMORY_LEASE_LOST", 409)

        try:
            async with sessions() as db:
                service = MemoryService(db, FakeEmbedder())
                with pytest.raises(MemoryCaptureError):
                    await service.create_memory("owner", "chat", None, "I prefer tea", "guard-key", guard=lost)
            async with sessions() as db:
                assert await db.scalar(select(Memory).where(Memory.owner_id == "owner")) is None
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_decision_lease_reads_are_owner_scoped(tmp_path):
    asyncio, open_store, proposal, decision, rows, MemoryCaptureError = _capture_harness(tmp_path)

    async def run():
        from app.domain.context_operations import verify_proposal
        from app.services import memory_capture

        engine, sessions = await open_store("owner-scope.db", [])
        request = proposal("I prefer tea", 0)
        payload = verify_proposal(request["token"], SECRET)
        try:
            async with sessions() as db:
                claim = await memory_capture._claim_decision(
                    db,
                    payload=payload,
                    owner_id="owner",
                    conversation_id="chat",
                    token=request["token"],
                    decision="save",
                )
                assert claim is not None and claim.lease_id is not None
                assert await memory_capture._decision(db, payload["confirmation_id"], 1, "someone-else") is None, (
                    "another owner must not see this decision"
                )
                with pytest.raises(MemoryCaptureError) as raised:
                    await memory_capture._require_lease(db, {**payload, "owner_id": "someone-else"}, claim.lease_id)
                assert raised.value.code == "MEMORY_LEASE_LOST"
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_lease_expiry_is_compared_as_time_not_text():
    from app.services.leases import lease_expired, lease_expiry

    now = datetime.now(UTC)
    # Timestamps have variable microsecond precision, so expiry is decided by
    # parsing them as instants; a non-ISO value must fail closed (string
    # ordering would silently treat it as live).
    assert lease_expired((now - timedelta(seconds=60)).replace(microsecond=0).isoformat()) is True
    assert lease_expired((now + timedelta(seconds=60)).replace(microsecond=0).isoformat()) is False
    assert lease_expired((now + timedelta(seconds=60)).isoformat()) is False
    assert lease_expired(lease_expiry()) is False
    assert lease_expired(lease_expiry(seconds=-1)) is True
    assert lease_expired(None) is True
    assert lease_expired("not-a-timestamp") is True


def test_referential_content_is_never_stored(tmp_path):
    from app.domain.memory_capture import is_referential

    assert is_referential("it")
    assert is_referential("that thing")
    assert is_referential("this one")
    assert is_referential("something")
    assert is_referential("remember it")
    assert not is_referential("I prefer tea")
    assert not is_referential("to renew the passport")

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        # The worker may be offered a referential candidate, but confirming it
        # must be refused rather than stored as a bare reference.
        proposal = turn(client, headers, "remember it", "referential-1").json()["memory_proposal"]
        assert proposal is not None
        refused = client.post(
            "/internal/agent/memory/confirm",
            headers=headers,
            json={"token": proposal["token"], "decision": "save"},
        )
        assert refused.status_code == 422
        assert refused.json()["detail"]["code"] == "MEMORY_REFERENTIAL_CAPTURE"

        # The REST write path refuses the same bare reference.
        direct = create_memory(client, chat, "it", "referential-2")
        assert direct.status_code == 422
        assert direct.json()["detail"]["code"] == "REFERENTIAL_MEMORY_CONTENT"

    assert memory_rows(file) == []


@pytest.mark.parametrize(
    ("reply", "outcome", "contents"),
    [
        ("remember it", "save", ["I prefer tea"]),
        ("yes", "save", ["I prefer tea"]),
        ("yeah", "save", ["I prefer tea"]),
        ("sure", "save", ["I prefer tea"]),
        ("ok", "save", ["I prefer tea"]),
        ("go ahead", "save", ["I prefer tea"]),
        ("no", "discard", []),
        ("nope", "discard", []),
        ("not now", "discard", []),
        ("skip", "discard", []),
        ("that", "not_saved", []),
        ("it", "not_saved", []),
        ("remember this", "not_saved", []),
        ("remember that", "not_saved", []),
    ],
)
def test_worker_confirmation_reply_is_never_also_a_new_capture(tmp_path, reply, outcome, contents):
    """Real worker + real API: a decision turn cannot enqueue another capture."""
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")  # the spoken consent flow is ask mode only

        async def run():
            def backend(request):
                response = client.post(request.url.path, headers=headers, json=json.loads(request.content or b"{}"))
                return httpx.Response(response.status_code, json=response.json())

            async with httpx.AsyncClient(base_url="http://fixture", transport=httpx.MockTransport(backend)) as real:
                agent = SarjyAgent(real, {"llm": {"provider": "deepseek_direct"}}, "Rules")
                await agent.compile(SimpleNamespace(id="fact", text_content="I prefer tea"))
                assert agent.memory_proposal is not None
                assert agent.memory_proposal["text"] == "I prefer tea"
                agent.memory_prompted_key = agent._proposal_key(agent.memory_proposal)

                await agent.compile(SimpleNamespace(id="reply-1", text_content=reply))
                assert agent.memory_outcome == outcome
                assert agent.memory_proposal is None, "the decision turn must not enqueue a new capture"

                # Repeating the reply has nothing left to confirm and must not
                # regenerate the same referential question.
                await agent.compile(SimpleNamespace(id="reply-2", text_content=reply))
                assert agent.memory_proposal is None, "a repeat reply must not regenerate a capture"

        asyncio.run(run())

    rows = memory_rows(file)
    assert [row[0] for row in rows] == contents
    assert all(row[0].casefold() not in {"it", "that", "this"} for row in rows)


def test_decision_turn_does_not_adopt_a_proposal_offered_by_the_server():
    """Worker contract: even if the server proposes on a decision turn, ignore it."""
    import asyncio
    from types import SimpleNamespace

    import httpx
    from main import SarjyAgent

    confirms = []

    def backend(request):
        if request.url.path.endswith("/memory/confirm"):
            confirms.append(json.loads(request.content))
            return httpx.Response(200, json={"status": "saved"})
        return httpx.Response(
            200,
            json={
                "turn_id": "turn",
                "context": {},
                "memory_proposal": {
                    "token": "new",
                    "text": "it",
                    "confirmation_id": "new-cid",
                    "confirmation_revision": 1,
                    "question": "Should I remember this: it?",
                },
            },
        )

    async def run():
        async with httpx.AsyncClient(base_url="http://test", transport=httpx.MockTransport(backend)) as client:
            agent = SarjyAgent(client, {"llm": {"provider": "deepseek_direct"}}, "Rules")
            agent.memory_proposal = {
                "token": "signed",
                "text": "I prefer tea",
                "confirmation_id": "cid",
                "confirmation_revision": 1,
            }
            agent.memory_prompted_key = ("cid", 1)
            await agent.compile(SimpleNamespace(id="confirm", text_content="remember it"))
            assert agent.memory_outcome == "save"
            assert agent.memory_proposal is None

    asyncio.run(run())
    assert confirms == [{"token": "signed", "decision": "save"}]


def _proposal_blobs(file):
    """Serialized proposal copies only: not the user's turn text or compiled context."""
    with closing(sqlite3.connect(file)) as db:
        blobs = []
        for table in ("memory_write_requests", "memory_capture_decisions", "tool_calls"):
            blobs.extend(row[0] for row in db.execute(f"SELECT result FROM {table}") if row[0] is not None)
        for (snapshot,) in db.execute("SELECT snapshot FROM turns"):
            proposal = json.loads(snapshot).get("memory_proposal") if snapshot else None
            if proposal is not None:
                blobs.append(json.dumps(proposal))
        blobs.extend(row[0] for row in db.execute("SELECT payload FROM context_operations") if row[0] is not None)
    return blobs


def test_deleting_a_captured_memory_scrubs_proposal_copies_and_replays(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")

        first = turn(client, headers, "I prefer tea with mint", "fact-1").json()["memory_proposal"]
        saved = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        ).json()
        memory_id = saved["memory"]["id"]

        second = turn(client, headers, "My name is Sam", "fact-2").json()["memory_proposal"]
        kept = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        ).json()
        assert kept["status"] == "saved" and kept["memory"]["id"] != memory_id

        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        assert all("tea with mint" not in json.dumps(blob) for blob in _proposal_blobs(file))

        replayed_turn = turn(client, headers, "I prefer tea with mint", "fact-1").json()
        assert replayed_turn["memory_proposal"]["state"] == "discarded"
        assert replayed_turn["memory_proposal"]["token"] is None
        assert "tea with mint" not in json.dumps(replayed_turn["memory_proposal"])

        replayed_confirm = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": first["token"], "decision": "save"}
        )
        assert replayed_confirm.status_code == 200, replayed_confirm.text
        assert replayed_confirm.json()["status"] == "discarded"
        assert replayed_confirm.json()["memory"] is None
        assert "tea with mint" not in replayed_confirm.text

        # A different, undeleted memory keeps its idempotent replay.
        kept_turn = turn(client, headers, "My name is Sam", "fact-2").json()
        assert kept_turn["memory_proposal"]["state"] == "saved"
        assert kept_turn["memory_proposal"]["text"] == "My name is Sam"
        kept_confirm = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": second["token"], "decision": "save"}
        )
        assert kept_confirm.status_code == 200, kept_confirm.text
        assert kept_confirm.json()["status"] == "saved" and kept_confirm.json()["idempotent"] is True
        assert kept_confirm.json()["memory"]["id"] == kept["memory"]["id"]

        # Deleting twice is harmless and leaves the tombstone intact.
        assert client.delete(f"/v1/memories/{memory_id}").json()["changed"] is False
        assert all("tea with mint" not in json.dumps(blob) for blob in _proposal_blobs(file))


def test_wordle_mode_proposes_no_memory_and_uses_the_game_prompt(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")
        started = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "game-1", "text": "I prefer tea with mint", "wordle_open": True},
        ).json()
        assert started["memory_proposal"] is None
        assert "playing the daily Wordle" in started["context"]["model_request"]["instructions"]
        # The same sentence outside the game still asks to remember it.
        closed = client.post(
            "/internal/agent/turn/start",
            headers=headers,
            json={"request_id": "chat-1", "text": "I prefer tea with mint", "wordle_open": False},
        ).json()
        assert closed["memory_proposal"] is not None


def _confirm_save(client, headers, request_id, text):
    proposal = turn(client, headers, text, request_id).json()["memory_proposal"]
    saved = client.post(
        "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
    ).json()
    return proposal, saved["memory"]["id"]


def test_a_proposal_left_claimed_by_a_crash_is_scrubbed_and_cannot_be_finished(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")
        proposal, memory_id = _confirm_save(client, headers, "fact-1", "I prefer tea with mint")
        # The crash window: the memory was written but the proposal row never recorded its response.
        with closing(sqlite3.connect(file)) as db, db:
            row = db.execute(
                "SELECT id, result FROM memory_write_requests WHERE request_key=?", (proposal["confirmation_id"],)
            ).fetchone()
            result = json.loads(row[1])
            result.pop("response", None)
            result.pop("decision", None)
            db.execute(
                "UPDATE memory_write_requests SET state='claimed', result=? WHERE id=?", (json.dumps(result), row[0])
            )

        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        assert not any("tea with mint" in blob for blob in _proposal_blobs(file))
        with closing(sqlite3.connect(file)) as db:
            state = db.execute(
                "SELECT state FROM memory_write_requests WHERE request_key=?", (proposal["confirmation_id"],)
            ).fetchone()[0]
        # Discarded rows cannot be finished later, so a confirm that completes after the delete writes nothing back.
        assert state == "discarded"
        replay = turn(client, headers, "I prefer tea with mint", "fact-1").json()["memory_proposal"]
        assert replay.get("token") is None and "tea with mint" not in json.dumps(replay)


def test_deleting_a_memory_removes_it_from_stored_compiled_prompts(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")
        _, memory_id = _confirm_save(client, headers, "fact-1", "I prefer tea with mint")
        later = turn(client, headers, "What do I like to drink?", "q-1").json()["turn_id"]

        def snapshots():
            with closing(sqlite3.connect(file)) as db:
                return {row[0]: row[1] or "" for row in db.execute("SELECT id, snapshot FROM turns")}

        before = snapshots()
        assert memory_id in before[later] and "tea with mint" in before[later]  # the prompt carried the fact
        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        after = snapshots()
        assert "tea with mint" not in after[later]

        # Turns that never carried the memory are untouched, apart from the proposal key of the source turn.
        def stable(raw):
            value = json.loads(raw) if raw else {}
            value.pop("memory_proposal", None)
            return value

        assert {key: stable(value) for key, value in after.items() if key != later} == {
            key: stable(value) for key, value in before.items() if key != later
        }


def test_deleting_a_memory_ends_the_lease_of_its_capture_decision(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")
        proposal, memory_id = _confirm_save(client, headers, "fact-1", "I prefer tea with mint")
        # Put the decision back mid-flight: claimed by a live worker that has not written yet.
        with closing(sqlite3.connect(file)) as db, db:
            db.execute(
                "UPDATE memory_capture_decisions SET outcome='applying', lease_id='lease', result=NULL, "
                "lease_expires_at='2999-01-01T00:00:00+00:00' WHERE confirmation_id=?",
                (proposal["confirmation_id"],),
            )
        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        with closing(sqlite3.connect(file)) as db:
            outcome, lease = db.execute(
                "SELECT outcome, lease_id FROM memory_capture_decisions WHERE confirmation_id=?",
                (proposal["confirmation_id"],),
            ).fetchone()
        # With no live lease the late confirm cannot write the fact back.
        assert outcome == "discarded" and lease is None
        late = client.post(
            "/internal/agent/memory/confirm", headers=headers, json={"token": proposal["token"], "decision": "save"}
        )
        assert late.json().get("status") != "saved", late.text
        assert not _active_texts(file, "tea with mint")


def _active_texts(file, text):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(
            "SELECT id FROM memories WHERE content LIKE ? AND status != 'deleted'", (f"%{text}%",)
        ).fetchall()


def test_delete_and_every_committing_write_take_the_per_owner_lock_first(tmp_path, monkeypatch):
    from app.services import memory, memory_visibility

    calls = []
    real = memory_visibility.lock_owner_memories

    async def spy(db, owner_id):
        calls.append(owner_id)
        await real(db, owner_id)

    monkeypatch.setattr(memory_visibility, "lock_owner_memories", spy)
    monkeypatch.setattr(memory, "lock_owner_memories", spy)
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_mode(file, owner, "ask")
        _proposal, memory_id = _confirm_save(client, headers, "fact-1", "I prefer tea with mint")
        assert calls == [owner], "the committing write takes the lock"
        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        assert calls == [owner, owner], "the delete takes it too"


def test_stored_prompt_scrub_matches_whole_words_and_short_facts():
    from app.services.memory_visibility import _text_variants, _without

    assert _without("I am female, not male", _text_variants({"male"})) == "I am female, not "
    assert _without("tea instead", _text_variants({"tea"})) == " instead"
    assert _without({"a": ["12", '{"text":"12"}']}, _text_variants({"12"})) == {"a": ["", "{}"]}


def test_a_retry_of_a_deleted_memory_request_is_refused_not_a_500(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        add_turn_session(file, chat, owner)
        created = create_memory(client, chat, "I prefer green tea", "k1")
        assert created.status_code == 201
        assert client.delete(f"/v1/memories/{created.json()['id']}").status_code == 200
        retry = create_memory(client, chat, "I prefer green tea", "k1")
        assert retry.status_code == 409


def test_scrub_keeps_arabic_combining_marks_with_their_word():
    from app.services.memory_visibility import _text_variants, _without

    assert _without("مُحَمَّدٌ", _text_variants({"مُحَمَّد"})) == "مُحَمَّدٌ"
    assert _without("اسمي مُحَمَّد", _text_variants({"مُحَمَّد"})) == "اسمي "


def test_the_commit_guard_refuses_a_proposal_a_delete_already_discarded(tmp_path):
    """A confirm parked before it owned a decision row is fenced by the proposal's tombstone, not a row lock."""
    import asyncio

    from app.infrastructure.database import MemoryCaptureDecision, MemoryWriteRequest
    from app.services.memory_capture import MemoryCaptureError, _decision_values, _require_lease

    _asyncio, open_store, _proposal, _decision, _rows, _error = _capture_harness(tmp_path)
    payload = {"confirmation_id": "conf-1", "revision": 1, "owner_id": "owner", "exp": 4_000_000_000}

    async def attempt(state, result):
        engine, sessions = await open_store(f"guard-{state}.db", ["I prefer tea"])
        async with sessions() as db:
            db.add(
                MemoryCaptureDecision(
                    **_decision_values(
                        payload=payload,
                        owner_id="owner",
                        conversation_id="chat",
                        token="t",
                        decision="save",
                        outcome="applying",
                        lease_id="lease",
                    )
                )
            )
            db.add(
                MemoryWriteRequest(
                    id="w1",
                    owner_id="owner",
                    conversation_id="chat",
                    request_key="conf-1",
                    fingerprint="f",
                    state=state,
                    result=result,
                )
            )
            await db.commit()
        try:
            async with sessions() as db:
                try:
                    await _require_lease(db, payload, "lease", lock=True)
                except MemoryCaptureError as exc:
                    return exc.code
            return "ok"
        finally:
            await engine.dispose()

    assert asyncio.run(attempt("claimed", {"proposal": {"text": "I prefer tea"}})) == "ok"
    assert asyncio.run(attempt("discarded", None)) == "MEMORY_LEASE_LOST"
    assert asyncio.run(attempt("claimed2", {"scrubbed": True})) == "MEMORY_LEASE_LOST"


def test_a_scrubbed_snapshot_keeps_a_consistent_prompt_digest():
    from app.domain.context import prompt_sha256
    from app.services.memory_visibility import _rehashed, _text_variants, _without

    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "I prefer tea with mint"}]
    snapshot = {
        "messages": messages,
        "canonical_prompt_sha256": prompt_sha256(messages),
        "manifest": {"canonical_prompt_sha256": prompt_sha256(messages)},
    }
    scrubbed = _rehashed(_without(snapshot, _text_variants({"tea with mint"})))
    digest = prompt_sha256(scrubbed["messages"])
    assert "tea with mint" not in json.dumps(scrubbed)
    assert scrubbed["canonical_prompt_sha256"] == digest == scrubbed["manifest"]["canonical_prompt_sha256"]
    assert digest != prompt_sha256(messages)


def test_trailing_save_imperative_is_not_part_of_the_fact():
    capture = parse_capture("My name is Adurman. Save this fact.")
    assert capture is not None
    assert capture.text == "My name is Adurman"
    assert capture.value == "adurman"


def test_trailing_remember_imperative_is_stripped_from_an_ordinary_fact():
    capture = parse_capture("I live in Tripoli. Please remember it.")
    assert capture is not None
    assert capture.text == "I live in Tripoli"
    assert capture.value == "tripoli"


def test_a_save_word_inside_the_sentence_is_kept():
    # Only a separate instruction is stripped: no punctuation or "please" before it means it is part of the fact.
    capture = parse_capture("I like to keep it")
    assert capture is None or capture.text == "I like to keep it"
