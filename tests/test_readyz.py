"""/readyz is the uptime monitor's database check: 200 only when the database commits a write.

Both outages so far were a full disk under Postgres, where reads could still answer; the check names that case.
"""

import asyncio
import os
from datetime import UTC, datetime

import asyncpg
import pytest
from app.config import Settings
from app.infrastructure.database import Base, ReadinessHeartbeat
from app.main import create_app
from app.services import readiness
from app.services.readiness import ReadinessProbe, commit_heartbeat, is_disk_full
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

MOMENT = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def sqlite_settings(tmp_path, **extra):
    return Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path}/ready.db", **extra)


async def sessions_for(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/probe.db")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_ready_when_the_database_commits_a_write(tmp_path):
    with TestClient(create_app(sqlite_settings(tmp_path))) as client:
        response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_the_check_writes_and_then_rewrites_the_heartbeat_row(tmp_path):
    async def run():
        engine, sessions = await sessions_for(tmp_path)
        later = datetime(2026, 12, 9, 11, 0, tzinfo=UTC)
        async with sessions() as db:
            assert await commit_heartbeat(db, MOMENT) == "ok"
        async with sessions() as db:
            assert await commit_heartbeat(db, later) == "ok"
        async with sessions() as db:
            rows = (await db.scalars(select(ReadinessHeartbeat))).all()
        await engine.dispose()
        return [(row.id, row.checked_at) for row in rows]

    assert asyncio.run(run()) == [(1, "2026-12-09T11:00:00+00:00")]


def test_a_full_disk_is_named_apart_from_other_failures(tmp_path, monkeypatch):
    async def disk_full(db, now):
        return "database_disk_full"

    monkeypatch.setattr(readiness, "commit_heartbeat", disk_full)
    with TestClient(create_app(sqlite_settings(tmp_path))) as client:
        response = client.get("/readyz")
        assert client.get("/healthz").status_code == 200
    assert response.status_code == 503
    assert response.json() == {"status": "database_disk_full"}
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (
            OperationalError("COMMIT", {}, asyncpg.exceptions.DiskFullError("could not extend file")),
            "database_disk_full",
        ),
        (OSError(28, "could not write to file pg_wal/xlogtemp.42: No space left on device"), "database_disk_full"),
        (OperationalError("COMMIT", {}, ConnectionRefusedError("connection refused")), "database_unavailable"),
    ],
)
def test_a_failed_commit_reports_why(tmp_path, monkeypatch, failure, expected):
    async def run():
        engine, sessions = await sessions_for(tmp_path)
        async with sessions() as db:

            async def failing_commit():
                raise failure

            monkeypatch.setattr(db, "commit", failing_commit)
            status = await commit_heartbeat(db, MOMENT)
        await engine.dispose()
        return status

    assert asyncio.run(run()) == expected


def test_disk_full_is_found_anywhere_in_the_error_chain():
    try:
        try:
            raise asyncpg.exceptions.DiskFullError("could not extend file")
        except Exception as inner:
            raise RuntimeError("commit failed") from inner
    except RuntimeError as outer:
        assert is_disk_full(outer)
    assert not is_disk_full(TimeoutError())


def test_requests_close_together_share_one_write(monkeypatch):
    writes = []
    # Clock readings: write at 0.0, reuse at 0.1 and 5.0, write again at 10.2 (recorded at 10.3).
    ticks = iter([0.0, 0.1, 5.0, 10.2, 10.3])

    async def counted(db, now):
        writes.append(now)
        return "ok"

    monkeypatch.setattr(readiness, "commit_heartbeat", counted)
    probe = ReadinessProbe(lambda: MOMENT, monotonic=lambda: next(ticks))

    async def run():
        return [await probe.check(None) for _ in range(4)]

    assert asyncio.run(run()) == ["ok"] * 4
    assert len(writes) == 2


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="needs TEST_POSTGRES_URL")
def test_postgres_truncates_and_inserts_one_row():
    async def run():
        engine = create_async_engine(os.environ["TEST_POSTGRES_URL"])
        table = ReadinessHeartbeat.__table__
        async with engine.begin() as connection:
            existed = await connection.run_sync(lambda sync: sync.dialect.has_table(sync, table.name))
            if not existed:
                await connection.run_sync(table.create)
        try:
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            for _ in range(2):
                async with sessions() as db:
                    assert await commit_heartbeat(db, MOMENT) == "ok"
            async with sessions() as db:
                return len((await db.scalars(select(ReadinessHeartbeat))).all())
        finally:
            if not existed:
                async with engine.begin() as connection:
                    await connection.run_sync(table.drop)
            await engine.dispose()

    assert asyncio.run(run()) == 1


def test_not_ready_when_the_database_is_unreachable():
    # Nothing listens on port 1; the lifespan is skipped so startup never touches the database.
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://sarjy:unused@127.0.0.1:1/sarjy")
    client = TestClient(create_app(settings))
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "database_unavailable"}
    assert client.get("/healthz").status_code == 200


def test_ready_needs_no_web_service_secret(tmp_path):
    settings = sqlite_settings(tmp_path, development_protected=True, web_service_secret="independent-secret")
    with TestClient(create_app(settings)) as client:
        assert client.get("/readyz").status_code == 200
