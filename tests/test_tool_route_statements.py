"""Statement counts for model tool calls (#264): the session, conversation and turn are one read.

Each statement is a database round trip in production (about 50-85 ms through the pooler), and a tool call sits on
the reply path, so these counts are pinned.
"""

from sqlalchemy import event
from sqlalchemy.engine import Engine
from test_memory_capture import turn
from test_memory_mode_routes import started

PROPOSE = "/internal/agent/tool/memory-propose"
RECALL = "/internal/agent/tool/memory-recall"

# Measured on this fixture before the joined read (guard, conversation and turn as three reads, and the memory mode
# read twice on the background path): 15 for a background-cleared propose, 6 for a recall. 11 after the joined read;
# 9 since 2 Dec, when automatic mode stopped checking for a conflicting fact before saving (it replaces instead).
PROPOSE_BACKGROUND_STATEMENTS = 9
RECALL_STATEMENTS = 4


def counted(call):
    statements: list[str] = []

    def record(conn, cursor, statement, params, context, executemany):
        statements.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        response = call()
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    return response, statements


def test_a_background_cleared_propose_reads_session_conversation_and_turn_once(tmp_path):
    cm, client, _file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        response, statements = counted(
            lambda: client.post(
                PROPOSE,
                headers=headers,
                json={"turn_id": turn_id, "request_id": "p1", "fact": "I prefer tea", "background_save": True},
            )
        )
        assert response.status_code == 200 and response.json()["status"] == "saving", response.text
        assert len(statements) == PROPOSE_BACKGROUND_STATEMENTS, statements
        assert sum("FROM voice_sessions" in s for s in statements) == 1
    finally:
        cm.__exit__(None, None, None)


def test_a_recall_reads_session_conversation_and_turn_once(tmp_path):
    cm, client, _file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        response, statements = counted(
            lambda: client.post(RECALL, headers=headers, json={"turn_id": turn_id, "request_id": "r1", "query": "tea"})
        )
        assert response.status_code == 200, response.text
        assert len(statements) == RECALL_STATEMENTS, statements
        assert sum("FROM voice_sessions" in s for s in statements) == 1
    finally:
        cm.__exit__(None, None, None)


def test_wrong_secret_inactive_session_and_foreign_turn_keep_their_errors(tmp_path):
    cm, client, _file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "hello there", "t1").json()["turn_id"]
        body = {"turn_id": turn_id, "request_id": "r1", "query": "tea"}
        assert client.post(RECALL, headers={**headers, "x-agent-secret": "wrong"}, json=body).status_code == 401
        assert client.post(RECALL, headers={**headers, "x-room-name": "other-room"}, json=body).status_code == 403
        missing = {**body, "turn_id": "no-such-turn"}
        assert client.post(RECALL, headers=headers, json=missing).status_code == 404
    finally:
        cm.__exit__(None, None, None)
