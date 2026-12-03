import json
import sqlite3
from contextlib import closing

import pytest
from action_harness import dispatch
from app.config import Settings
from app.domain.context_operations import (
    BUDGET_PATTERN,
    MemoryCandidate,
    restore_diff,
    select_candidates,
    sign_proposal,
    verify_proposal,
)
from app.main import create_app as real_create_app
from app.services.memory_terms import terms_of
from fastapi.testclient import TestClient


class FakeEmbedder:
    async def embed(self, db, text):
        return (1.0,) + (0.0,) * 1535


def create_app(settings):
    return real_create_app(settings, embedding_adapter=FakeEmbedder())


def candidate(record_id, content, kind="memory"):
    return MemoryCandidate(id=record_id, content=content, kind=kind)


def test_budget_content_is_ambiguous_without_explicit_budget_scope():
    selection = select_candidates(
        (
            candidate("trip", "Trip to Tripoli from 1 to 5 May"),
            candidate("hotel", "Hotel in Rome, 3 nights"),
            candidate("budget", "Budget 500 USD for the trip"),
            candidate("passport", "Passport number X123"),
        ),
        keep=("passport",),
    )
    assert selection.excluded_ids == frozenset({"trip", "hotel"})
    assert selection.kept_ids == frozenset({"budget", "passport"})
    reasons = {record.id: record.reason for record in selection.preserved}
    assert reasons["budget"] == "budget requires clarification"
    assert reasons["passport"] == "explicit keep id"
    assert {record.id for record in selection.ambiguous} == {"budget"}
    assert selection.requires_clarification is True


def test_budget_exclusion_requires_exact_id_or_full_content():
    budget = candidate("m-budget", "Budget 500 USD for the trip")
    assert select_candidates((budget,), exclude=("trip",)).excluded_ids == frozenset()
    assert select_candidates((budget,), exclude=("budget",)).excluded_ids == frozenset()
    assert select_candidates((budget,), exclude=("m-budget",)).excluded_ids == frozenset({"m-budget"})
    normalized = select_candidates((budget,), exclude=("  budget   500 USD for the trip ",))
    assert normalized.excluded_ids == frozenset({"m-budget"})
    assert select_candidates((budget,), exclude=("trip",)).requires_clarification is True


def test_budget_query_without_explicit_authority_is_ambiguous():
    records = (candidate("budget", "Budget 500 USD for the trip"),)
    unscoped = select_candidates(records)
    assert unscoped.excluded_ids == frozenset()
    assert unscoped.kept_ids == frozenset({"budget"})
    assert {record.id for record in unscoped.ambiguous} == {"budget"}
    assert unscoped.requires_clarification is True

    excluded = select_candidates(records, exclude=("budget",))
    assert excluded.excluded_ids == frozenset({"budget"})
    assert excluded.ambiguous == ()
    assert excluded.requires_clarification is False

    kept = select_candidates(records, keep=("budget",), exclude=("budget",))
    assert kept.excluded_ids == frozenset()
    assert kept.kept_ids == frozenset({"budget"})
    assert kept.requires_clarification is False


def test_budget_detection_covers_english_and_arabic():
    for text in ("Budget 500 USD", "cost is $20", "ميزانية الرحلة", "تكلفة الفندق"):
        assert BUDGET_PATTERN.search(text)


def test_diffs_are_deterministic_and_sorted():
    assert restore_diff(frozenset({"b", "a"}), frozenset({"c"}), 3, 4)["added"] == ["a", "b"]


def test_signed_proposal_round_trips_and_rejects_tampering():
    payload = {"owner_id": "owner", "conversation_id": "chat", "revision": 3, "excluded_ids": ["a"]}
    token = sign_proposal(payload, "secret")
    assert verify_proposal(token, "secret") == payload
    body, signature = token.rsplit(".", 1)
    tampered = f"{body[:-1]}A.{signature}"
    with pytest.raises(ValueError, match="PROPOSAL_INVALID"):
        verify_proposal(tampered, "secret")
    with pytest.raises(ValueError, match="PROPOSAL_INVALID"):
        verify_proposal(token, "wrong-secret")


def configured(tmp_path):
    file = tmp_path / "context.db"
    return file, Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
    )


def seed(
    file,
    chat,
    rows=(
        ("trip", "Trip to Tripoli from 1 to 5 May"),
        ("hotel", "Hotel in Rome, 3 nights"),
        ("budget", "Budget 500 USD for the trip"),
    ),
):
    with closing(sqlite3.connect(file)) as db, db:
        owner_id = db.execute("SELECT owner_id FROM conversations WHERE id=?", (chat,)).fetchone()[0]
        for record_id, content in rows:
            db.execute(
                "INSERT INTO memories (id,owner_id,content,embedding_model,source_conversation_id,version,status,created_at,updated_at) "
                "VALUES (?, (SELECT owner_id FROM conversations WHERE id=?), ?, 'text-embedding-3-small', ?, 1, 'active', "
                "'2026-11-12T00:00:00+00:00', '2026-11-12T00:00:00+00:00')",
                (record_id, chat, content, chat),
            )
            for term in terms_of(content):
                db.execute(
                    "INSERT INTO memory_terms (memory_id, owner_id, term) VALUES (?, ?, ?)",
                    (record_id, owner_id, term),
                )
        db.execute("UPDATE memories SET embedding=?", (json.dumps([1.0] + [0.0] * 1535),))
        db.commit()


def counts(file):
    with closing(sqlite3.connect(file)) as db, db:
        revision = db.execute("SELECT revision FROM conversations").fetchone()[0]
        exclusions = db.execute("SELECT count(*) FROM context_exclusions").fetchone()[0]
        active = db.execute("SELECT count(*) FROM context_exclusions WHERE active=1").fetchone()[0]
        operations = db.execute("SELECT count(*) FROM context_operations").fetchone()[0]
    return revision, exclusions, active, operations


def test_registered_semantic_actions_find_nonlexical_match_and_replay(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        seed(file, chat)
        action = {"kind": "SearchMemory", "query": "vacation"}
        response = dispatch(client, chat, action, request="semantic")
        assert response.status_code == 200, response.text
        assert {row["id"] for row in response.json()["result"]["matches"]} == {"trip", "hotel", "budget"}
        assert dispatch(client, chat, action, request="semantic").json() == response.json()
        assert counts(file)[:3] == (0, 0, 0)


def test_unrelated_terms_do_not_authorize_budget_changes():
    records = (candidate("budget", "Budget 500 USD for the trip"),)
    excluded = select_candidates(records, exclude=("trip",))
    assert excluded.excluded_ids == frozenset()
    assert {record.id for record in excluded.ambiguous} == {"budget"}
    assert excluded.requires_clarification is True

    kept = select_candidates(records, keep=("trip",))
    assert {record.id for record in kept.ambiguous} == {"budget"}
    assert kept.requires_clarification is True
