import asyncio
import logging

import pytest
from app.db_diagnostic import DIRECT_URL_VARIABLE, diagnostic_task, measure, run_diagnostic
from sqlalchemy.ext.asyncio import create_async_engine


@pytest.fixture(autouse=True)
def _captured_logger(monkeypatch):
    # The diagnostic logger prints to its own handler (uvicorn leaves app loggers at WARNING); let caplog see it too.
    # The tests never raise its level: they prove it emits INFO by itself.
    monkeypatch.setattr(logging.getLogger("sarjy.db_diag"), "propagate", True)


def _postgres_engine():
    # Never connected: only the URL is read.
    return create_async_engine("postgresql+asyncpg://user:secret-pass@pooler.example:6543/postgres")


def test_off_without_the_variable():
    assert diagnostic_task(_postgres_engine(), {}) is None
    assert diagnostic_task(_postgres_engine(), {DIRECT_URL_VARIABLE: "  "}) is None


def test_off_for_sqlite_even_with_the_variable():
    engine = create_async_engine("sqlite+aiosqlite://")
    assert diagnostic_task(engine, {DIRECT_URL_VARIABLE: "postgresql+asyncpg://u:p@h/db"}) is None


def test_a_value_that_is_not_a_url_is_skipped(caplog):
    assert diagnostic_task(_postgres_engine(), {DIRECT_URL_VARIABLE: "not a url"}) is None
    assert "skipped" in caplog.text


def test_measure_logs_timings_and_nothing_secret(tmp_path, caplog):
    url = f"sqlite+aiosqlite:///{tmp_path / 'diag.db'}"
    asyncio.run(measure("pooler", url))
    assert "db_diag pooler connect_ms=" in caplog.text
    assert "select1_ms p50=" in caplog.text
    assert str(tmp_path) not in caplog.text


def test_a_failing_connection_logs_only_the_error_class(caplog):
    asyncio.run(measure("direct", "postgresql+asyncpg://user:secret-pass@127.0.0.1:1/postgres"))
    assert "db_diag direct FAILED" in caplog.text
    assert "secret-pass" not in caplog.text
    assert "127.0.0.1" not in caplog.text


def test_run_order_is_pooler_direct_pooler_again(tmp_path, caplog):
    pooler = f"sqlite+aiosqlite:///{tmp_path / 'a.db'}"
    direct = f"sqlite+aiosqlite:///{tmp_path / 'b.db'}"
    asyncio.run(run_diagnostic(pooler, direct))
    labels = [record.getMessage().split()[1] for record in caplog.records]
    assert labels == ["pooler", "direct", "pooler_again"]
