"""Consent-first voice memory exclusion: lookup, proposal, confirm and Undo."""

import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

from action_harness import say as worker_say
from app.config import Settings
from app.domain.commands import (
    memory_restore_requested,
    parse_exclusion_confirmation,
)
from app.infrastructure.database import Conversation
from app.main import create_app
from app.services.memory_terms import terms_of
from app.services.memory_visibility import HIDE_OPERATION
from app.services.voice_exclusions import UNDO_SCAN_LIMIT, hide_target
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

SECRET = "test-proposal-secret"


def configured(tmp_path, name="voice-memory"):
    file = tmp_path / f"{name}.db"
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret=SECRET,
        _env_file=None,
    )
    return file, settings


def preview_hide(file, chat, target, request_id, *, scope="topic"):
    """The model tool's preview path, without the removed voice forget grammar."""

    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{file}")
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                owner = await db.scalar(select(Conversation.owner_id).where(Conversation.id == chat))
                return await hide_target(
                    db,
                    owner_id=owner,
                    conversation_id=chat,
                    target=target,
                    request_id=request_id,
                    secret=SECRET,
                    scope=scope,
                )
        finally:
            await engine.dispose()

    return asyncio.run(run())


def new_chat(client):
    client.post("/v1/demo-session")
    return client.post("/v1/conversations").json()["id"]


def voice(client, conversation, text, *, request, revision=0):
    del revision  # the worker path reads the revision from the stored turn
    return worker_say(client, conversation, text, request=request)


def seed(file, conversation_id, rows, owner_id=None, scope="global", status="active"):
    with closing(sqlite3.connect(file)) as db, db:
        owner = (
            owner_id or db.execute("SELECT owner_id FROM conversations WHERE id=?", (conversation_id,)).fetchone()[0]
        )
        for record_id, content in rows:
            db.execute(
                "INSERT INTO memories (id,owner_id,content,scope,embedding_model,source_conversation_id,version,status,"
                "created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,'2026-11-12T00:00:00+00:00',"
                "'2026-11-12T00:00:00+00:00')",
                (record_id, owner, content, scope, "text-embedding-3-small", conversation_id, status),
            )
            for term in terms_of(content):
                db.execute(
                    "INSERT INTO memory_terms (memory_id, owner_id, term) VALUES (?, ?, ?)",
                    (record_id, owner, term),
                )
        db.commit()


def seed_operation(
    file,
    *,
    operation_id,
    owner_id,
    conversation_id,
    command_type,
    created_at,
    payload=None,
    outcome="applied",
    revision_after=None,
):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO context_operations (id,owner_id,conversation_id,command_type,payload,revision_before,"
            "revision_after,idempotency_key,outcome,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                operation_id,
                owner_id,
                conversation_id,
                command_type,
                json.dumps(payload or {}),
                0,
                revision_after,
                f"idem-{operation_id}",
                outcome,
                created_at,
            ),
        )
        db.commit()


def seed_exclusion(file, *, exclusion_id, owner_id, conversation_id, memory_id, operation_id):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO context_exclusions (id,owner_id,conversation_id,memory_id,operation_id,scope,active,"
            "created_at) VALUES (?,?,?,?,?,'conversation',1,'2026-11-12T00:00:00+00:00')",
            (exclusion_id, owner_id, conversation_id, memory_id, operation_id),
        )
        db.commit()


def memory_status(file, memory_id):
    with closing(sqlite3.connect(file)) as db, db:
        return db.execute("SELECT status FROM memories WHERE id=?", (memory_id,)).fetchone()[0]


def exclusion_active(file, operation_id):
    with closing(sqlite3.connect(file)) as db, db:
        return bool(
            db.execute("SELECT active FROM context_exclusions WHERE operation_id=?", (operation_id,)).fetchone()[0]
        )


def seed_owner(file, owner_id):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT INTO identities (id,token_hash,expires_at) VALUES (?,?,?)",
            (owner_id, f"hash-{owner_id}", (datetime.now(UTC) + timedelta(days=1)).isoformat()),
        )
        db.commit()


def counts(file):
    with closing(sqlite3.connect(file)) as db, db:
        revision = db.execute("SELECT revision FROM conversations").fetchone()[0]
        exclusions = db.execute("SELECT count(*) FROM context_exclusions").fetchone()[0]
        active = db.execute("SELECT count(*) FROM context_exclusions WHERE active=1").fetchone()[0]
        operations = db.execute("SELECT count(*) FROM context_operations").fetchone()[0]
    return revision, exclusions, active, operations


