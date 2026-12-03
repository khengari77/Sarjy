"""The temporary-memory producer and the permanent save, both switched on, as production runs them.

Finalize schedules the producer, which writes this chat's temporary fact first; the worker then calls the observer (or
the model calls the memory tool). A temporary fact of this chat was never the owner's choice, so it must not turn the
permanent save into a Save / Not now card: the permanent save wins and promotes that same row in place.
"""

import sqlite3
from contextlib import closing

import pytest
from app.domain.contracts import SCOPE_CONVERSATION, SCOPE_GLOBAL
from app.services import memory_observer, memory_producer, titles
from fastapi.testclient import TestClient
from test_memory_capture import configured
from test_memory_observer_route import FakeJev, answers, app_for, chat_with, enabled, finalize, observe, start

PROPOSE = "/internal/agent/tool/memory-propose"


@pytest.fixture
def producer_facts(monkeypatch):
    """What the fake producer model returns on its next pass; the test edits the list between turns."""
    facts: list[str] = []

    async def fake_fetch(turns, **kwargs):
        return list(facts)

    monkeypatch.setattr(memory_producer, "fetch_temporary_facts", fake_fetch)
    return facts


@pytest.fixture(autouse=True)
def deepseek_echoes_the_turn(monkeypatch):
    """DeepSeek words every observer fact (owner, 2 Dec); here it returns the user's sentence as the fact."""

    async def echo(user_text, **kwargs):
        return user_text

    async def no_title(*_args, **_kwargs):
        return None

    monkeypatch.setattr(memory_observer, "fetch_observer_fact", echo)
    # No real title request either: its socket would outlive the test.
    monkeypatch.setattr(titles, "fetch_title", no_title)


def both_on(base):
    return enabled(base, temporary_memory_producer_enabled=True)


def memories(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT id, scope, status, content FROM memories ORDER BY created_at, id").fetchall()


def operations(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT command_type, outcome FROM context_operations").fetchall()


def pending_card(client):
    chat = client.get("/v1/conversations").json()[0]["id"]
    response = client.get(f"/v1/conversations/{chat}/memory/proposal")
    assert response.status_code == 200, response.text
    return response.json()["proposal"]


def produce(client, headers, text, request_id):
    """One reply finalized: the producer writes this chat's temporary fact before anything observes the turn."""
    turn_id = start(client, headers, text, request_id)["turn_id"]
    finalize(client, headers, turn_id)
    return turn_id


def test_the_observer_promotes_the_same_temporary_fact_in_place(tmp_path, producer_facts):
    producer_facts.append("My name is Sam.")
    file, base = configured(tmp_path)
    with TestClient(app_for(both_on(base), FakeJev(answers()))) as client:
        headers = chat_with(client, file)
        turn_id = produce(client, headers, "My name is Sam.", "t1")
        [(temporary_id, scope, status, _)] = memories(file)
        assert (scope, status) == (SCOPE_CONVERSATION, "active")

        change = observe(client, headers, turn_id)
        assert pending_card(client) is None

    assert change is not None
    assert change["kind"] == "memory_saved"
    assert change["label"].startswith("Remembered:")
    assert change["memory_id"] == temporary_id
    # Exactly one row: the temporary fact became the permanent one, no second copy.
    assert [(identifier, scope, status) for identifier, scope, status, _ in memories(file)] == [
        (temporary_id, SCOPE_GLOBAL, "active")
    ]
    assert operations(file) == [("memory_auto_save", "applied")]


def test_a_different_temporary_value_is_replaced_by_the_permanent_save_and_undo_restores_it(tmp_path, producer_facts):
    producer_facts.append("My name is Sam.")
    file, base = configured(tmp_path)
    # Jev says the new name replaces the chat's temporary one.
    with TestClient(app_for(both_on(base), FakeJev(answers(), replaces=("My name is Sam.",)))) as client:
        headers = chat_with(client, file)
        produce(client, headers, "Hello, I'm Sam.", "t1")
        [(temporary_id, _, _, _)] = memories(file)

        producer_facts.clear()
        turn_id = produce(client, headers, "My name is Samuel.", "t2")
        change = observe(client, headers, turn_id)
        assert pending_card(client) is None
        assert change is not None and change["memory_id"] == temporary_id
        [(identifier, scope, status, content)] = memories(file)
        assert (identifier, scope, status) == (temporary_id, SCOPE_GLOBAL, "active")
        assert "Samuel" in content

        undone = client.post(f"/v1/changes/{change['id']}/undo")
        assert undone.status_code == 200, undone.text

    # Undo hands the chat its temporary fact back instead of losing it.
    assert memories(file) == [(temporary_id, SCOPE_CONVERSATION, "active", "My name is Sam.")]


def test_an_explicit_remember_in_automatic_mode_promotes_the_producer_fact(tmp_path, producer_facts):
    producer_facts.append("My name is Sam.")
    file, base = configured(tmp_path)
    with TestClient(app_for(both_on(base), FakeJev(answers()))) as client:
        headers = chat_with(client, file)
        produce(client, headers, "My name is Sam.", "t1")
        [(temporary_id, _, _, _)] = memories(file)

        started = start(client, headers, "Remember that my name is Sam.", "t2")
        assert started["memory_proposal"] is None
        body = client.post(
            PROPOSE,
            headers=headers,
            json={"turn_id": started["turn_id"], "request_id": "p1", "fact": "My name is Sam"},
        ).json()
        # The producer runs again after this reply and must not add a temporary copy of the saved fact.
        finalize(client, headers, started["turn_id"])
        assert pending_card(client) is None

    assert body["status"] == "saved", body
    assert body["change"]["memory_id"] == temporary_id
    assert body["change"]["label"].startswith("Remembered:")
    assert [(identifier, scope, status) for identifier, scope, status, _ in memories(file)] == [
        (temporary_id, SCOPE_GLOBAL, "active")
    ]
    assert operations(file) == [("memory_auto_save", "applied")]


def test_a_permanent_fact_with_another_value_is_replaced_without_asking_and_undo_restores_it(tmp_path, producer_facts):
    """Automatic mode never asks (owner, 2 Dec): a new value replaces the saved one, "Updated" with Undo."""
    file, base = configured(tmp_path)
    with TestClient(app_for(both_on(base), FakeJev(answers(), replaces=("My name is Sam",)))) as client:
        headers = chat_with(client, file)
        turn_id = produce(client, headers, "My name is Sam.", "t1")
        assert observe(client, headers, turn_id) is not None

        producer_facts.append("My name is Samuel.")
        turn_id = produce(client, headers, "My name is Samuel.", "t2")
        change = observe(client, headers, turn_id)
        assert pending_card(client) is None
        assert change is not None and change["kind"] == "memory_updated"
        assert change["label"].startswith("Updated:") and "Samuel" in change["label"]
        active = [(scope, content) for _, scope, status, content in memories(file) if status == "active"]
        assert len(active) == 1 and active[0][0] == SCOPE_GLOBAL and "Samuel" in active[0][1]

        undone = client.post(f"/v1/changes/{change['id']}/undo")
        assert undone.status_code == 200, undone.text

    # Undo brings the earlier permanent fact back.
    active = [(scope, content) for _, scope, status, content in memories(file) if status == "active"]
    assert len(active) == 1 and active[0][0] == SCOPE_GLOBAL and "Samuel" not in active[0][1]
