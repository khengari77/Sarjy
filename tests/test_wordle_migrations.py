"""Wordle migration upgrade/downgrade parity with the ORM models."""

import sqlite3
from contextlib import closing

from alembic_runner import run_alembic

WORDLE_TABLES = {"wordle_puzzles", "wordle_games", "wordle_guesses"}
WORDLE_INDEXES = {
    "ix_wordle_games_owner_status",
    "ix_wordle_games_puzzle_date",
    "ix_wordle_guesses_game_id",
    "ix_wordle_guesses_owner_id",
}
PREVIOUS_HEAD = "0010_context_retrieval_indexes"


def seed(connection):
    connection.execute(
        "INSERT INTO identities (id, token_hash, expires_at) VALUES ('owner-1','hash','2030-01-01T00:00:00+00:00')"
    )
    connection.execute(
        "INSERT INTO conversations VALUES ('conversation-1','owner-1','Tripoli trip',3,'2026-11-11T00:00:00+00:00')"
    )
    connection.execute(
        "INSERT INTO turns VALUES ('turn-1','conversation-1','request-1','user','Plan a trip','completed',"
        "'2026-11-11T00:00:00+00:00',NULL)"
    )
    connection.execute("INSERT INTO development_budgets VALUES ('2026-11-11','openai',2)")
    connection.commit()


def snapshot(connection):
    return {
        "conversation": connection.execute("SELECT id,title,revision FROM conversations").fetchall(),
        "turn": connection.execute("SELECT id,text,status FROM turns").fetchall(),
        "budget": connection.execute("SELECT day,provider,reserved_units FROM development_budgets").fetchall(),
    }


