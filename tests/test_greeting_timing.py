"""Adaptive greeting timing (ADAPTIVE_GREETING_ENABLED): the connect hint and the browser's start-timing report."""

import logging

import pytest
from app.main import create_app
from fastapi.testclient import TestClient
from test_intro_delivery import _start
from test_voices import configured, livekit_control_plane  # noqa: F401

pytestmark = pytest.mark.usefixtures("livekit_control_plane")


def _app(tmp_path, *, enabled: bool):
    return create_app(configured(tmp_path).model_copy(update={"adaptive_greeting_enabled": enabled}))


def test_off_the_hint_names_no_url(tmp_path):
    with TestClient(_app(tmp_path, enabled=False)) as client:
        client.post("/v1/demo-session")
        assert client.get("/v1/voice/connect-hint").json() == {"enabled": False, "livekit_url": None}


def test_on_the_hint_names_the_livekit_url(tmp_path):
    with TestClient(_app(tmp_path, enabled=True)) as client:
        client.post("/v1/demo-session")
        assert client.get("/v1/voice/connect-hint").json() == {"enabled": True, "livekit_url": "wss://test.invalid"}


def test_the_start_timing_report_is_logged_for_the_owner_only(tmp_path, caplog):
    app = _app(tmp_path, enabled=True)
    with TestClient(app) as alice:
        alice.post("/v1/demo-session")
        chat = alice.post("/v1/conversations").json()["id"]
        session = _start(alice, chat).json()["id"]
        body = {
            "timings": {"session_response_ms": 640, "agent_ready_ms": 5200, "estimate_ms": 6000},
            "greeting_kind": "short",
            "source": "history",
        }
        with caplog.at_level(logging.INFO, logger="sarjy.voice"):
            assert alice.post(f"/v1/voice/sessions/{session}/start-timing", json=body).status_code == 204
        line = next(record.getMessage() for record in caplog.records if "voice_start_timing" in record.getMessage())
        assert '"agent_ready_ms":5200' in line and '"source":"history"' in line and session in line
        with TestClient(app) as bob:
            bob.post("/v1/demo-session")
            assert bob.post(f"/v1/voice/sessions/{session}/start-timing", json=body).status_code == 404


def test_the_report_accepts_only_known_fields(tmp_path):
    with TestClient(_app(tmp_path, enabled=True)) as client:
        client.post("/v1/demo-session")
        chat = client.post("/v1/conversations").json()["id"]
        session = _start(client, chat).json()["id"]
        bad = {"timings": {"anything": 1}, "greeting_kind": "short", "source": "history"}
        assert client.post(f"/v1/voice/sessions/{session}/start-timing", json=bad).status_code == 422
