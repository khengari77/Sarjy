"""App changes that a live call's next prompt depends on send a sarjy.context notice into that call (#264)."""

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest
from app.config import Settings
from app.main import create_app
from app.services import context_notice
from app.services.context_notice import changes_context
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session


@pytest.mark.parametrize(
    ("method", "path", "status", "expected"),
    [
        ("POST", "/v1/memories/m1/hide", 200, True),
        ("DELETE", "/v1/memories/m1", 204, True),
        ("POST", "/v1/changes/c1/undo", 200, True),
        ("POST", "/v1/conversations/c/memory-mode", 200, True),
        ("POST", "/v1/settings/actions", 200, True),
        ("POST", "/v1/actions", 200, True),
        ("POST", "/v1/memories/search", 200, False),
        ("POST", "/v1/wordle/guesses/check", 200, False),
        ("POST", "/v1/wordle/guesses", 200, True),
        ("GET", "/v1/memories/m1", 200, False),
        ("POST", "/v1/memories/m1/hide", 409, False),
        ("POST", "/v1/voice/sessions", 200, False),
        ("POST", "/v1/auth/sign-in", 200, False),
    ],
)
def test_which_requests_change_a_prompt(method, path, status, expected):
    assert changes_context(method, path, status) is expected


def settings(tmp_path, **extra):
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'notice.db'}",
        agent_service_secret="test-service-secret",
        context_proposal_secret="proposal-secret",
        _env_file=None,
        **extra,
    ), tmp_path / "notice.db"


def end_session(file, identifier):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE voice_sessions SET status='ended' WHERE id=?", (identifier,))


def expire_session(file, identifier):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "UPDATE voice_sessions SET expires_at=? WHERE id=?",
            ((datetime.now(UTC) - timedelta(minutes=1)).isoformat(), identifier),
        )


@pytest.fixture
def sent(monkeypatch):
    rooms: list[list[str]] = []

    async def record(found, factory):
        rooms.append(sorted(found))

    monkeypatch.setattr(context_notice, "send_notices", record)
    monkeypatch.setattr("app.main.send_notices", record)
    return rooms


def test_a_memory_saved_in_the_app_notifies_only_the_owners_live_call(tmp_path, sent):
    config, file = settings(tmp_path, livekit_url="wss://lk", livekit_api_key="k", livekit_api_secret="s")
    with TestClient(create_app(config, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        add_turn_session(file, chat, owner, "live")
        add_turn_session(file, chat, owner, "ended")
        end_session(file, "ended")
        add_turn_session(file, chat, "someone-else", "other")
        saved = client.post(
            f"/v1/conversations/{chat}/memories", json={"content": "I prefer tea", "idempotency_key": "save-tea"}
        )
        assert saved.status_code == 201, saved.text
        # A read sends nothing.
        client.post("/v1/memories/search", json={"query": "tea"})
    assert sent == [["room-live"]]


def test_no_live_call_and_no_livekit_send_nothing(tmp_path, sent):
    config, file = settings(tmp_path, livekit_url="wss://lk", livekit_api_key="k", livekit_api_secret="s")
    with TestClient(create_app(config, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        add_turn_session(file, chat, owner, "old")
        expire_session(file, "old")
        assert (
            client.post(
                f"/v1/conversations/{chat}/memories", json={"content": "I prefer tea", "idempotency_key": "save-tea"}
            ).status_code
            == 201
        )
    assert sent == [[]]

    unconfigured, file2 = settings(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path)
    with TestClient(create_app(unconfigured, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        add_turn_session(file2, chat, owner, "live")
        assert (
            client.post(
                f"/v1/conversations/{chat}/memories", json={"content": "I prefer tea", "idempotency_key": "save-tea"}
            ).status_code
            == 201
        )
    assert sent == [[]]  # no LiveKit configured: nothing was even looked up


def test_a_failed_notice_never_fails_the_request(tmp_path, monkeypatch):
    async def broken(found, factory):
        raise RuntimeError("livekit down")

    monkeypatch.setattr("app.main.send_notices", broken)
    config, file = settings(tmp_path, livekit_url="wss://lk", livekit_api_key="k", livekit_api_secret="s")
    with TestClient(create_app(config, embedding_adapter=FakeEmbedder())) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        add_turn_session(file, chat, owner, "live")
        assert (
            client.post(
                f"/v1/conversations/{chat}/memories", json={"content": "I prefer tea", "idempotency_key": "save-tea"}
            ).status_code
            == 201
        )