def tables(path):
    with closing(sqlite3.connect(path)) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def indexes(path):
    with closing(sqlite3.connect(path)) as connection:
        return {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='index'")}


def columns(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_wordle_migration_upgrades_downgrades_and_matches_models(tmp_path):
    path = tmp_path / "wordle.db"
    url = f"sqlite+aiosqlite:///{path}"
    run_alembic(url, "upgrade", "head")
    assert WORDLE_TABLES.issubset(tables(path))
    assert WORDLE_INDEXES.issubset(indexes(path))
    assert columns(path, "wordle_puzzles") == {
        "puzzle_date",
        "answer",
        "source",
        "fetched_at",
        "payload_hash",
        "claim_id",
        "claim_expires_at",
        "retry_after",
        "last_failure",
        "last_attempt_at",
    }
    assert columns(path, "wordle_games") == {
        "id",
        "owner_id",
        "puzzle_date",
        "status",
        "kind",
        "answer",
        "created_at",
        "updated_at",
    }
    assert columns(path, "wordle_guesses") == {
        "id",
        "game_id",
        "owner_id",
        "attempt",
        "word",
        "marks",
        "request_id",
        "created_at",
    }
    run_alembic(url, "check")

    run_alembic(url, "downgrade", PREVIOUS_HEAD)
    assert not WORDLE_TABLES & tables(path)
    assert not WORDLE_INDEXES & indexes(path)
    assert {"identities", "conversations", "turns", "memories"} <= tables(path)
    run_alembic(url, "upgrade", "head")
    run_alembic(url, "check")


def test_wordle_migration_preserves_existing_data(tmp_path):
    path = tmp_path / "wordle-data.db"
    url = f"sqlite+aiosqlite:///{path}"
    run_alembic(url, "upgrade", PREVIOUS_HEAD)
    with closing(sqlite3.connect(path)) as connection, connection:
        seed(connection)
        before = snapshot(connection)
    run_alembic(url, "upgrade", "head")
    with closing(sqlite3.connect(path)) as connection:
        assert snapshot(connection) == before
    run_alembic(url, "downgrade", PREVIOUS_HEAD)
    with closing(sqlite3.connect(path)) as connection:
        assert snapshot(connection) == before
        assert not WORDLE_TABLES & tables(path)


def test_wordle_uniqueness_constraints(tmp_path):
    path = tmp_path / "wordle-constraints.db"
    url = f"sqlite+aiosqlite:///{path}"
    run_alembic(url, "upgrade", "head")
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "INSERT INTO identities (id, token_hash, expires_at) VALUES ('owner-1','hash-1','2030-01-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO identities (id, token_hash, expires_at) VALUES ('owner-2','hash-2','2030-01-01T00:00:00+00:00')"
        )
        connection.execute(
            "INSERT INTO wordle_games (id, owner_id, puzzle_date, status, created_at, updated_at)"
            " VALUES ('game-1','owner-1','2026-11-13','in_progress','now','now')"
        )
        connection.execute(
            "INSERT INTO wordle_games (id, owner_id, puzzle_date, status, created_at, updated_at)"
            " VALUES ('game-2','owner-2','2026-11-13','in_progress','now','now')"
        )
        connection.execute(
            "INSERT INTO wordle_guesses (id, game_id, owner_id, attempt, word, marks, request_id, created_at)"
            " VALUES ('guess-1','game-1','owner-1',1,'SLATE','[\"gray\"]','request-1','now')"
        )
        # Two owners may reuse a client-generated request id.
        connection.execute(
            "INSERT INTO wordle_guesses (id, game_id, owner_id, attempt, word, marks, request_id, created_at)"
            " VALUES ('guess-2','game-2','owner-2',1,'SLATE','[\"gray\"]','request-1','now')"
        )
        for statement in (
            "INSERT INTO wordle_games (id, owner_id, puzzle_date, status, created_at, updated_at)"
            " VALUES ('game-3','owner-1','2026-11-13','in_progress','now','now')",
            "INSERT INTO wordle_guesses (id, game_id, owner_id, attempt, word, marks, request_id, created_at)"
            " VALUES ('guess-3','game-1','owner-1',1,'CRANE','[]','request-2','now')",
            "INSERT INTO wordle_guesses (id, game_id, owner_id, attempt, word, marks, request_id, created_at)"
            " VALUES ('guess-4','game-1','owner-1',2,'CRANE','[]','request-1','now')",
        ):
            try:
                connection.execute(statement)
            except sqlite3.IntegrityError:
                continue
            raise AssertionError(f"constraint missing for: {statement}")


GAME = (
    "INSERT INTO wordle_games (id, owner_id, puzzle_date, status, created_at, updated_at{extra})"
    " VALUES ('{id}','owner-1','2026-12-04','{status}','now','now'{values})"
)


def _game(game_id: str, status: str = "in_progress", *, kind: str | None = None) -> str:
    if kind is None:
        return GAME.format(id=game_id, status=status, extra="", values="")
    return GAME.format(id=game_id, status=status, extra=", kind, answer", values=f",'{kind}','CRANE'")


def test_rounds_migration_keeps_daily_games_and_allows_rounds(tmp_path):
    path = tmp_path / "wordle-rounds.db"
    url = f"sqlite+aiosqlite:///{path}"
    run_alembic(url, "upgrade", "0028_lessons")
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "INSERT INTO identities (id, token_hash, expires_at) VALUES ('owner-1','hash-1','2030-01-01T00:00:00+00:00')"
        )
        connection.execute(_game("daily-1", "won"))
    run_alembic(url, "upgrade", "head")
    with closing(sqlite3.connect(path)) as connection, connection:
        assert connection.execute("SELECT kind, answer FROM wordle_games").fetchall() == [("daily", None)]
        # Any number of finished rounds on one day, beside the day's one daily game.
        connection.execute(_game("round-1", "won", kind="random"))
        connection.execute(_game("round-2", "lost", kind="random"))
        connection.execute(_game("round-3", kind="random"))
        for statement in (_game("daily-2"), _game("round-4", kind="random")):
            try:
                connection.execute(statement)
            except sqlite3.IntegrityError:
                continue
            raise AssertionError(f"constraint missing for: {statement}")
        connection.execute(
            "INSERT INTO wordle_guesses (id, game_id, owner_id, attempt, word, marks, request_id, created_at)"
            " VALUES ('guess-1','round-3','owner-1',1,'SLATE','[]','request-1','now')"
        )
    run_alembic(url, "downgrade", "0028_lessons")
    with closing(sqlite3.connect(path)) as connection:
        assert connection.execute("SELECT id FROM wordle_games").fetchall() == [("daily-1",)]
        assert connection.execute("SELECT count(*) FROM wordle_guesses").fetchone() == (0,)
        assert "kind" not in columns(path, "wordle_games")
    run_alembic(url, "upgrade", "head")
    run_alembic(url, "check")