def latest_proposal(file, command_type="exclude_proposal"):
    with closing(sqlite3.connect(file)) as db, db:
        row = db.execute(
            "SELECT payload,outcome FROM context_operations WHERE command_type=? ORDER BY created_at DESC LIMIT 1",
            (command_type,),
        ).fetchone()
    if row is None:
        return None, None
    return json.loads(row[0]), row[1]


def test_restore_and_confirmation_phrasings():
    assert memory_restore_requested("Restore excluded memories.") is True
    assert memory_restore_requested("Bring back the memories I excluded.") is True
    assert parse_exclusion_confirmation("Yes, please!") is True
    assert parse_exclusion_confirmation("No thanks.") is False
    assert parse_exclusion_confirmation("Don't.") is False
    assert parse_exclusion_confirmation("yes but keep the budget") is None


def test_zero_matches_is_honest_and_many_matches_preview_one_count_then_hide(tmp_path):
    file, settings = configured(tmp_path, "zero")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("city", "I live in Tripoli")])
        result = preview_hide(file, chat, "my name", "missing")
        assert result.kind.value == "unchanged"
        assert result.detail == "MEMORY_TARGET_NOT_FOUND"
        assert result.spoken == "I couldn't find anything about my name; nothing was changed."
        assert counts(file) == (0, 0, 0, 0)

    file, settings = configured(tmp_path, "many")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name-a", "My name is A"), ("name-b", "My name is B")])
        result = preview_hide(file, chat, "my name", "many")
        assert result.kind.value == "needs_confirmation"
        assert result.detail == "MEMORY_HIDE_PROPOSED"
        assert result.spoken == "I found 2 memories about my name. Hide all of them?"
        assert counts(file) == (0, 0, 0, 1), "the preview only records one pending operation"
        assert memory_status(file, "name-a") == "active"
        assert memory_status(file, "name-b") == "active"

        applied = voice(client, chat, "Yes.", request="many-yes").json()["result"]
        assert applied["kind"] == "executed"
        assert applied["detail"] == "MEMORY_HIDDEN"
        assert applied["spoken"] == "Hidden 2 memories about my name. Say undo to bring them back."
        assert memory_status(file, "name-a") == memory_status(file, "name-b") == "hidden"
        assert counts(file) == (0, 0, 0, 1), "confirming the same operation row does not add another"


def test_global_phrasings_preview_and_other_destructive_phrasings_still_refuse_honestly(tmp_path):
    file, settings = configured(tmp_path, "refusals")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name", "My name is Khengari")])

        # Topic forget comes from the model tool; the old wording grammar no longer parses it.
        global_result = preview_hide(file, chat, "my name", "global")
        assert global_result.kind.value == "needs_confirmation"
        assert global_result.detail == "MEMORY_HIDE_PROPOSED"
        assert global_result.spoken == "I found 1 memory about my name. Hide it?"
        assert counts(file) == (0, 0, 0, 1)

        compound = voice(client, chat, "Forget the Paris trip but keep the budget.", request="compound").json()[
            "result"
        ]
        assert compound["kind"] == "unsupported"
        assert compound["detail"] == "MEMORY_MUTATION_UNSUPPORTED"

        deleted = voice(client, chat, "Delete the memory of the Paris trip.", request="delete").json()["result"]
        assert deleted["kind"] == "unsupported"
        assert deleted["detail"] == "MEMORY_MUTATION_UNSUPPORTED"

        nothing = voice(client, chat, "Restore excluded memories.", request="restore").json()["result"]
        assert nothing["kind"] == "unchanged"
        assert nothing["detail"] == "NO_EXCLUDED_MEMORIES"
        assert counts(file) == (0, 0, 0, 1)


