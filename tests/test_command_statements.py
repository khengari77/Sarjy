"""Statement-count regressions for POST /internal/agent/command."""

import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.engine import Engine

# Measured on this fixture: the command request used to issue four statements
# (guard, turn, conversation, then an unconditional UPDATE). The joined read
# and conditional supersede leave two.
STATEMENTS_BEFORE = 4
STATEMENTS_AFTER = 2
START = "/internal/agent/turn/start"
COMMAND = "/internal/agent/command"


def configured(tmp_path):
    file = tmp_path / "command.db"
    return file, Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
    )


def seed(file, chat, *, pending=False):
    with closing(sqlite3.connect(file)) as db, db:
        owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (chat,)).fetchone()[0]
        if pending:
            db.execute(
                "INSERT INTO context_operations (id,owner_id,conversation_id,command_type,payload,idempotency_key,"
                "outcome,created_at) VALUES (?,?,?,?,?,?,?,?)",
                (
                    "op-pending",
                    owner,
                    chat,
                    "exclude_proposal",
                    "{}",
                    "key-pending",
                    "proposed",
                    "2026-01-01T00:00:00+00:00",
                ),
            )
        db.execute(
            "INSERT INTO voice_sessions (id,conversation_id,owner_id,room_name,status,expires_at,pipeline) "
            "VALUES (?,?,?,?,?,?,?)",
            ("session", chat, owner, "room", "active", (datetime.now(UTC) + timedelta(minutes=10)).isoformat(), "{}"),
        )
        db.commit()
    return {"x-agent-secret": "test-service-secret", "x-session-id": "session", "x-room-name": "room"}


@contextmanager
def capture_statements():
    statements: list[str] = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        yield statements
    finally:
        event.remove(Engine, "before_cursor_execute", capture)


def start_turn(client, headers):
    response = client.post(START, headers=headers, json={"request_id": "source", "text": "Tell me a story."})
    assert response.status_code == 200, response.text
    return response.json()["turn_id"]


def test_command_with_nothing_pending_issues_no_update(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        headers = seed(file, chat)
        turn_id = start_turn(client, headers)
        with capture_statements() as statements:
            response = client.post(COMMAND, headers=headers, json={"turn_id": turn_id})
        assert response.json() == {"command": None, "memory_op": None}
        after = len(statements)
        assert after == STATEMENTS_AFTER
        assert after <= STATEMENTS_BEFORE - 2
        assert not [statement for statement in statements if statement.lstrip().upper().startswith("UPDATE")]


def test_the_joined_read_does_not_load_the_whole_turn_snapshot(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        headers = seed(file, chat)
        turn_id = start_turn(client, headers)
        with capture_statements() as statements:
            assert client.post(COMMAND, headers=headers, json={"turn_id": turn_id}).status_code == 200
    joined = next(
        statement for statement in statements if "FROM voice_sessions" in statement and "JOIN turns" in statement
    ).lower()
    assert "json_extract(turns.snapshot" in joined
    assert "turns.text" in joined
    # A whole-entity select would also fetch these unused columns and the snapshot blob itself. The ask turn's time
    # is read on purpose, as one labelled column (a call question counts its next turn from it).
    assert "turns.status" not in joined
    assert "turns.created_at as turn_created_at" in joined


def test_command_with_a_pending_proposal_supersedes_it(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        headers = seed(file, chat, pending=True)
        turn_id = start_turn(client, headers)
        with capture_statements() as statements:
            response = client.post(COMMAND, headers=headers, json={"turn_id": turn_id})
        assert response.json() == {"command": None, "memory_op": None}
        assert [statement for statement in statements if statement.lstrip().upper().startswith("UPDATE")]
    with closing(sqlite3.connect(file)) as db, db:
        outcome = db.execute("SELECT outcome FROM context_operations WHERE id='op-pending'").fetchone()[0]
    assert outcome == "superseded"


def test_the_joined_read_keeps_every_rejection_of_the_guard(tmp_path):
    """The fast path must never accept what the guard rejects, and must keep its status codes."""
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        headers = seed(file, chat)
        turn_id = start_turn(client, headers)

        def command(changed_headers=None, turn=turn_id):
            return client.post(COMMAND, headers={**headers, **(changed_headers or {})}, json={"turn_id": turn})

        assert command({"x-agent-secret": "wrong"}).status_code == 401
        assert command({"x-room-name": "other-room"}).status_code == 403
        assert command({"x-session-id": "missing"}).status_code == 403
        assert command(turn="no-such-turn").status_code == 404
        with closing(sqlite3.connect(file)) as db, db:
            assistant = db.execute(
                "SELECT id FROM turns WHERE conversation_id=? AND role='assistant' LIMIT 1", (chat,)
            ).fetchone()
            db.execute("UPDATE voice_sessions SET status='ended' WHERE id='session'")
        assert command().status_code == 403
        if assistant is not None:
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE voice_sessions SET status='active' WHERE id='session'")
            assert command(turn=assistant[0]).status_code == 404


class _SilentJev:
    """A configured Jev that hears nothing: the reads must not depend on whether Jev is configured."""

    async def classify(self, *, request_id, instruction):
        return None


def test_with_jev_configured_an_ordinary_turn_reads_one_more_row_at_most(tmp_path):
    # Review of #437: with Jev configured, every turn read the call and memory question rows (3 reads) even with no
    # question open. One gate read now decides whether any question is in play.
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.app.state.ui_classifier = _SilentJev()
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        headers = seed(file, chat)
        turn_id = start_turn(client, headers)
        with capture_statements() as statements:
            response = client.post(COMMAND, headers=headers, json={"turn_id": turn_id})
        assert response.status_code == 200, response.text
        assert len(statements) <= STATEMENTS_AFTER + 1, statements
