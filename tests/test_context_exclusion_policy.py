"""Explicit keep/exclude semantics for budget-classified memory (#80).

The policy correction is deliberate: currency words label a record but never
confer permanent immunity.  Explicit `keep` authority wins; explicit `exclude`
authority is required to remove a budget-classified record.  A query that names
budget/cost/price without either authority (for example because a parser lost
its keep exception) surfaces the record as ambiguous instead of silently
excluding it.
"""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

from action_harness import create_memory
from app.config import Settings
from app.main import create_app as real_create_app
from fastapi.testclient import TestClient


class FakeEmbedder:
    async def embed(self, db, text):
        return (1.0,) + (0.0,) * 1535


def create_app(settings):
    return real_create_app(settings, embedding_adapter=FakeEmbedder())


def configured(tmp_path):
    file = tmp_path / "policy.db"
    return file, Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
    )


ROWS = (
    ("trip", "Trip to Tripoli from 1 to 5 May"),
    ("hotel", "Hotel in Rome, 3 nights"),
    ("budget", "Budget 500 USD for the trip"),
)


def seed(file, chat, rows=ROWS):
    with closing(sqlite3.connect(file)) as db, db:
        for record_id, content in rows:
            db.execute(
                "INSERT INTO memories (id,owner_id,content,embedding_model,source_conversation_id,version,status,created_at,updated_at) "
                "VALUES (?, (SELECT owner_id FROM conversations WHERE id=?), ?, 'text-embedding-3-small', ?, 1, 'active', "
                "'2026-11-12T00:00:00+00:00', '2026-11-12T00:00:00+00:00')",
                (record_id, chat, content, chat),
            )
        db.execute("UPDATE memories SET embedding=?", (json.dumps([1.0] + [0.0] * 1535),))
        db.commit()


def add_scoped_memory(file, conversation_id, memory_id, content, scope):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO memories (id,owner_id,content,embedding,embedding_model,source_conversation_id,version,"
            "status,scope,created_at,updated_at) VALUES (?, (SELECT owner_id FROM conversations WHERE id=?), ?, ?, "
            "'text-embedding-3-small', ?, 1, 'active', ?, '2026-11-12T00:00:00+00:00', "
            "'2026-11-12T00:00:00+00:00')",
            (memory_id, conversation_id, content, json.dumps([1.0] + [0.0] * 1535), conversation_id, scope),
        )
        db.commit()


def counts(file):
    with closing(sqlite3.connect(file)) as db, db:
        revision = db.execute("SELECT revision FROM conversations").fetchone()[0]
        exclusions = db.execute("SELECT count(*) FROM context_exclusions").fetchone()[0]
        active = db.execute("SELECT count(*) FROM context_exclusions WHERE active=1").fetchone()[0]
        operations = db.execute("SELECT count(*) FROM context_operations").fetchone()[0]
        ledger = db.execute("SELECT day, provider, reserved_units FROM development_budgets ORDER BY day, provider")
        ledger = ledger.fetchall()
    return revision, exclusions, active, operations, ledger


def add_turn_session(file, chat):
    with closing(sqlite3.connect(file)) as db, db:
        owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (chat,)).fetchone()[0]
        db.execute(
            "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) VALUES (?,?,?,?,?,?,?)",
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
        db.commit()
    return {"x-agent-secret": "test-service-secret", "x-session-id": "session", "x-room-name": "room"}


def start_turn(client, headers, request_id="next", text="What do I remember?"):
    response = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": text})
    assert response.status_code == 200, response.text
    return response.json()["context"]


def test_explorer_projection_matches_the_compiled_candidate_bound(tmp_path, monkeypatch):
    """No backfill past the compiler's bounded candidate window.

    The compiler takes the newest N active facts and only then drops excluded
    ids; it never refills the window. The list must use that same view, so a
    fact outside the window is eligible but not a next-context candidate.
    """
    monkeypatch.setattr("app.services.context_assembly.MEMORY_CANDIDATE_LIMIT", 2)
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        created = []
        for index, content in enumerate(("Fact one", "Fact two", "Fact three")):
            response = create_memory(client, chat, content, f"bound-{index}")
            assert response.status_code == 201, response.text
            created.append(response.json()["id"])

        listed = client.get("/v1/memories", params={"conversation_id": chat, "limit": 100}).json()
        by_id = {item["id"]: item for item in listed["items"]}
        candidates = [memory_id for memory_id in created if by_id[memory_id]["included_in_conversation"]]
        outside = [memory_id for memory_id in created if not by_id[memory_id]["included_in_conversation"]]
        assert len(candidates) == 2
        assert len(outside) == 1
        assert by_id[outside[0]]["candidate_eligible"] is True
        assert by_id[outside[0]]["excluded_in_conversation"] is False

        headers = add_turn_session(file, chat)
        context = start_turn(client, headers, request_id="bound", text="What do I remember?")
        assert set(candidates) <= set(context["included_record_ids"])
        assert outside[0] not in context["included_record_ids"]


def test_ordinary_facts_are_not_classified_as_budget(tmp_path):
    """A currency-ish word must not turn every stored fact into money policy."""
    _file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        for index, content in enumerate(("I prefer tea over coffee", "Budget 500 USD for the trip")):
            response = create_memory(client, chat, content, f"kind-{index}")
            assert response.status_code == 201, response.text
        listed = client.get("/v1/memories", params={"conversation_id": chat, "limit": 100}).json()
        kinds = {item["content"]: item["kind"] for item in listed["items"]}
        assert kinds["I prefer tea over coffee"] == "memory"
        assert kinds["Budget 500 USD for the trip"] == "budget"
