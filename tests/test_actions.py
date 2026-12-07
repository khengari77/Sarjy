import sqlite3
from contextlib import closing

import pytest
from action_harness import say as worker_say
from app.config import Settings
from app.domain.commands import parse_exact_command
from app.main import create_app
from app.services.voices import VoiceCatalogError, VoiceOption
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st


class Catalog:
    async def require(self, voice_id):
        if voice_id != "approved":
            raise VoiceCatalogError("VOICE_UNAVAILABLE", 422)
        return VoiceOption(id="approved", name="Approved")


def setup(tmp_path):
    path = tmp_path / "actions.db"
    app = create_app(
        Settings(
            database_url=f"sqlite+aiosqlite:///{path}",
            agent_service_secret="test-service-secret",
            approved_voice_ids="approved",
            _env_file=None,
        ),
        voice_catalog=Catalog(),
    )
    return app, path


def setting(client, action, *, request="r1", revision=0, **extra):
    """The browser's settings write (``POST /v1/settings/actions``), owner-scoped and revision-guarded."""
    return client.post(
        "/v1/settings/actions",
        json={"request_id": request, "expected_revision": revision, "action": action, **extra},
    )


def speak(client, conversation, text, *, request="r1"):
    return worker_say(client, conversation, text, request=request)


def chat(client):
    client.post("/v1/demo-session")
    return client.post("/v1/conversations").json()["id"]


@pytest.mark.parametrize(
    "text",
    [
        "do not speak slower",
        '"speak slower"',
        "'speak slower'",
        "speak slower and hide captions",
        "please explain speak slower",
        "hide captions; show captions",
        "not hide captions",
    ],
)
def test_nonexact_commands_do_not_parse(text):
    assert parse_exact_command(text) is None


@given(st.sampled_from(["speak slower", "speak faster", "hide captions", "show captions", "open the memory explorer"]))
def test_quoted_negated_and_compound_commands_never_parse(command):
    for text in ['"' + command + '"', "do not " + command, command + " and hide captions"]:
        assert parse_exact_command(text) is None


def test_memory_mode_uses_the_shared_settings_path(tmp_path):
    app, path = setup(tmp_path)
    with TestClient(app) as client:
        client.post("/v1/demo-session")
        response = client.post(
            "/v1/settings/actions",
            json={
                "request_id": "memory-1",
                "expected_revision": 0,
                "action": {"kind": "SetMemoryMode", "mode": "off"},
            },
        )
        assert response.status_code == 200
        assert response.json() == {
            "kind": "SetMemoryMode",
            "settings": {
                "speaking_speed": 1.0,
                "captions_visible": True,
                "approved_voice_id": None,
                "response_preference": "automatic",
                "memory_mode": "off",
                "revision": 1,
            },
            "changed": True,
        }
        assert client.get("/v1/settings").json()["memory_mode"] == "off"
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT memory_mode FROM user_settings").fetchone() == ("off",)
            stored = db.execute("SELECT settings FROM setting_revisions").fetchone()[0]
            assert '"memory_mode": "off"' in stored


def test_final_transcript_speed_commits_for_the_next_reply(tmp_path):
    app, path = setup(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)
        response = speak(client, conversation, " Speak   slower. ")
        assert response.status_code == 200
        result = response.json()["result"]
        assert result["kind"] == "executed"
        assert result["action"] == "AdjustSpeakingSpeed"
        assert result["settings"]["speaking_speed"] == 0.9
        assert result["settings"]["revision"] == 1
        assert result["spoken"] == "Slower from my next reply."
        assert client.get("/v1/settings").json()["speaking_speed"] == 0.9
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM setting_revisions").fetchone()[0] == 1


def test_context_action_forwards_explicit_exclude(monkeypatch):
    import asyncio

    from app.domain.contracts import ProposeContextExclusion
    from app.services import context_actions

    captured = {}

    async def fake_create_proposal(db, **kwargs):
        captured.update(kwargs)
        return {"proposal_id": "p1", "confirmed": False}

    monkeypatch.setattr(context_actions, "create_proposal", fake_create_proposal)
    handler = context_actions.build_context_action_handlers(secret="secret")["ProposeContextExclusion"]
    action = ProposeContextExclusion(kind="ProposeContextExclusion", query="forget the budget", exclude=("budget",))
    asyncio.run(
        handler.prepare(
            db=None,
            owner_id="owner",
            conversation_id="chat",
            request_id="request",
            expected_revision=0,
            action=action,
        )
    )
    assert captured["exclude"] == ("budget",)
    assert captured["query"] == "forget the budget"


