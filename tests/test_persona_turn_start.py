"""Turn start with PERSONA_ENABLED: which prompt the model is sent for each switch, memory mode and popup state.

The automatic-memory rule (facts mentioned in passing are left to the background observer) is sent only when the
persona is on, the observer can run (its flag and Jev) and the chat is in Automatic mode outside Wordle.
"""

import json
import sqlite3
from contextlib import closing

import pytest
from app.domain.persona import AUTOMATIC_MEMORY_RULE, PERSONA
from app.services.memory_observer import AUTOMATIC_MEMORY_SNAPSHOT_KEY
from fastapi.testclient import TestClient
from test_memory_capture import configured, memory_rows
from test_memory_observer_route import (
    FREE_FORM,
    FakeJev,
    _fake_fact,
    answers,
    app_for,
    chat_with,
    enabled,
    finalize,
    observe,
    start,
)

FACT = "I just moved to Benghazi for a new job."


@pytest.fixture(autouse=True)
def _no_provider_network(monkeypatch):
    from app.services import memory_producer, titles

    async def no_title(*_args, **_kwargs):
        return None

    async def no_facts(*_args, **_kwargs):
        return []

    monkeypatch.setattr(titles, "fetch_title", no_title)
    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", no_facts)


def _instructions(tmp_path, *, persona: bool, observer: bool, jev: bool = True, mode: str = "auto", **extra) -> str:
    file, base = configured(tmp_path)
    settings_value = enabled(base, persona_enabled=persona, memory_observer_enabled=observer)
    with TestClient(app_for(settings_value, FakeJev(answers()) if jev else None)) as client:
        headers = chat_with(client, file, mode)
        body = start(client, headers, FACT, **extra)
    request = body["context"]["model_request"]
    assert request["messages"][0]["content"] == request["instructions"]
    return request["instructions"]


def test_switch_off_sends_no_persona_and_no_rule(tmp_path):
    text = _instructions(tmp_path, persona=False, observer=True)
    assert PERSONA["en"] not in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_switch_on_with_the_observer_in_automatic_mode_sends_both(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True)
    assert PERSONA["en"] in text
    # The rule follows the static prompt so the cached start of the prompt is the same in every mode.
    assert text.endswith(f"\n\n{AUTOMATIC_MEMORY_RULE['en']}")


def test_without_the_observer_facts_still_go_through_the_save_tool(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=False)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_without_jev_the_observer_cannot_run_so_no_rule(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True, jev=False)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


@pytest.mark.parametrize("mode", ["ask", "off"])
def test_other_memory_modes_keep_the_earlier_memory_rules(tmp_path, mode):
    text = _instructions(tmp_path, persona=True, observer=True, mode=mode)
    assert PERSONA["en"] in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_wordle_mode_gets_neither(tmp_path):
    text = _instructions(tmp_path, persona=True, observer=True, wordle_open=True)
    assert PERSONA["en"] not in text
    assert AUTOMATIC_MEMORY_RULE["en"] not in text


