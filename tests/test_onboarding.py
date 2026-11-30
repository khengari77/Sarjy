"""First-run "Get started" checklist: shown after the intro, ticked idempotently, done after four steps, skippable."""

import sqlite3
from contextlib import closing

from app.domain.onboarding import STEPS, complete, ticked
from app.main import create_app
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import configured


def test_ticking_keeps_checklist_order_and_ignores_unknowns_and_repeats():
    assert ticked(None, "memory") == ["memory"]
    assert ticked(["memory"], "weather") == ["weather", "memory"]
    assert ticked(["weather", "weather", "bogus", 3], "weather") == ["weather"]
    assert ticked(["weather"], "bogus") == ["weather"]
    assert not complete(["weather", "command", "memory"])
    assert complete(STEPS)


def _intro_seen(file, owner):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT OR IGNORE INTO user_settings (owner_id,speaking_speed,captions_visible,response_preference,"
            "memory_mode,revision,updated_at) VALUES (?,1.0,1,'automatic','auto',0,'2026-11-30T00:00:00+00:00')",
            (owner,),
        )
        db.execute("UPDATE user_settings SET intro_seen_at = '2026-11-30T00:00:00+00:00' WHERE owner_id = ?", (owner,))


def _client(tmp_path):
    file, settings = configured(tmp_path)
    return file, TestClient(create_app(settings, embedding_adapter=FakeEmbedder()))


def test_the_card_shows_only_after_the_intro_and_until_every_step_is_ticked(tmp_path):
    file, client = _client(tmp_path)
    with client:
        owner = client.post("/v1/demo-session").json()["id"]
        assert client.get("/v1/onboarding").json() == {"steps": [], "done": False, "skipped": False, "show": False}
        _intro_seen(file, owner)
        assert client.get("/v1/onboarding").json()["show"] is True

        for step in ("memory", "memory", "weather", "command"):
            body = client.put(f"/v1/onboarding/steps/{step}").json()
            assert body["show"] is True and body["done"] is False
        assert body["steps"] == ["weather", "command", "memory"]

        last = client.put("/v1/onboarding/steps/inspector").json()
        assert last == {"steps": list(STEPS), "done": True, "skipped": False, "show": False}
        # A late tick after completion changes nothing and keeps it hidden.
        assert client.put("/v1/onboarding/steps/weather").json() == last
        assert client.get("/v1/onboarding").json() == last


def test_skip_hides_it_for_good_and_ticks_still_record(tmp_path):
    file, client = _client(tmp_path)
    with client:
        owner = client.post("/v1/demo-session").json()["id"]
        _intro_seen(file, owner)
        skipped = client.post("/v1/onboarding/skip").json()
        assert skipped == {"steps": [], "done": False, "skipped": True, "show": False}
        assert client.post("/v1/onboarding/skip").json() == skipped
        assert client.put("/v1/onboarding/steps/weather").json()["show"] is False


def test_an_unknown_step_is_refused_and_writes_nothing(tmp_path):
    file, client = _client(tmp_path)
    with client:
        client.post("/v1/demo-session")
        response = client.put("/v1/onboarding/steps/dance")
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "UNKNOWN_ONBOARDING_STEP"
        assert client.get("/v1/onboarding").json()["steps"] == []


def test_ticking_before_any_settings_row_exists_creates_one(tmp_path):
    file, client = _client(tmp_path)
    with client:
        owner = client.post("/v1/demo-session").json()["id"]
        assert client.put("/v1/onboarding/steps/command").json()["steps"] == ["command"]
    with closing(sqlite3.connect(file)) as db:
        row = db.execute("SELECT onboarding_steps, revision FROM user_settings WHERE owner_id = ?", (owner,)).fetchone()
    assert row[0] == '["command"]'
    assert row[1] == 0, "onboarding never bumps the settings revision"


def test_owners_do_not_share_a_checklist(tmp_path):
    file, settings = configured(tmp_path)
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as first:
        first.post("/v1/demo-session")
        first.put("/v1/onboarding/steps/weather")
    with TestClient(create_app(settings, embedding_adapter=FakeEmbedder())) as second:
        second.post("/v1/demo-session")
        assert second.get("/v1/onboarding").json()["steps"] == []
