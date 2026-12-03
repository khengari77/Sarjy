"""'Undo that' reads the hide history only as far as it needs (#264): one page, not every page, in the usual case."""

from sqlalchemy import event
from sqlalchemy.engine import Engine
from test_memory_capture import turn
from test_memory_mode_routes import started

# Measured on this fixture before the change: every one of the five history pages was read up front.
UNDO_NOTHING_STATEMENTS = 4
# R2: a bare "undo" is decided after Jev; with no Jev here the chat's state decides it: one read for the newest hide
# and one for the recent turns, so "undo that" after "dark mode" says undo is for memory changes.
UNDO_NOTHING_STATEMENTS += 2


def test_undo_with_nothing_to_undo_reads_one_history_page(tmp_path):
    cm, client, _file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "undo that", "u1").json()["turn_id"]
        statements: list[str] = []

        def record(conn, cursor, statement, params, context, executemany):
            statements.append(statement)

        event.listen(Engine, "before_cursor_execute", record)
        try:
            body = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn_id}).json()
        finally:
            event.remove(Engine, "before_cursor_execute", record)
        assert body["command"]["detail"] == "NO_HIDDEN_MEMORY"
        assert len(statements) == UNDO_NOTHING_STATEMENTS, statements
    finally:
        cm.__exit__(None, None, None)


# Measured on this fixture before the change: 9 statements in 3 transactions (a separate receipt session first).
SPEED_STATEMENTS = 8
SPEED_TRANSACTIONS = 2


def test_a_speed_change_reads_its_receipt_once_inside_the_write(tmp_path):
    cm, client, _file, headers = started(tmp_path, "auto")
    try:
        turn_id = turn(client, headers, "speak slower", "s1").json()["turn_id"]
        statements: list[str] = []
        begins: list[int] = []

        def record(conn, cursor, statement, params, context, executemany):
            statements.append(statement)

        def begin(conn):
            begins.append(1)

        event.listen(Engine, "before_cursor_execute", record)
        event.listen(Engine, "begin", begin)
        try:
            body = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn_id}).json()
        finally:
            event.remove(Engine, "before_cursor_execute", record)
            event.remove(Engine, "begin", begin)
        assert body["command"]["action"] == "AdjustSpeakingSpeed" and body["command"]["kind"] == "executed"
        assert (len(statements), len(begins)) == (SPEED_STATEMENTS, SPEED_TRANSACTIONS), statements
        # A replay of the same turn still returns the same recorded result.
        again = client.post("/internal/agent/command", headers=headers, json={"turn_id": turn_id}).json()
        assert again["command"] == body["command"]
    finally:
        cm.__exit__(None, None, None)
