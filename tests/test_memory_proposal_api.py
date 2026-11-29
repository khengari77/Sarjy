"""The browser Save / Not now card over the armed memory proposal (#ux-3)."""

import sqlite3
from contextlib import closing

from app.main import create_app
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured, memory_rows, set_mode, turn
from test_memory_scope_api import create_global, expire_proposal, memory_records

PROPOSAL = "/v1/conversations/{chat}/memory/proposal"
DECISION = "/v1/conversations/{chat}/memory/proposal/decision"
SPOKEN_CONFIRM = "/internal/agent/memory/confirm"


def end_sessions(file, conversation_id):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE voice_sessions SET status='ended' WHERE conversation_id=?", (conversation_id,))
        db.commit()


def arm_for(client, file, chat, owner, text, request_id):
    headers = add_turn_session(file, chat, owner, identifier=f"session-{request_id}")
    body = turn(client, headers, text, request_id).json()
    proposal = body["memory_proposal"]
    assert proposal is not None, body
    return proposal, headers


def arm(client, file, chat, owner, text, request_id):
    proposal, _ = arm_for(client, file, chat, owner, text, request_id)
    return proposal


def decide(client, chat, confirmation_id, decision):
    return client.post(
        DECISION.format(chat=chat),
        json={"confirmation_id": confirmation_id, "decision": decision},
    )


def test_proposal_is_null_until_armed_and_never_leaks_the_token(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        listed = client.get("/v1/conversations").json()
        assert listed[0]["effective_memory_mode"] == "ask"
        assert "memory_mode" in listed[0]

        assert client.get(PROPOSAL.format(chat=chat)).json() == {"proposal": None}

        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        response = client.get(PROPOSAL.format(chat=chat))
        assert response.status_code == 200
        armed = response.json()["proposal"]
        assert armed["confirmation_id"] == proposal["confirmation_id"]
        assert armed["text"] == "I prefer tea with mint"
        assert armed["kind"] == "save"
        assert armed["created_at"]
        assert "token" not in armed
        assert proposal["token"] not in response.text
        assert [row[0] for row in memory_rows(file)] == []

        sibling = client.post("/v1/conversations").json()["id"]
        assert client.get(PROPOSAL.format(chat=sibling)).json() == {"proposal": None}


def test_proposal_is_owner_scoped_and_deleted_chats_are_not_found(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        with closing(TestClient(client.app)) as other:
            other.post("/v1/demo-session")
            foreign = other.get(PROPOSAL.format(chat=chat))
            assert foreign.status_code == 404
            assert foreign.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"
            refused = decide(other, chat, proposal["confirmation_id"], "confirm")
            assert refused.status_code == 404
            assert refused.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"
        assert memory_rows(file) == []

        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE voice_sessions SET status='ended' WHERE conversation_id=?", (chat,))
            db.commit()
        assert client.delete(f"/v1/conversations/{chat}").status_code == 204
        assert client.get(PROPOSAL.format(chat=chat)).status_code == 404
        assert decide(client, chat, proposal["confirmation_id"], "confirm").status_code == 404
        assert memory_rows(file) == []


def test_confirm_writes_once_and_replays_without_a_second_row(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        saved = decide(client, chat, proposal["confirmation_id"], "confirm")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert saved.json()["memory"]["content"] == "I prefer tea with mint"
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]
        assert client.get(PROPOSAL.format(chat=chat)).json() == {"proposal": None}

        replay = decide(client, chat, proposal["confirmation_id"], "confirm")
        assert replay.status_code == 200, replay.text
        assert replay.json()["status"] == "saved" and replay.json()["idempotent"] is True
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]

        missing = decide(client, chat, "unknown-proposal", "confirm")
        assert missing.status_code == 409
        assert missing.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]


def test_decline_writes_nothing_and_the_spoken_path_later_reports_it_gone(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal, headers = arm_for(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        declined = decide(client, chat, proposal["confirmation_id"], "decline")
        assert declined.status_code == 200, declined.text
        assert declined.json() == {"decided": "declined"}
        assert memory_rows(file) == []
        assert client.get(PROPOSAL.format(chat=chat)).json() == {"proposal": None}

        spoken = client.post(SPOKEN_CONFIRM, headers=headers, json={"token": proposal["token"], "decision": "save"})
        assert spoken.status_code == 409
        assert spoken.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert memory_rows(file) == []

        replay = decide(client, chat, proposal["confirmation_id"], "decline")
        assert replay.status_code == 200 and replay.json() == {"decided": "declined"}
        assert memory_rows(file) == []


def test_a_superseded_proposal_is_stale_and_never_writes(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        older = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        newer = arm(client, file, chat, owner, "I live in Benghazi", "fact-2")
        assert client.get(PROPOSAL.format(chat=chat)).json()["proposal"]["confirmation_id"] == newer["confirmation_id"]

        for decision in ("confirm", "decline"):
            stale = decide(client, chat, older["confirmation_id"], decision)
            assert stale.status_code == 409
            assert stale.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
        assert memory_rows(file) == []
        assert client.get(PROPOSAL.format(chat=chat)).json()["proposal"]["confirmation_id"] == newer["confirmation_id"]


def test_an_expired_proposal_is_hidden_and_cannot_be_confirmed(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        expire_proposal(file, proposal["confirmation_id"], settings)

        assert client.get(PROPOSAL.format(chat=chat)).json() == {"proposal": None}
        refused = decide(client, chat, proposal["confirmation_id"], "confirm")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
        assert memory_rows(file) == []


def test_confirm_replaces_a_visible_fact_and_replays(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        old_id = create_global(client, chat, "My name is Sam", "old-name")
        proposal = arm(client, file, chat, owner, "My name is Alex", "replace-1")

        armed = client.get(PROPOSAL.format(chat=chat)).json()["proposal"]
        assert armed["kind"] == "replace"
        assert armed["confirmation_id"] == proposal["confirmation_id"]
        assert "My name is Sam" not in client.get(PROPOSAL.format(chat=chat)).text

        replaced = decide(client, chat, proposal["confirmation_id"], "confirm")
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["status"] == "corrected"
        assert replaced.json()["memory"]["supersedes_id"] == old_id
        records = memory_records(file)
        assert ("My name is Sam", chat, "global", "superseded", 1) in records
        assert len([row for row in records if row[0] == "My name is Alex" and row[3] == "active"]) == 1
        assert client.get(PROPOSAL.format(chat=chat)).json() == {"proposal": None}

        replay = decide(client, chat, proposal["confirmation_id"], "confirm")
        assert replay.status_code == 200, replay.text
        assert replay.json()["status"] == "corrected" and replay.json()["idempotent"] is True
        assert len([row for row in memory_records(file) if row[0] == "My name is Alex" and row[3] == "active"]) == 1