def test_settings_path_accepts_any_catalogue_voice_without_an_allow_list(tmp_path):
    # The hosted API sets neither APPROVED_VOICE_IDS nor DEFAULT_VOICE_ID; the static catalogue is the list.
    path = tmp_path / "catalogue.db"
    app = create_app(Settings(database_url=f"sqlite+aiosqlite:///{path}", _env_file=None))
    with TestClient(app) as client:
        client.post("/v1/demo-session")

        def select(request_id, voice_id):
            return client.post(
                "/v1/settings/actions",
                json={
                    "request_id": request_id,
                    "expected_revision": 0,
                    "action": {"kind": "SelectApprovedVoice", "voice_id": voice_id},
                },
            )

        unknown = select("voice-0", "aura-2-nobody-en")
        assert unknown.status_code == 422
        # Outside the catalogue is outside the allow-list.
        assert unknown.json()["detail"]["code"] == "VOICE_NOT_APPROVED"
        chosen = select("voice-1", "aura-2-orion-en")
        assert chosen.status_code == 200, chosen.text
        assert chosen.json()["settings"]["approved_voice_id"] == "aura-2-orion-en"


def test_settings_writes_stay_revision_guarded_and_idempotent(tmp_path):
    app, path = setup(tmp_path)
    with TestClient(app) as client:
        client.post("/v1/demo-session")
        first = setting(client, {"kind": "AdjustSpeakingSpeed", "delta": -0.1})
        assert first.status_code == 200
        assert first.json()["settings"]["speaking_speed"] == 0.9
        retry = setting(client, {"kind": "AdjustSpeakingSpeed", "delta": -0.1})
        assert retry.json() == first.json()
        assert client.get("/v1/settings").json()["speaking_speed"] == 0.9
        assert setting(client, {"kind": "SetCaptionsVisible", "visible": False}, request="stale").status_code == 409
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM setting_revisions").fetchone()[0] == 1


def test_unsafe_inputs_noops_and_invalid_actions_have_no_effects(tmp_path):
    app, path = setup(tmp_path)
    with TestClient(app) as client:
        conversation = chat(client)
        assert speak(client, conversation, "do not hide captions").json() == {"handled": False}
        assert setting(client, {"kind": "DeleteEverything"}).status_code == 422
        result = setting(client, {"kind": "SetSpeakingSpeed", "speed": 1.0}, request="same").json()
        assert result["changed"] is False
        assert client.get("/v1/settings").json()["revision"] == 0
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM setting_revisions").fetchone()[0] == 0


def test_approved_voice_validation(tmp_path):
    app, _ = setup(tmp_path)
    with TestClient(app) as client:
        client.post("/v1/demo-session")
        assert setting(client, {"kind": "SelectApprovedVoice", "voice_id": "missing"}).status_code == 422
        assert client.get("/v1/settings").json()["revision"] == 0
        result = setting(client, {"kind": "SelectApprovedVoice", "voice_id": "approved"}, request="r2")
        assert result.json()["settings"]["approved_voice_id"] == "approved"


def test_anonymous_requests_and_owner_spoofing_are_rejected(tmp_path):
    app, _ = setup(tmp_path)
    with TestClient(app) as client:
        assert client.get("/v1/settings").status_code == 401
        assert setting(client, {"kind": "SetCaptionsVisible", "visible": False}).status_code == 401
        client.post("/v1/demo-session")
        spoofed = setting(client, {"kind": "SetCaptionsVisible", "visible": False}, owner_id="another-owner")
        assert spoofed.status_code == 422


def test_concurrent_duplicate_submission_applies_setting_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    app, path = setup(tmp_path)
    with TestClient(app) as client:
        client.post("/v1/demo-session")

        def action(_):
            return setting(client, {"kind": "AdjustSpeakingSpeed", "delta": -0.1})

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(action, range(2)))
        assert all(result.status_code == 200 for result in results)
        assert results[0].json() == results[1].json()
        assert client.get("/v1/settings").json()["speaking_speed"] == 0.9
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("SELECT COUNT(*) FROM setting_revisions").fetchone()[0] == 1


def test_nonfinite_action_arguments_fail_validation_without_mutation(tmp_path):
    import json

    app, _ = setup(tmp_path)
    with TestClient(app) as client:
        client.post("/v1/demo-session")
        for value in [float("inf"), float("-inf"), float("nan")]:
            payload = {
                "request_id": "bad",
                "expected_revision": 0,
                "action": {"kind": "AdjustSpeakingSpeed", "delta": value},
            }
            response = client.post(
                "/v1/settings/actions", content=json.dumps(payload), headers={"content-type": "application/json"}
            )
            assert response.status_code == 422
        assert client.get("/v1/settings").json()["revision"] == 0
