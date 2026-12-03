"""POST /internal/agent/command/peek (#264): Jev's memory choice for a turn, read-only, before /command runs."""

import sqlite3
from contextlib import closing

from app.main import create_app
from fastapi.testclient import TestClient
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured, turn
from test_memory_forced_tool import FakeClassifier, classified

PEEK = "/internal/agent/command/peek"


def started(tmp_path, classifier):
    file, settings = configured(tmp_path)
    cm = TestClient(create_app(settings, embedding_adapter=FakeEmbedder(), ui_classifier=classifier))
    client = cm.__enter__()
    owner = client.post("/v1/demo-session").json()["id"]
    chat = client.post("/v1/conversations").json()["id"]
    return cm, client, file, add_turn_session(file, chat, owner)


def operations(file):
    with closing(sqlite3.connect(file)) as db:
        return db.execute("SELECT count(*) FROM context_operations").fetchone()[0]


def test_the_peek_returns_the_classification_turn_start_started_and_reuses_it(tmp_path):
    fake = FakeClassifier(classified("forget", 0.9))
    cm, client, file, headers = started(tmp_path, fake)
    try:
        turn_id = turn(client, headers, "Forget what I told you about tea", "a").json()["turn_id"]
        body = client.post(PEEK, headers=headers, json={"turn_id": turn_id}).json()
        assert body["memory_op"] == {"choice": "forget", "probability": 0.9}
        # /command reuses the same single classification and stays the authority.
        command = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn_id}).json()
        assert command["memory_op"] == {"choice": "forget", "probability": 0.9}
        assert fake.calls == ["Forget what I told you about tea"]
        assert operations(file) == 0
    finally:
        cm.__exit__(None, None, None)


def test_the_peek_applies_nothing_even_for_a_command(tmp_path):
    fake = FakeClassifier(classified("none"))
    cm, client, file, headers = started(tmp_path, fake)
    try:
        turn_id = turn(client, headers, "switch to dark mode", "a").json()["turn_id"]
        before = client.get("/v1/settings").json()
        assert client.post(PEEK, headers=headers, json={"turn_id": turn_id}).json() == {
            "memory_op": None,
            "answer": None,
        }
        assert client.get("/v1/settings").json() == before
    finally:
        cm.__exit__(None, None, None)


def test_without_a_classifier_or_a_known_turn(tmp_path):
    cm, client, _file, headers = started(tmp_path, None)
    try:
        turn_id = turn(client, headers, "Forget what I told you about tea", "a").json()["turn_id"]
        assert client.post(PEEK, headers=headers, json={"turn_id": turn_id}).json() == {
            "memory_op": None,
            "answer": None,
        }
        assert client.post(PEEK, headers=headers, json={"turn_id": "nope"}).status_code == 404
        assert (
            client.post(PEEK, headers={**headers, "x-agent-secret": "wrong"}, json={"turn_id": turn_id}).status_code
            == 401
        )
    finally:
        cm.__exit__(None, None, None)


def test_the_peek_holds_no_database_connection_while_it_waits(tmp_path):
    import asyncio

    from sqlalchemy import event
    from sqlalchemy.pool import Pool

    release = asyncio.Event()
    returned_while_waiting = []

    class SlowClassifier(FakeClassifier):
        async def classify(self, *, request_id, instruction):
            await release.wait()
            return classified("forget", 0.9)

    cm, client, _file, headers = started(tmp_path, SlowClassifier())
    try:
        turn_id = turn(client, headers, "Forget what I told you about tea", "a").json()["turn_id"]

        def on_checkin(*_):
            returned_while_waiting.append(not release.is_set())

        event.listen(Pool, "checkin", on_checkin)
        try:
            client.portal.call(lambda: asyncio.get_running_loop().call_later(0.3, release.set))
            body = client.post(PEEK, headers=headers, json={"turn_id": turn_id}).json()
        finally:
            event.remove(Pool, "checkin", on_checkin)
        assert body["memory_op"] == {"choice": "forget", "probability": 0.9}
        # The request's connection went back to the pool while Jev was still answering, not after.
        assert returned_while_waiting and returned_while_waiting[0] is True
    finally:
        cm.__exit__(None, None, None)


def test_peek_answers_jevs_plain_yes_or_no_and_nothing_when_jev_heard_a_request(tmp_path):
    from test_jev_answers import heard

    cases = (
        (heard("yes"), {"choice": "yes", "probability": 0.97}),
        (heard("no"), {"choice": "no", "probability": 0.97}),
        (heard("yes", family="theme"), None),  # "yes, dark mode" is not a plain answer
    )
    for index, (result, expected) in enumerate(cases):
        folder = tmp_path / str(index)
        folder.mkdir()
        cm, client, _file, headers = started(folder, FakeClassifier(result))
        try:
            turn_id = turn(client, headers, "yeah sure", "a").json()["turn_id"]
            assert client.post(PEEK, headers=headers, json={"turn_id": turn_id}).json()["answer"] == expected
        finally:
            cm.__exit__(None, None, None)