def test_undo_last_hide_from_one_conversation_never_restores_or_quotes_another_chats_temporary_memory(tmp_path):
    file, settings = configured(tmp_path, "paired-undo")
    with TestClient(create_app(settings)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        seed(file, chat_a, [("global-fact", "My favourite colour is blue")], scope="global", status="hidden")
        seed(file, chat_a, [("temp-a", "A-only secret")], scope="conversation", status="hidden")
        seed(file, chat_b, [("temp-b", "B-only note")], scope="conversation", status="hidden")
        # A's temporary memory was hidden most recently; B must step over it.
        seed_operation(
            file,
            operation_id="hide-temp-a",
            owner_id=owner,
            conversation_id=chat_a,
            command_type=HIDE_OPERATION,
            payload={"memory_id": "temp-a"},
            created_at="2026-11-12T00:00:03+00:00",
        )
        seed_operation(
            file,
            operation_id="hide-temp-b",
            owner_id=owner,
            conversation_id=chat_b,
            command_type=HIDE_OPERATION,
            payload={"memory_id": "temp-b"},
            created_at="2026-11-12T00:00:02+00:00",
        )
        seed_operation(
            file,
            operation_id="hide-global",
            owner_id=owner,
            conversation_id=chat_a,
            command_type=HIDE_OPERATION,
            payload={"memory_id": "global-fact"},
            created_at="2026-11-12T00:00:01+00:00",
        )

        first = voice(client, chat_b, "Undo", request="undo-b-1").json()["result"]
        assert first["detail"] == "MEMORY_UNHIDDEN"
        assert "B-only note" in first["spoken"]
        assert "A-only secret" not in first["spoken"]
        assert memory_status(file, "temp-b") == "active"
        assert memory_status(file, "temp-a") == "hidden"
        assert memory_status(file, "global-fact") == "hidden"

        second = voice(client, chat_b, "Undo", request="undo-b-2").json()["result"]
        assert second["detail"] == "MEMORY_UNHIDDEN"
        assert "My favourite colour is blue" in second["spoken"]
        assert memory_status(file, "global-fact") == "active"
        assert memory_status(file, "temp-a") == "hidden"

        third = voice(client, chat_b, "Undo", request="undo-b-3").json()["result"]
        assert third["detail"] == "NO_HIDDEN_MEMORY"
        assert "A-only secret" not in json.dumps(third)
        assert memory_status(file, "temp-a") == "hidden"


def test_restore_from_one_conversation_never_speaks_or_restores_another_chats_temporary_memory(tmp_path):
    file, settings = configured(tmp_path, "paired-restore")
    with TestClient(create_app(settings)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        seed(file, chat_a, [("temp-a", "A-only secret")], scope="conversation")
        seed(file, chat_b, [("temp-b", "B-only note")], scope="conversation")
        # The most recent B exclusion points at A's temporary memory; the real B one is older.
        seed_operation(
            file,
            operation_id="op-exclude-a",
            owner_id=owner,
            conversation_id=chat_b,
            command_type="exclude",
            created_at="2026-11-12T00:00:02+00:00",
            revision_after=0,
        )
        seed_operation(
            file,
            operation_id="op-exclude-b",
            owner_id=owner,
            conversation_id=chat_b,
            command_type="exclude",
            created_at="2026-11-12T00:00:01+00:00",
            revision_after=0,
        )
        seed_exclusion(
            file,
            exclusion_id="ex-temp-a",
            owner_id=owner,
            conversation_id=chat_b,
            memory_id="temp-a",
            operation_id="op-exclude-a",
        )
        seed_exclusion(
            file,
            exclusion_id="ex-temp-b",
            owner_id=owner,
            conversation_id=chat_b,
            memory_id="temp-b",
            operation_id="op-exclude-b",
        )

        question = voice(client, chat_b, "Restore excluded memories.", request="restore-b").json()["result"]
        assert question["detail"] == "MEMORY_RESTORE_PROPOSED"
        assert "B-only note" in question["spoken"]
        assert "A-only secret" not in question["spoken"]
        assert "0 memories" not in question["spoken"]

        restored = voice(client, chat_b, "Yes.", request="restore-b-confirm").json()["result"]
        assert restored["detail"] == "MEMORY_RESTORED"
        assert exclusion_active(file, "op-exclude-a") is True
        assert exclusion_active(file, "op-exclude-b") is False
        assert memory_status(file, "temp-a") == "active"


def test_undo_last_hide_steps_over_more_foreign_temporary_hides_than_one_scan_page(tmp_path):
    file, settings = configured(tmp_path, "deep-undo")
    with TestClient(create_app(settings)) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat_a = client.post("/v1/conversations").json()["id"]
        chat_b = client.post("/v1/conversations").json()["id"]
        seed(file, chat_b, [("old-global", "My favourite colour is blue")], scope="global", status="hidden")
        seed_operation(
            file,
            operation_id="hide-old-global",
            owner_id=owner,
            conversation_id=chat_b,
            command_type=HIDE_OPERATION,
            payload={"memory_id": "old-global"},
            created_at="2026-11-12T00:00:00+00:00",
        )
        for index in range(UNDO_SCAN_LIMIT + 2):
            seed(file, chat_a, [(f"temp-a-{index}", f"A-only {index}")], scope="conversation", status="hidden")
            seed_operation(
                file,
                operation_id=f"hide-temp-a-{index}",
                owner_id=owner,
                conversation_id=chat_a,
                command_type=HIDE_OPERATION,
                payload={"memory_id": f"temp-a-{index}"},
                created_at=f"2026-11-12T00:01:{index:02d}+00:00",
            )

        undone = voice(client, chat_b, "Undo", request="undo-deep").json()["result"]
        assert undone["detail"] == "MEMORY_UNHIDDEN"
        assert "My favourite colour is blue" in undone["spoken"]
        assert memory_status(file, "old-global") == "active"
        assert memory_status(file, "temp-a-0") == "hidden"


# The voice forget proposal is gone (the model's tool hides instead); the restore proposal still uses the same pending
# yes/no machinery, so these cover replay, decline, expiry and disarming through it.


def exclude_seeded(file, chat, memory_id, *, operation_id, created_at):
    """An applied exclusion of one memory in this chat, as the removed forget flow used to leave behind."""
    with closing(sqlite3.connect(file)) as db, db:
        owner = db.execute("SELECT owner_id FROM conversations WHERE id=?", (chat,)).fetchone()[0]
    seed_operation(
        file,
        operation_id=operation_id,
        owner_id=owner,
        conversation_id=chat,
        command_type="exclude",
        created_at=created_at,
        revision_after=0,
    )
    seed_exclusion(
        file,
        exclusion_id=f"ex-{operation_id}",
        owner_id=owner,
        conversation_id=chat,
        memory_id=memory_id,
        operation_id=operation_id,
    )


def test_restore_targets_only_the_latest_conversation_scoped_exclusion(tmp_path):
    file, settings = configured(tmp_path, "latest")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name", "My name is Khengari"), ("city", "My city is Tripoli")])
        exclude_seeded(file, chat, "name", operation_id="op-name", created_at="2026-11-12T00:00:01+00:00")
        exclude_seeded(file, chat, "city", operation_id="op-city", created_at="2026-11-12T00:00:02+00:00")

        question = voice(client, chat, "Restore excluded memories.", request="p-restore").json()["result"]
        assert question["spoken"] == "Restore 'My city is Tripoli' to this conversation? Say yes to restore, or no."

        restored = voice(client, chat, "Yes.", request="c-restore").json()["result"]
        assert restored["detail"] == "MEMORY_RESTORED"
        assert exclusion_active(file, "op-city") is False
        assert exclusion_active(file, "op-name") is True


def test_no_discards_the_restore_question_and_a_late_yes_changes_nothing(tmp_path):
    file, settings = configured(tmp_path, "decline")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name", "My name is Khengari")])
        exclude_seeded(file, chat, "name", operation_id="op-name", created_at="2026-11-12T00:00:01+00:00")
        voice(client, chat, "Restore excluded memories.", request="proposal-1")

        declined = voice(client, chat, "No thanks.", request="decline-1").json()["result"]
        assert declined["kind"] == "unchanged"
        assert declined["detail"] == "MEMORY_CHANGE_DECLINED"
        assert declined["spoken"] == "Okay, I won't change anything."

        replay = voice(client, chat, "No thanks.", request="decline-1")
        assert replay.json()["result"] == declined

        assert voice(client, chat, "Yes.", request="late-yes").json() == {"handled": False}
        assert exclusion_active(file, "op-name") is True


def test_an_expired_restore_question_is_refused_without_applying(tmp_path, monkeypatch):
    import app.services.voice_exclusions as voice_exclusions

    monkeypatch.setattr(voice_exclusions, "TTL_SECONDS", -1)
    file, settings = configured(tmp_path, "expired")
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name", "My name is Khengari")])
        exclude_seeded(file, chat, "name", operation_id="op-name", created_at="2026-11-12T00:00:01+00:00")
        proposed = voice(client, chat, "Restore excluded memories.", request="proposal-1").json()["result"]
        assert proposed["kind"] == "needs_confirmation"

        result = voice(client, chat, "Yes.", request="confirm-1").json()["result"]
        assert result["kind"] == "unchanged"
        assert result["detail"] == "PROPOSAL_EXPIRED"
        assert result["spoken"] == "That request expired. Nothing was changed."
        assert exclusion_active(file, "op-name") is True


def test_an_unrelated_turn_or_a_refused_request_disarms_the_pending_question(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        chat = new_chat(client)
        seed(file, chat, [("name", "My name is Khengari")])
        exclude_seeded(file, chat, "name", operation_id="op-name", created_at="2026-11-12T00:00:01+00:00")

        voice(client, chat, "Restore excluded memories.", request="p1")
        assert voice(client, chat, "What is the weather like today?", request="u1").json() == {"handled": False}
        assert voice(client, chat, "Yes.", request="y1").json() == {"handled": False}
        _, outcome = latest_proposal(file, "restore_proposal")
        assert outcome == "superseded"

        voice(client, chat, "Restore excluded memories.", request="p2")
        refused = voice(client, chat, "Forget the Paris trip but keep the budget.", request="compound").json()
        assert refused["result"]["detail"] == "MEMORY_MUTATION_UNSUPPORTED"
        assert voice(client, chat, "Yes.", request="y2").json() == {"handled": False}
        assert exclusion_active(file, "op-name") is True