def test_the_static_start_is_identical_with_and_without_the_rule(tmp_path):
    """Automatic and Ask chats share the same cached start: the rule only ever adds to the end."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    automatic = _instructions(tmp_path / "a", persona=True, observer=True, mode="auto")
    asking = _instructions(tmp_path / "b", persona=True, observer=True, mode="ask")
    assert automatic.startswith(asking.split("\n\n", 1)[0])


def _snapshot(file, turn_id) -> dict:
    with closing(sqlite3.connect(file)) as db:
        (raw,) = db.execute("SELECT snapshot FROM turns WHERE id = ?", (turn_id,)).fetchone()
    return json.loads(raw)


@pytest.mark.parametrize(
    ("persona", "mode", "marked"), [(True, "auto", True), (True, "ask", False), (False, "auto", False)]
)
def test_the_turn_records_that_facts_were_left_to_the_observer_only_when_they_were(tmp_path, persona, mode, marked):
    file, base = configured(tmp_path)
    with TestClient(app_for(enabled(base, persona_enabled=persona), FakeJev(answers()))) as client:
        headers = chat_with(client, file, mode)
        turn_id = start(client, headers, FACT)["turn_id"]
    snapshot = _snapshot(file, turn_id)
    assert (AUTOMATIC_MEMORY_SNAPSHOT_KEY in snapshot) is marked
    if marked:
        assert snapshot[AUTOMATIC_MEMORY_SNAPSHOT_KEY] is True


@pytest.mark.parametrize("status", ["completed", "interrupted"])
def test_a_fact_left_to_the_observer_is_saved_and_shown_after_a_completed_or_interrupted_reply(
    tmp_path, monkeypatch, status
):
    """No save tool ran for it, so the worker's observe call keeps it, and returns the change the app shows with Undo.

    Finalize itself never observes: only the worker's call, which publishes the change.
    """
    fake = _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base, persona_enabled=True), jev)) as client:
        headers = chat_with(client, file)
        turn_id = start(client, headers, FREE_FORM)["turn_id"]
        finalize(client, headers, turn_id, status=status)
        assert jev.calls == [] and memory_rows(file) == []

        change = observe(client, headers, turn_id)
        assert change is not None and change["kind"] == "memory_saved" and change["undoable"] is True
        assert [(row[0], row[2]) for row in memory_rows(file)] == [("I like green tea", "active")]
        # A repeated observe call for the same turn writes nothing more.
        assert observe(client, headers, turn_id) is None
    assert len(memory_rows(file)) == 1 and len(jev.calls) == 1 and fake.calls == 1


def test_a_failed_reply_is_never_observed_even_when_facts_were_left_to_the_observer(tmp_path, monkeypatch):
    """The worker closes an early turn it did not adopt as failed; its transcript was superseded."""
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base, persona_enabled=True), jev)) as client:
        headers = chat_with(client, file)
        turn_id = start(client, headers, FREE_FORM)["turn_id"]
        finalize(client, headers, turn_id, status="failed")
        assert observe(client, headers, turn_id) is None
    assert jev.calls == [] and memory_rows(file) == []


def _forget_tool(client, headers, turn_id):
    response = client.post(
        "/internal/agent/tool/memory-forget",
        headers=headers,
        json={"topic": "tea", "scope": "topic", "turn_id": turn_id, "request_id": f"forget:{turn_id}"},
    )
    assert response.status_code == 200, response.text


def test_a_forget_asked_after_an_interrupted_reply_stops_its_save(tmp_path, monkeypatch):
    """Barge-in then "no, forget that": the forget found nothing yet, so the late save must not happen."""
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base, persona_enabled=True), jev)) as client:
        headers = chat_with(client, file)
        first = start(client, headers, FREE_FORM)["turn_id"]
        finalize(client, headers, first, status="interrupted")
        second = start(client, headers, "No wait, forget that.", "two")["turn_id"]
        _forget_tool(client, headers, second)

        assert observe(client, headers, first) is None
    assert memory_rows(file) == []


def test_a_forget_after_a_completed_reply_does_not_change_the_existing_behaviour(tmp_path, monkeypatch):
    """The guard is only for interrupted replies; a completed reply keeps the earlier observer behaviour."""
    _fake_fact(monkeypatch, "I like green tea.")
    file, base = configured(tmp_path)
    jev = FakeJev(answers())
    with TestClient(app_for(enabled(base, persona_enabled=True), jev)) as client:
        headers = chat_with(client, file)
        first = start(client, headers, FREE_FORM)["turn_id"]
        finalize(client, headers, first)
        second = start(client, headers, "No wait, forget that.", "two")["turn_id"]
        _forget_tool(client, headers, second)

        assert observe(client, headers, first) is not None
    assert len(memory_rows(file)) == 1


# An unmarked turn's interrupted or failed reply is still never observed: that is
# test_memory_observer_route.test_an_unfinished_reply_is_never_observed (persona off, Automatic mode, observer on).
