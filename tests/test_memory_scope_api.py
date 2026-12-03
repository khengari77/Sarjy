"""The memory panel's scope read and the owner-scoped pending proposal (#ux-3)."""

import json
import sqlite3
from contextlib import closing

import pytest
from action_harness import Reply, correct_memory, create_memory
from app.domain.context_operations import sign_proposal, verify_proposal
from app.domain.memory_capture import parse_capture
from app.main import create_app
from app.services.memory_capture import pending_proposal, resolve_proposal
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, ask_mode, configured, memory_rows, set_mode, turn

CARD = "/v1/conversations/{chat}/memory/proposal"
CONFIRM = "/internal/agent/memory/confirm"
PROPOSE = "/internal/agent/tool/memory-propose"


def stamp():
    return "2026-11-27T00:00:00+00:00"


def owner_of(file, conversation_id):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT owner_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0]


def seed_temporary(file, conversation_id, memory_id, content, subject=None):
    with closing(sqlite3.connect(file)) as db, db:
        owner = owner_of(file, conversation_id)
        db.execute(
            "INSERT INTO memories (id,owner_id,content,subject,scope,embedding_model,source_conversation_id,version,"
            "status,created_at,updated_at) VALUES (?,?,?,?,'conversation',?,?,1,'active',?,?)",
            (
                memory_id,
                owner,
                content,
                subject,
                "text-embedding-3-small",
                conversation_id,
                stamp(),
                stamp(),
            ),
        )
        db.commit()


