"""Tones by voice through the real routes: set, refuse, go back, persona off, and the tone reaching the prompt."""

import pytest
from app.config import Settings
from app.domain.persona import PERSONA, TONE_MANNER
from app.main import create_app
from fastapi.testclient import TestClient
from test_memory_capture import configured
from test_memory_observer_route import FakeJev, answers, app_for, chat_with, enabled, start
from test_voice_ui_commands import Catalog, chat, counts, voice


def tone_app(tmp_path, *, persona: bool):
    path = tmp_path / "tones.db"
    app = create_app(
        Settings(
            database_url=f"sqlite+aiosqlite:///{path}",
            agent_service_secret="test-service-secret",
            approved_voice_ids="approved,woman-1",
            persona_enabled=persona,
            _env_file=None,
        ),
        voice_catalog=Catalog(),
    )
    return app, path


def test_a_tone_request_sets_the_tone_and_says_so(tmp_path):
    app, _ = tone_app(tmp_path, persona=True)
    with TestClient(app) as client:
        conversation = chat(client)
        result = voice(client, conversation, "Be more critical.").json()["result"]
        assert result["kind"] == "executed" and result["action"] == "SetTone"
        assert result["settings"]["tone"] == "critical"
        assert result["spoken"] == "Okay, critical from my next reply."
        assert client.get("/v1/settings").json()["tone"] == "critical"

        again = voice(client, conversation, "be critical", request="r2", revision=1).json()["result"]
        assert again["kind"] == "unchanged" and again["spoken"] == "I'm already critical."

        back = voice(client, conversation, "Be yourself again.", request="r3", revision=1).json()["result"]
        # An empty tone is left out of settings payloads, exactly as before tones existed.
        assert "tone" not in back["settings"]
        assert back["spoken"] == "Back to my usual self from my next reply."


@pytest.mark.parametrize("text", ["be scared", "Be sarcastic with me.", "be angry"])
def test_a_negative_tone_is_refused_honestly_and_changes_nothing(tmp_path, text):
    app, path = tone_app(tmp_path, persona=True)
    with TestClient(app) as client:
        conversation = chat(client)
        result = voice(client, conversation, text).json()["result"]
        assert result["kind"] == "unsupported" and result["detail"] == "TONE_UNSUPPORTED"
        assert result["spoken"].startswith("I can't do ") and "serious" in result["spoken"]
        assert "tone" not in client.get("/v1/settings").json()
    assert counts(path)[0] == 0  # no settings revision written


@pytest.mark.parametrize("text", ["Be more critical.", "be scared", "stop joking"])
def test_with_the_persona_off_tone_phrases_stay_ordinary_conversation(tmp_path, text):
    app, path = tone_app(tmp_path, persona=False)
    with TestClient(app) as client:
        conversation = chat(client)
        assert voice(client, conversation, text).json() == {"handled": False}
        assert "tone" not in client.get("/v1/settings").json()
    assert counts(path) == (0, 0, 0)


@pytest.mark.parametrize(
    "text",
    ["are you serious?", "I'm so excited today", "my boss is too critical", "Be honest with me.", "Be open with me."],
)
def test_sentences_about_feelings_are_not_commands_with_the_persona_on(tmp_path, text):
    app, _ = tone_app(tmp_path, persona=True)
    with TestClient(app) as client:
        conversation = chat(client)
        assert voice(client, conversation, text).json() == {"handled": False}


def _instructions_after_tone(tmp_path, *, persona: bool) -> tuple[str, dict]:
    file, base = configured(tmp_path)
    with TestClient(app_for(enabled(base, persona_enabled=persona), FakeJev(answers()))) as client:
        headers = chat_with(client, file)
        conversation = client.get("/v1/conversations").json()[0]["id"]
        revision = client.get("/v1/settings").json()["revision"]
        if persona:
            result = voice(client, conversation, "Be more critical.", revision=revision).json()["result"]
            assert result["settings"]["tone"] == "critical"
        else:
            assert voice(client, conversation, "Be more critical.", revision=revision).json() == {"handled": False}
        body = start(client, headers, "What do you think of my plan to quit my job?")
    request = body["context"]["model_request"]
    return request["instructions"], request["settings"]


def test_the_worker_bound_snapshot_never_carries_a_tone(tmp_path):
    """An older worker validates the snapshot with extra="forbid": a tone key would fail every reply.

    The tone only shapes the instructions, which the API builds, so the worker never needs it and either
    deploy order is safe.
    """
    _, settings = _instructions_after_tone(tmp_path, persona=True)
    assert "tone" not in settings


def test_the_chosen_tone_reaches_the_next_prompt_after_the_character(tmp_path):
    text, _ = _instructions_after_tone(tmp_path, persona=True)
    assert PERSONA["en"] in text and TONE_MANNER["critical"] in text
    assert text.index(PERSONA["en"]) < text.index(TONE_MANNER["critical"])


def test_without_the_persona_no_tone_reaches_the_prompt(tmp_path):
    text, _ = _instructions_after_tone(tmp_path, persona=False)
    assert PERSONA["en"] not in text and TONE_MANNER["critical"] not in text


def test_the_tones_route_offers_the_kept_wheel_tones_only_while_the_persona_is_on(tmp_path):
    app, _ = tone_app(tmp_path, persona=True)
    with TestClient(app) as client:
        chat(client)
        body = client.get("/v1/tones").json()
    assert body["enabled"] is True
    assert body["groups"][0] == {"sector": "neutral", "tones": ["serious"]}
    assert [group["sector"] for group in body["groups"]] == ["neutral", "happy", "surprise", "anger"]
    assert body["groups"][3] == {"sector": "anger", "tones": ["critical"]}
    (tmp_path / "off").mkdir()
    app, _ = tone_app(tmp_path / "off", persona=False)
    with TestClient(app) as client:
        chat(client)
        assert client.get("/v1/tones").json() == {"enabled": False, "groups": []}
