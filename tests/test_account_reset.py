"""POST /v1/account/reset: the account becomes new again, only for its owner, and the login stays (owner, 2 Dec)."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime

from app.main import create_app
from fastapi.testclient import TestClient
from test_conversation_delete import configured, seed_copy
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, set_mode, turn

# Every table that holds an owner's data, with how to find that owner's rows.
OWNED = {
    "conversations": "owner_id = :o",
    "turns": "conversation_id IN (SELECT id FROM conversations WHERE owner_id = :o)",
    "tool_calls": "turn_id IN (SELECT t.id FROM turns t JOIN conversations c ON c.id = t.conversation_id"
    " WHERE c.owner_id = :o)",
    "context_snapshots": "turn_id IN (SELECT t.id FROM turns t JOIN conversations c ON c.id = t.conversation_id"
    " WHERE c.owner_id = :o)",
    "voice_sessions": "owner_id = :o",
    "memories": "owner_id = :o",
    "memory_terms": "owner_id = :o",
    "memory_write_requests": "owner_id = :o",
    "memory_capture_decisions": "owner_id = :o",
    "context_operations": "owner_id = :o",
    "context_exclusions": "owner_id = :o",
    "user_settings": "owner_id = :o",
}


def counts(file, owner):
    with closing(sqlite3.connect(file)) as db:
        return {
            table: db.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", {"o": owner}).fetchone()[0]
            for table, where in OWNED.items()
        }


def end_calls(file, owner):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "UPDATE voice_sessions SET status='ended', expires_at=? WHERE owner_id=?",
            (datetime.now(UTC).isoformat(), owner),
        )


def filled_account(client, file, identifier):
    """An account with a chat, a turn, settings and one row of every stored copy, its call already ended."""
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    headers = add_turn_session(file, chat, owner, identifier)
    turn_id = turn(client, headers, "hello there", f"{identifier}-t1").json()["turn_id"]
    set_mode(file, owner, "auto")
    return owner, chat, turn_id


def test_reset_deletes_everything_of_the_owner_only_and_keeps_the_login(tmp_path):
    file, settings = configured(tmp_path)
    app = create_app(settings, embedding_adapter=FakeEmbedder())
    with TestClient(app) as client, TestClient(app) as stranger:
        owner, chat, turn_id = filled_account(client, file, "mine")
        seed_copy(file, chat, owner, turn_id)
        other, other_chat, other_turn = filled_account(stranger, file, "theirs")
        end_calls(file, owner)
        end_calls(file, other)
        before = counts(file, other)
        assert all(counts(file, owner).values())

        reset = client.post("/v1/account/reset", json={"confirm": "RESET"})

        assert reset.status_code == 204, reset.text
        assert counts(file, owner) == dict.fromkeys(OWNED, 0)
        assert counts(file, other) == before
        # Still signed in, as a new account: an empty chat list, default settings, and a new chat works.
        assert client.get("/v1/conversations").json() == []
        assert client.get("/v1/settings").status_code == 200
        assert client.post("/v1/conversations").status_code == 201
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT COUNT(*) FROM identities WHERE id = ?", (owner,)).fetchone()[0] == 1
        assert [item["id"] for item in stranger.get("/v1/conversations").json()] == [other_chat]


def test_reset_is_refused_during_a_live_call_and_changes_nothing(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner, chat, _ = filled_account(client, file, "live")
        before = counts(file, owner)

        refused = client.post("/v1/account/reset", json={"confirm": "RESET"})

        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "CALL_ACTIVE"
        assert counts(file, owner) == before
        end_calls(file, owner)
        assert client.post("/v1/account/reset", json={"confirm": "RESET"}).status_code == 204
        assert client.get("/v1/conversations").json() == []


def test_reset_needs_the_typed_confirmation_and_a_signed_in_caller(tmp_path):
    file, settings = configured(tmp_path)
    app = create_app(settings, embedding_adapter=FakeEmbedder())
    with TestClient(app) as client, TestClient(app) as anonymous:
        owner, _, _ = filled_account(client, file, "confirm")
        end_calls(file, owner)
        before = counts(file, owner)

        for body in (None, {}, {"confirm": "reset"}, {"confirm": "RESET", "extra": 1}):
            response = client.post("/v1/account/reset", json=body)
            assert response.status_code == 422, (body, response.text)
        assert anonymous.post("/v1/account/reset", json={"confirm": "RESET"}).status_code == 401
        assert counts(file, owner) == before