def memory_records(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(
            "SELECT content, source_conversation_id, scope, status, version FROM memories ORDER BY created_at"
        ).fetchall()


def memory_terms_of(file, memory_id):
    with closing(sqlite3.connect(file)) as db:
        return {row[0] for row in db.execute("SELECT term FROM memory_terms WHERE memory_id=?", (memory_id,))}


def memory_embedding(file, memory_id):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT embedding FROM memories WHERE id=?", (memory_id,)).fetchone()[0]


class FailingEmbedder(FakeEmbedder):
    async def embed(self, db, text):
        raise RuntimeError("embeddings unavailable")


def end_sessions(file, conversation_id):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE voice_sessions SET status='ended' WHERE conversation_id=?", (conversation_id,))
        db.commit()


def arm_for(client, file, chat, owner, text, request_id):
    headers = add_turn_session(file, chat, owner, identifier=f"session-{request_id}")
    with ask_mode(file):  # auto mode never arms a turn-start proposal (act, show, undo)
        body = turn(client, headers, text, request_id).json()
    proposal = body["memory_proposal"]
    assert proposal is not None, body
    return proposal, headers


def arm(client, file, chat, owner, text, request_id):
    proposal, _ = arm_for(client, file, chat, owner, text, request_id)
    return proposal


def _as_owner(client, chat, operation):
    """Run a memory-capture service call as the chat's owner, behind the browser card's own checks.

    The old dash-spelled proposal routes were removed (3 Dec); the browser uses the card routes, and the spoken path
    calls these same services. The card route answers first, so ownership (404) and a missing capture secret (503)
    are still enforced by the live route before the service is reached.
    """
    import asyncio

    from app.services.memory import MemoryService
    from app.services.memory_capture import MemoryCaptureError
    from app.services.memory_mode import load_effective_memory_mode
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    card = client.get(CARD.format(chat=chat))
    if card.status_code != 200:
        return Reply(card.status_code, card.json())
    config = client.app.state.settings
    secret = config.context_proposal_secret or config.agent_service_secret

    async def run():
        engine = create_async_engine(config.database_url)
        try:
            async with AsyncSession(engine, expire_on_commit=False) as db:
                owner = await db.scalar(text("SELECT owner_id FROM conversations WHERE id=:id"), {"id": chat})
                mode = await load_effective_memory_mode(db, chat)
                return await operation(db, MemoryService(db, client.app.state.embedder), owner, secret, mode)
        finally:
            await engine.dispose()

    try:
        return Reply(200, jsonable_encoder(asyncio.run(run())))
    except MemoryCaptureError as exc:
        return Reply(exc.status, {"detail": {"code": exc.code, **exc.details}})
    except ValueError as exc:
        return Reply(429 if str(exc) == "DAILY_BUDGET_EXHAUSTED" else 422, {"detail": {"code": str(exc)}})


def pending_of(client, chat):
    """The armed proposal with the fact it would replace (``pending_proposal``), or ``{"pending": None}``."""

    async def read(db, _service, owner, secret, _mode):
        pending = await pending_proposal(db, owner_id=owner, conversation_id=chat, secret=secret)
        if pending is None:
            return {"pending": None}
        keys = ("id", "fact", "expires_at", "replaces")
        return {"pending": {key: pending[key] for key in keys}}

    return _as_owner(client, chat, read)


def decide(client, chat, proposal_id, decision, *, target_id=None, target_version=None):
    """Save, decline or replace one proposal through ``resolve_proposal`` (the card and spoken paths both use it)."""

    async def resolve(db, service, owner, secret, mode):
        return await resolve_proposal(
            db,
            service,
            owner_id=owner,
            conversation_id=chat,
            proposal_id=proposal_id,
            decision=decision,
            secret=secret,
            mode=mode,
            target_id=target_id,
            target_version=target_version,
        )

    return _as_owner(client, chat, resolve)


def spoken_confirm(client, headers, token, decision="save"):
    return client.post(CONFIRM, headers=headers, json={"token": token, "decision": decision})


def create_global(client, chat, content, key):
    response = create_memory(client, chat, content, key)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def propose_tool(client, file, chat, owner, text, request_id):
    headers = add_turn_session(file, chat, owner, identifier=f"session-{request_id}")
    turn_id = turn(client, headers, "hello there", request_id).json()["turn_id"]
    response = client.post(
        PROPOSE,
        headers=headers,
        json={"turn_id": turn_id, "request_id": f"{request_id}-p", "fact": text},
    )
    return response


def expire_proposal(file, confirmation_id, settings):
    with closing(sqlite3.connect(file)) as db, db:
        stored = db.execute(
            "SELECT result FROM memory_write_requests WHERE request_key=?", (confirmation_id,)
        ).fetchone()[0]
        result = json.loads(stored)
        payload = verify_proposal(result["proposal"]["token"], settings.context_proposal_secret)
        payload["exp"] = 1
        result["proposal"]["token"] = sign_proposal(payload, settings.context_proposal_secret)
        db.execute(
            "UPDATE memory_write_requests SET result=? WHERE request_key=?",
            (json.dumps(result), confirmation_id),
        )
        db.commit()


def forge_proposal_text(file, confirmation_id, settings, text):
    """Re-sign an already recorded proposal as ``text`` (a credential never yields one through the app)."""
    capture = parse_capture(text)
    assert capture is not None, text
    with closing(sqlite3.connect(file)) as db, db:
        stored = db.execute(
            "SELECT result FROM memory_write_requests WHERE request_key=?", (confirmation_id,)
        ).fetchone()[0]
        result = json.loads(stored)
        proposal = result["proposal"]
        payload = verify_proposal(proposal["token"], settings.context_proposal_secret)
        payload.update(
            content=capture.text,
            subject=capture.subject,
            value=capture.value,
            explicit=capture.explicit,
            replaces=capture.replaces,
            negated=capture.negated,
        )
        proposal["token"] = sign_proposal(payload, settings.context_proposal_secret)
        proposal["text"] = capture.text
        db.execute(
            "UPDATE memory_write_requests SET result=? WHERE request_key=?",
            (json.dumps(result), confirmation_id),
        )
        db.commit()


def test_list_reports_scope_and_filters_global_temporary_and_conversation(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        sibling = client.post("/v1/conversations").json()["id"]
        created = create_memory(client, chat, "I prefer green tea", "global-1")
        assert created.status_code == 201, created.text
        seed_temporary(file, chat, "temp-chat", "Only this chat's note")
        seed_temporary(file, sibling, "temp-sibling", "Another chat's note")

        # Owner, 3 Dec: a temporary fact shows only in its own chat. A new chat (no conversation yet) lists only
        # permanent facts; a chat lists the permanent facts plus its own temporary ones, never a sibling's.
        listed = client.get("/v1/memories").json()
        assert {item["id"]: item["scope"] for item in listed["items"]} == {created.json()["id"]: "global"}
        assert listed["total"] == 1
        in_chat = client.get("/v1/memories", params={"conversation_id": chat}).json()
        assert {item["id"]: item["scope"] for item in in_chat["items"]} == {
            created.json()["id"]: "global",
            "temp-chat": "conversation",
        }
        assert in_chat["total"] == 2
        global_only = client.get("/v1/memories", params={"scope": "global"}).json()
        assert {item["id"] for item in global_only["items"]} == {created.json()["id"]}
        temporary = client.get("/v1/memories", params={"scope": "conversation"}).json()
        assert temporary["items"] == []

        this_chat = client.get("/v1/memories", params={"scope": "conversation", "conversation_id": chat}).json()
        assert {item["id"] for item in this_chat["items"]} == {"temp-chat"}
        assert this_chat["total"] == 1
        sibling_chat = client.get("/v1/memories", params={"scope": "conversation", "conversation_id": sibling}).json()
        assert {item["id"] for item in sibling_chat["items"]} == {"temp-sibling"}
        assert client.get("/v1/memories", params={"scope": "everything"}).status_code == 422

        with closing(TestClient(client.app)) as other:
            other.post("/v1/demo-session")
            assert other.get("/v1/memories").json()["items"] == []
            assert (
                other.get("/v1/memories", params={"scope": "conversation", "conversation_id": chat}).status_code == 404
            )
            assert (
                other.get("/v1/memories", params={"conversation_id": chat, "scope": "conversation"}).status_code == 404
            )

        assert client.delete(f"/v1/conversations/{chat}").status_code == 204
        gone = client.get("/v1/memories", params={"scope": "conversation", "conversation_id": chat})
        assert gone.status_code == 404
        assert gone.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"


def test_pending_proposal_is_null_then_the_armed_fact_and_owner_scoped(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        assert pending_of(client, chat).json() == {"pending": None}

        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        pending = pending_of(client, chat).json()["pending"]
        assert pending["id"] == proposal["confirmation_id"]
        assert pending["fact"] == "I prefer tea with mint"
        assert pending["expires_at"]
        assert pending["replaces"] is None

        sibling = client.post("/v1/conversations").json()["id"]
        assert pending_of(client, sibling).json() == {"pending": None}

        with closing(TestClient(client.app)) as other:
            other.post("/v1/demo-session")
            assert pending_of(other, chat).status_code == 404
            assert decide(other, chat, proposal["confirmation_id"], "save").status_code == 404
            assert pending_of(other, sibling).status_code == 404
            assert decide(other, sibling, proposal["confirmation_id"], "save").status_code == 404

        end_sessions(file, chat)
        assert client.delete(f"/v1/conversations/{chat}").status_code == 204
        assert pending_of(client, chat).status_code == 404


def test_stale_proposal_id_never_saves_a_newer_fact(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        older = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        newer = arm(client, file, chat, owner, "I live in Benghazi", "fact-2")
        assert pending_of(client, chat).json()["pending"]["id"] == newer["confirmation_id"]

        saved = decide(client, chat, older["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]
        pending = pending_of(client, chat).json()["pending"]
        assert pending["id"] == newer["confirmation_id"]
        assert pending["fact"] == "I live in Benghazi"


def test_decision_requires_the_same_owner_and_chat_proposal(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        sibling = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        with closing(TestClient(client.app)) as other:
            other.post("/v1/demo-session")
            other_chat = other.post("/v1/conversations").json()["id"]
            cross_owner = decide(other, other_chat, proposal["confirmation_id"], "save")
            assert cross_owner.status_code == 404
            assert cross_owner.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
            assert memory_rows(file) == []

        cross_chat = decide(client, sibling, proposal["confirmation_id"], "save")
        assert cross_chat.status_code == 404
        assert cross_chat.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
        assert memory_rows(file) == []

        with closing(TestClient(client.app)) as other:
            other.post("/v1/demo-session")
            assert decide(other, chat, proposal["confirmation_id"], "save").status_code == 404
            assert memory_rows(file) == []


def test_decision_saves_once_replays_and_declines(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        first = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        saved = decide(client, chat, first["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]
        assert pending_of(client, chat).json() == {"pending": None}

        replay = decide(client, chat, first["confirmation_id"], "save")
        assert replay.status_code == 200, replay.text
        assert replay.json()["status"] == "saved" and replay.json()["idempotent"] is True
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]

        second = arm(client, file, chat, owner, "I live in Benghazi", "fact-2")
        declined = decide(client, chat, second["confirmation_id"], "decline")
        assert declined.status_code == 200, declined.text
        assert declined.json()["status"] == "discarded"
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]

        replay_decline = decide(client, chat, second["confirmation_id"], "decline")
        assert replay_decline.status_code == 200, replay_decline.text
        assert replay_decline.json()["status"] == "discarded" and replay_decline.json()["idempotent"] is True
        assert [row[0] for row in memory_rows(file)] == ["I prefer tea with mint"]
        assert decide(client, chat, second["confirmation_id"], "maybe").status_code == 422


def test_a_declined_proposal_cannot_be_saved_by_replay(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")

        assert decide(client, chat, proposal["confirmation_id"], "decline").status_code == 200
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 409
        assert saved.json()["detail"]["code"] == "MEMORY_PROPOSAL_RESOLVED"
        assert memory_rows(file) == []


def test_an_expired_proposal_is_not_pending_and_cannot_be_saved(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        expire_proposal(file, proposal["confirmation_id"], settings)

        assert pending_of(client, chat).json() == {"pending": None}
        refused = decide(client, chat, proposal["confirmation_id"], "save")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "PROPOSAL_EXPIRED"
        assert memory_rows(file) == []


def test_decision_rechecks_the_conversation_memory_mode(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "fact-1")
        assert client.put(f"/v1/conversations/{chat}/memory-mode", json={"mode": "off"}).status_code == 200

        refused = decide(client, chat, proposal["confirmation_id"], "save")
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "MEMORY_OFF"
        assert memory_rows(file) == []

        declined = decide(client, chat, proposal["confirmation_id"], "decline")
        assert declined.status_code == 200 and declined.json()["status"] == "discarded"
        assert memory_rows(file) == []


def test_cross_chat_temporary_contradiction_is_neither_quoted_nor_blocking(tmp_path):
    for label in ("decision", "spoken"):
        folder = tmp_path / label
        folder.mkdir()
        file, settings = configured(folder)
        with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
            owner = client.post("/v1/demo-session").json()["id"]
            chat_a = client.post("/v1/conversations").json()["id"]
            seed_temporary(file, chat_a, "temp-a-name", "My name is Sam", subject="attribute:name")

            chat_b = client.post("/v1/conversations").json()["id"]
            proposal, headers = arm_for(client, file, chat_b, owner, "My name is Alex", label)
            if label == "decision":
                saved = decide(client, chat_b, proposal["confirmation_id"], "save")
            else:
                saved = spoken_confirm(client, headers, proposal["token"], "save")
            assert saved.status_code == 200, saved.text
            assert saved.json()["status"] == "saved"
            assert "My name is Sam" not in saved.text
            assert ("My name is Alex", chat_b, "global", "active", 1) in memory_records(file)
            assert ("My name is Sam", chat_a, "conversation", "active", 1) in memory_records(file)


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_cross_chat_temporary_exact_duplicate_does_not_suppress_a_new_memory(tmp_path, mode):
    for label in ("decision", "spoken"):
        folder = tmp_path / f"{label}-{mode}"
        folder.mkdir()
        file, settings = configured(folder)
        with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
            owner = client.post("/v1/demo-session").json()["id"]
            set_mode(file, owner, mode)
            chat_a = client.post("/v1/conversations").json()["id"]
            seed_temporary(file, chat_a, "temp-a-location", "I live in Benghazi", subject="location")

            chat_b = client.post("/v1/conversations").json()["id"]
            proposal, headers = arm_for(client, file, chat_b, owner, "I live in Benghazi", f"{label}-{mode}")
            if label == "decision":
                saved = decide(client, chat_b, proposal["confirmation_id"], "save")
            else:
                saved = spoken_confirm(client, headers, proposal["token"], "save")
            assert saved.status_code == 200, saved.text
            assert saved.json()["status"] == "saved"
            assert ("I live in Benghazi", chat_b, "global", "active", 1) in memory_records(file)
            assert ("I live in Benghazi", chat_a, "conversation", "active", 1) in memory_records(file)


def test_auto_save_ignores_other_chat_temporary_duplicate_but_honours_global(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        set_mode(file, owner, "auto")
        chat_a = client.post("/v1/conversations").json()["id"]
        seed_temporary(file, chat_a, "temp-a-location", "I live in Benghazi", subject="location")

        chat_b = client.post("/v1/conversations").json()["id"]
        auto_saved = propose_tool(client, file, chat_b, owner, "I live in Benghazi", "auto-b")
        assert auto_saved.status_code == 200, auto_saved.text
        assert auto_saved.json()["status"] == "saved"
        assert ("I live in Benghazi", chat_b, "global", "active", 1) in memory_records(file)

        create_global(client, chat_a, "I live in Tripoli", "global-tripoli")
        chat_c = client.post("/v1/conversations").json()["id"]
        blocked = propose_tool(client, file, chat_c, owner, "I live in Tripoli", "auto-c")
        assert blocked.status_code == 200, blocked.text
        assert blocked.json()["status"] == "rejected"
        assert blocked.json()["error"] == "MEMORY_ALREADY_SAVED"
        assert not [row for row in memory_records(file) if row[0] == "I live in Tripoli" and row[1] == chat_c]


def test_decision_replace_supersedes_a_visible_fact_and_replays(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        old_id = create_global(client, chat, "My name is Sam", "old-name")
        proposal = arm(client, file, chat, owner, "My name is Alex", "replace-1")

        pending = pending_of(client, chat).json()["pending"]
        assert pending["replaces"] == {"id": old_id, "version": 1, "content": "My name is Sam"}

        replaced = decide(client, chat, proposal["confirmation_id"], "replace", target_id=old_id, target_version=1)
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["status"] == "corrected"
        assert replaced.json()["memory"]["supersedes_id"] == old_id
        records = memory_records(file)
        assert ("My name is Sam", chat, "global", "superseded", 1) in records
        assert len([row for row in records if row[0] == "My name is Alex" and row[3] == "active"]) == 1
        assert pending_of(client, chat).json() == {"pending": None}

        replay = decide(client, chat, proposal["confirmation_id"], "replace", target_id=old_id, target_version=1)
        assert replay.status_code == 200, replay.text
        assert replay.json()["status"] == "corrected" and replay.json()["idempotent"] is True
        assert len([row for row in memory_records(file) if row[0] == "My name is Alex" and row[3] == "active"]) == 1


def test_save_on_a_conflicting_proposal_still_requires_clarification(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        create_global(client, chat, "I live in Benghazi", "old-location")
        proposal = arm(client, file, chat, owner, "I live in Tripoli", "conflict-1")

        refused = decide(client, chat, proposal["confirmation_id"], "save")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_CLARIFICATION_REQUIRED"
        records = memory_records(file)
        assert ("I live in Benghazi", chat, "global", "active", 1) in records
        assert not [row for row in records if row[0] == "I live in Tripoli" and row[3] == "active"]


def test_invisible_other_chat_conflict_is_not_offered_as_a_replacement(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        seed_temporary(file, chat_a, "temp-a-name", "My name is Sam", subject="attribute:name")

        chat_b = client.post("/v1/conversations").json()["id"]
        proposal = arm(client, file, chat_b, owner, "My name is Alex", "invisible-1")
        response = pending_of(client, chat_b)
        assert response.json()["pending"]["replaces"] is None
        assert "My name is Sam" not in response.text

        replaced = decide(
            client, chat_b, proposal["confirmation_id"], "replace", target_id="temp-a-name", target_version=1
        )
        assert replaced.status_code == 409
        assert replaced.json()["detail"]["code"] == "MEMORY_PROPOSAL_TARGET_CHANGED"
        assert ("My name is Sam", chat_a, "conversation", "active", 1) in memory_records(file)
        assert not [row for row in memory_records(file) if row[0] == "My name is Alex"]


def test_pending_replaces_a_visible_temporary_fact_in_the_same_chat(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        seed_temporary(file, chat, "temp-name", "My name is Sam", subject="attribute:name")
        arm(client, file, chat, owner, "My name is Alex", "temp-replace")

        pending = pending_of(client, chat).json()["pending"]
        assert pending["replaces"] == {"id": "temp-name", "version": 1, "content": "My name is Sam"}


@pytest.mark.parametrize("route", ["decision", "spoken"])
def test_explicit_save_promotes_a_same_value_temporary_fact(tmp_path, route):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal, headers = arm_for(client, file, chat, owner, "My name is Sam", f"promote-{route}")

        other_chat = client.post("/v1/conversations").json()["id"]
        assert client.get("/v1/memories", params={"scope": "global"}).json()["items"] == []
        before = client.post("/v1/memories/search", json={"conversation_id": other_chat, "query": "Sam"}).json()
        assert before == []

        if route == "decision":
            saved = decide(client, chat, proposal["confirmation_id"], "save")
        else:
            saved = spoken_confirm(client, headers, proposal["token"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert saved.json()["memory"]["id"] == "temp-same"
        assert saved.json()["memory"]["supersedes_id"] is None

        records = memory_records(file)
        assert records == [("My name is Sam", chat, "global", "active", 2)]
        assert client.get("/v1/memories", params={"scope": "global"}).json()["items"][0]["id"] == "temp-same"
        found = client.post("/v1/memories/search", json={"conversation_id": other_chat, "query": "Sam"}).json()
        assert [item["id"] for item in found] == ["temp-same"]


def test_already_saved_permanent_fact_retires_a_temporary_copy(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        create_global(client, chat, "My name is Sam", "global-sam")
        seed_temporary(file, chat, "temp-sam", "My name is Sam", subject="attribute:name")

        proposal = arm(client, file, chat, owner, "My name is Sam", "permanent-duplicate")
        with closing(sqlite3.connect(file)) as db, db:
            turn_id = db.execute("SELECT id FROM turns WHERE conversation_id=? LIMIT 1", (chat,)).fetchone()[0]
            db.execute(
                "UPDATE turns SET snapshot=? WHERE id=?",
                (
                    json.dumps({"model_request": {"memories": [{"id": "temp-sam", "content": "My name is Sam"}]}}),
                    turn_id,
                ),
            )
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "already_saved"
        with closing(sqlite3.connect(file)) as db:
            snapshot = db.execute("SELECT snapshot FROM turns WHERE id=?", (turn_id,)).fetchone()[0]
            assert "My name is Sam" not in snapshot

        records = memory_records(file)
        assert ("My name is Sam", chat, "global", "active", 1) in records
        # The permanent fact wins: the temporary duplicate is tombstoned and scrubbed like a delete.
        assert ("", chat, "conversation", "deleted", 1) in records
        assert memory_terms_of(file, "temp-sam") == set()
        active_temporary = client.get(
            "/v1/memories",
            params={"scope": "conversation", "conversation_id": chat, "status": "active"},
        ).json()["items"]
        assert active_temporary == []

        # The quiet retirement must leave the claimed proposal and its replay intact.
        replay = decide(client, chat, proposal["confirmation_id"], "save")
        assert replay.status_code == 200, replay.text
        assert replay.json()["status"] == "already_saved"
        assert replay.json()["memory"]["content"] == "My name is Sam"


def test_decision_rechecks_credential_sensitivity(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "credential-1")
        forge_proposal_text(file, proposal["confirmation_id"], settings, "my password is hunter2")

        pending = pending_of(client, chat).json()["pending"]
        assert pending["fact"] == "my password is hunter2"
        refused = decide(client, chat, proposal["confirmation_id"], "save")
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_SENSITIVE"
        assert memory_rows(file) == []


def test_erasing_the_saved_fact_scrubs_the_pending_proposal(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", "erase-1")
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        memory_id = saved.json()["memory"]["id"]

        assert client.delete(f"/v1/memories/{memory_id}").status_code == 200
        assert pending_of(client, chat).json() == {"pending": None}
        for decision in ("save", "decline"):
            refused = decide(client, chat, proposal["confirmation_id"], decision)
            assert refused.status_code == 404
            assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_NOT_FOUND"
        assert all(row[2] != "active" for row in memory_rows(file))


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_decision_completes_in_ask_and_auto_mode(tmp_path, mode):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, mode)
        proposal = arm(client, file, chat, owner, "I prefer tea with mint", f"mode-{mode}")

        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert ("I prefer tea with mint", chat, "global", "active", 1) in memory_records(file)


def test_ask_mode_saves_a_sensitive_but_noncredential_fact(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        proposal = arm(client, file, chat, owner, "my salary is 5000", "sensitive-1")

        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert ("my salary is 5000", chat, "global", "active", 1) in memory_records(file)


def test_pending_proposal_requires_the_capture_secret(tmp_path):
    _, settings = configured(tmp_path)
    settings = settings.model_copy(update={"context_proposal_secret": "", "agent_service_secret": ""})
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]

        response = pending_of(client, chat)
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "MEMORY_CAPTURE_NOT_CONFIGURED"
        for decision in ("save", "decline", "replace"):
            extra = {"target_id": "unknown", "target_version": 1} if decision == "replace" else {}
            refused = decide(client, chat, "unknown-proposal", decision, **extra)
            assert refused.status_code == 503, refused.text
            assert refused.json()["detail"]["code"] == "MEMORY_CAPTURE_NOT_CONFIGURED"


def test_pending_replaces_uses_the_indexed_lookup_only(tmp_path, monkeypatch):
    from app.services import memory_capture

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        shown = create_global(client, chat, "My name is Sam", "indexed-sam")
        arm(client, file, chat, owner, "My name is Alex", "indexed-alex")

        def legacy_scan(*args, **kwargs):
            raise AssertionError("pending must not run the legacy NULL-subject scan")

        monkeypatch.setattr(memory_capture, "_contradictions", legacy_scan)
        pending = pending_of(client, chat).json()["pending"]
        assert pending["replaces"] == {"id": shown, "version": 1, "content": "My name is Sam"}


def test_replace_target_must_match_the_fact_the_user_was_shown(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        old_id = create_global(client, chat, "My name is Sam", "shown-sam")
        proposal = arm(client, file, chat, owner, "My name is Alex", "stale-target")
        assert pending_of(client, chat).json()["pending"]["replaces"] == {
            "id": old_id,
            "version": 1,
            "content": "My name is Sam",
        }

        corrected = correct_memory(client, old_id, "My name is Samir", expected_version=1, key="correct-shown")
        assert corrected.status_code == 200, corrected.text

        refused = decide(client, chat, proposal["confirmation_id"], "replace", target_id=old_id, target_version=1)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_TARGET_CHANGED"
        records = memory_records(file)
        assert ("My name is Samir", chat, "global", "active", 2) in records
        assert not [row for row in records if row[0] == "My name is Alex"]


def test_replace_with_two_visible_conflicts_fails_closed(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        first = create_global(client, chat, "My name is Sam", "multi-sam")
        create_global(client, chat, "My name is Alex", "multi-alex")
        proposal = arm(client, file, chat, owner, "My name is Omar", "multi-omar")
        assert pending_of(client, chat).json()["pending"]["replaces"] is None
        before = memory_records(file)

        refused = decide(client, chat, proposal["confirmation_id"], "replace", target_id=first, target_version=1)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_MULTIPLE_TARGETS"
        assert memory_records(file) == before


def test_replace_promotes_a_temporary_fact_to_permanent(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat_a, "temp-sam", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat_a, owner, "My name is Alex", "temp-replace-decision")
        assert pending_of(client, chat_a).json()["pending"]["replaces"] == {
            "id": "temp-sam",
            "version": 1,
            "content": "My name is Sam",
        }

        replaced = decide(
            client, chat_a, proposal["confirmation_id"], "replace", target_id="temp-sam", target_version=1
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["memory"]["id"] == "temp-sam"
        assert replaced.json()["memory"]["supersedes_id"] is None
        records = memory_records(file)
        assert records == [("My name is Alex", chat_a, "global", "active", 2)]

        replay = decide(client, chat_a, proposal["confirmation_id"], "replace", target_id="temp-sam", target_version=1)
        assert replay.status_code == 200, replay.text
        assert replay.json()["idempotent"] is True
        assert replay.json()["memory"]["id"] == "temp-sam" and replay.json()["memory"]["version"] == 2
        assert memory_records(file) == records

        visible_a = client.get(
            "/v1/memories",
            params={"scope": "conversation", "conversation_id": chat_a, "status": "active"},
        ).json()["items"]
        assert visible_a == []
        visible_b = client.get("/v1/memories", params={"scope": "conversation", "conversation_id": chat_b}).json()[
            "items"
        ]
        assert visible_b == []
        assert {item["content"] for item in client.get("/v1/memories", params={"scope": "global"}).json()["items"]} == {
            "My name is Alex"
        }
        found = client.post("/v1/memories/search", json={"conversation_id": chat_b, "query": "Alex"}).json()
        assert [item["id"] for item in found] == ["temp-sam"]


def test_replace_promotes_in_place_and_reindexes_corrected_terms(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-location", "I live in Benghazi", subject="location")
        proposal = arm(client, file, chat, owner, "remember that I live in Tripoli", "temp-location-replace")
        assert pending_of(client, chat).json()["pending"]["replaces"] == {
            "id": "temp-location",
            "version": 1,
            "content": "I live in Benghazi",
        }

        replaced = decide(
            client, chat, proposal["confirmation_id"], "replace", target_id="temp-location", target_version=1
        )
        assert replaced.status_code == 200, replaced.text
        assert replaced.json()["memory"]["id"] == "temp-location"
        assert replaced.json()["memory"]["content"] == "I live in Tripoli"
        assert memory_records(file) == [("I live in Tripoli", chat, "global", "active", 2)]
        terms = memory_terms_of(file, "temp-location")
        assert "benghazi" not in terms and "tripoli" in terms


def test_promotion_embedding_failure_still_saves_the_permanent_fact(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FailingEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-embedding-failure")

        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert saved.json()["memory"]["id"] == "temp-same"
        assert memory_records(file) == [("My name is Sam", chat, "global", "active", 2)]
        assert memory_embedding(file, "temp-same") is None


def test_a_promotion_conflict_falls_back_to_a_normal_permanent_row(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    async def conflict(*args, **kwargs):
        raise capture_module.PromotionConflict()

    monkeypatch.setattr(capture_module, "promote_temporary_memory", conflict)
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-conflict-fallback")

        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert saved.json()["memory"]["id"] != "temp-same"
        records = memory_records(file)
        assert ("My name is Sam", chat, "global", "active", 1) in records
        # The fallback retires the temporary row quietly, so only one active fact of the subject remains.
        assert ("", chat, "conversation", "deleted", 1) in records
        assert [row for row in records if row[3] == "active"] == [("My name is Sam", chat, "global", "active", 1)]


def _raise_after(action):
    async def conflict(*args, **kwargs):
        action()
        import app.services.memory_capture as capture_module

        raise capture_module.PromotionConflict()

    return conflict


@pytest.mark.parametrize("status", ["hidden", "deleted"])
def test_a_promotion_conflict_with_a_hidden_or_deleted_row_writes_nothing(tmp_path, monkeypatch, status):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-hidden-race")

        def hide():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET status=? WHERE id='temp-same'", (status,))

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(hide))
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "already_saved"
        assert not [row for row in memory_records(file) if row[2] == "global"]
        assert ("My name is Sam", chat, "conversation", status, 1) in memory_records(file)


def test_a_promotion_conflict_retires_a_concurrent_temporary_replacement(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-new-temp-race")

        def replace():
            seed_temporary(file, chat, "temp-new", "My name is Sam", subject="attribute:name")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(replace))
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        records = memory_records(file)
        assert [row for row in records if row[3] == "active"] == [("My name is Sam", chat, "global", "active", 1)]
        # Both the original row and the concurrent replacement are retired quietly.
        assert len([row for row in records if row[3] == "deleted"]) == 2


def test_a_promotion_race_with_a_deleted_chat_writes_nothing(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    async def conflict(*args, **kwargs):
        raise capture_module.PromotionConflict()

    monkeypatch.setattr(capture_module, "promote_temporary_memory", conflict)
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-race-delete")
        with closing(sqlite3.connect(file)) as db, db:
            db.execute("UPDATE conversations SET deleted_at='2026-11-28T00:00:00+00:00' WHERE id=?", (chat,))

        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 404
        assert not [row for row in memory_records(file) if row[2] == "global"]


def test_legacy_correct_keeps_a_temporary_fact_temporary(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        client.post("/v1/demo-session")
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        seed_temporary(file, chat_a, "temp-legacy", "My name is Sam", subject="attribute:name")

        corrected = correct_memory(client, "temp-legacy", "My name is Samir", expected_version=1, key="legacy-correct")
        assert corrected.status_code == 200, corrected.text
        records = memory_records(file)
        assert ("My name is Sam", chat_a, "conversation", "superseded", 1) in records
        assert ("My name is Samir", chat_a, "conversation", "active", 2) in records

        visible_a = client.get(
            "/v1/memories",
            params={"scope": "conversation", "conversation_id": chat_a, "status": "active"},
        ).json()["items"]
        assert {item["content"] for item in visible_a} == {"My name is Samir"}
        visible_b = client.get("/v1/memories", params={"scope": "conversation", "conversation_id": chat_b}).json()[
            "items"
        ]
        assert visible_b == []
        assert client.get("/v1/memories", params={"scope": "global"}).json()["items"] == []


def test_replace_is_stale_when_the_proposed_fact_already_exists(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        shown = create_global(client, chat, "My name is Sam", "stale-sam")
        create_global(client, chat, "My name is Alex", "stale-alex")
        proposal = arm(client, file, chat, owner, "My name is Alex", "stale-existing")
        assert pending_of(client, chat).json()["pending"]["replaces"] == {
            "id": shown,
            "version": 1,
            "content": "My name is Sam",
        }
        before = memory_records(file)

        refused = decide(client, chat, proposal["confirmation_id"], "replace", target_id=shown, target_version=1)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_STALE"
        assert memory_records(file) == before


@pytest.mark.parametrize("status", ["hidden", "deleted"])
def test_replace_writes_nothing_when_the_target_disappears_after_the_gate(tmp_path, monkeypatch, status):
    from app.services import memory_capture

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        shown = create_global(client, chat, "My name is Sam", f"disappear-sam-{status}")
        proposal = arm(client, file, chat, owner, "My name is Alex", f"disappear-{status}")
        assert pending_of(client, chat).json()["pending"]["replaces"]["id"] == shown
        original = memory_capture._require_replace_target

        async def disappear_after_gate(db, **kwargs):
            target = await original(db, **kwargs)
            await db.execute(
                text("UPDATE memories SET status=:status WHERE id=:id"),
                {"status": status, "id": target.id},
            )
            await db.commit()
            return target

        monkeypatch.setattr(memory_capture, "_require_replace_target", disappear_after_gate)
        before = memory_records(file)
        refused = decide(client, chat, proposal["confirmation_id"], "replace", target_id=shown, target_version=1)
        assert refused.status_code == 409, refused.text
        assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_TARGET_CHANGED"
        after = memory_records(file)
        assert len(after) == len(before)
        assert not [row for row in after if row[0] == "My name is Alex"]
        assert [row for row in after if row[0] == "My name is Sam"][0][3] == status


def test_replace_rejects_a_visible_non_conflict_target(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        create_global(client, chat, "My name is Sam", "non-conflict-sam")
        unrelated = create_global(client, chat, "I live in Benghazi", "non-conflict-location")
        proposal = arm(client, file, chat, owner, "My name is Alex", "non-conflict")
        before = memory_records(file)

        refused = decide(client, chat, proposal["confirmation_id"], "replace", target_id=unrelated, target_version=1)
        assert refused.status_code == 409
        assert refused.json()["detail"]["code"] == "MEMORY_PROPOSAL_TARGET_CHANGED"
        assert memory_records(file) == before


def test_a_promotion_conflict_after_the_row_became_a_different_fact_writes_nothing(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-different-fact")

        def change():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET content='Something else', subject='other' WHERE id='temp-same'")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(change))
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "already_saved"
        records = memory_records(file)
        assert not [row for row in records if row[2] == "global"]
        assert ("Something else", chat, "conversation", "active", 1) in records


def test_a_superseded_promotion_target_creates_the_explicit_permanent_fact(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-superseded")

        def supersede():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET status='superseded' WHERE id='temp-same'")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(supersede))
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "saved"
        assert saved.json()["memory"]["id"] != "temp-same"
        records = memory_records(file)
        assert [row for row in records if row[3] == "active"] == [("My name is Sam", chat, "global", "active", 1)]
        assert ("My name is Sam", chat, "conversation", "superseded", 1) in records


def test_a_superseded_target_with_an_existing_permanent_successor_writes_nothing(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-same", "My name is Sam", subject="attribute:name")
        proposal = arm(client, file, chat, owner, "My name is Sam", "promotion-superseded-successor")
        create_global(client, chat, "My name is Sam", "global-successor")

        def supersede():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET status='superseded' WHERE id='temp-same'")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(supersede))
        saved = decide(client, chat, proposal["confirmation_id"], "save")
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "already_saved"
        records = memory_records(file)
        assert [row for row in records if row[3] == "active"] == [("My name is Sam", chat, "global", "active", 1)]


def test_a_replace_conflict_retires_a_concurrent_temporary_replacement(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-location", "I live in Benghazi", subject="location")
        proposal = arm(client, file, chat, owner, "I live in Tripoli", "replace-conflict-new-temp")

        def replace():
            seed_temporary(file, chat, "temp-new", "I live in Tripoli", subject="location")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(replace))
        replaced = decide(
            client, chat, proposal["confirmation_id"], "replace", target_id="temp-location", target_version=1
        )
        assert replaced.status_code == 200, replaced.text
        records = memory_records(file)
        active = [row for row in records if row[3] == "active"]
        assert len(active) == 1 and active[0][2] == "global" and active[0][0] == "I live in Tripoli"
        assert ("I live in Benghazi", chat, "conversation", "superseded", 1) in records
        assert len([row for row in records if row[3] == "deleted"]) == 1


def test_a_stale_replace_target_is_retried_at_its_current_version(tmp_path, monkeypatch):
    import app.services.memory_capture as capture_module

    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        set_mode(file, owner, "ask")
        seed_temporary(file, chat, "temp-location", "I live in Benghazi", subject="location")
        proposal = arm(client, file, chat, owner, "I live in Tripoli", "replace-stale-race")

        def bump():
            with closing(sqlite3.connect(file)) as db, db:
                db.execute("UPDATE memories SET version=2 WHERE id='temp-location'")

        monkeypatch.setattr(capture_module, "promote_temporary_memory", _raise_after(bump))
        replaced = decide(
            client, chat, proposal["confirmation_id"], "replace", target_id="temp-location", target_version=1
        )
        assert replaced.status_code == 200, replaced.text
        records = memory_records(file)
        active = [row for row in records if row[3] == "active"]
        assert len(active) == 1 and active[0][2] == "global" and active[0][0] == "I live in Tripoli"
        assert ("I live in Benghazi", chat, "conversation", "superseded", 2) in records
