"""Per-user usage window: the token formula, rollover, turn-start refusal, charging from metrics, and the global switch."""

import asyncio
import sqlite3
from contextlib import closing

import pytest
from app.domain.usage import sarjy_tokens, window_state
from app.infrastructure.database import Base, DevelopmentBudget, UsageWindow
from app.main import create_app
from app.services import budget
from app.services.usage import USAGE_LIMIT_REACHED, charge, refusal
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session, configured

HOUR = 3600


def test_a_turn_costs_its_output_plus_a_fiftieth_of_its_input():
    # A typical spoken answer: about 2,000 prompt tokens of fixed overhead and 100 output tokens.
    assert sarjy_tokens([{"prompt": 2000, "completion": 100}], input_divisor=50) == 140
    # A tool follow-up is a second call in the same turn; both are counted.
    calls = [{"prompt": 2000, "completion": 20}, {"prompt": 2100, "completion": 90}]
    assert sarjy_tokens(calls, input_divisor=50) == 20 + 90 + 4100 // 50
    assert sarjy_tokens([], input_divisor=50) == 0
    with pytest.raises(ValueError):
        sarjy_tokens([], input_divisor=0)


def test_the_window_reads_empty_once_it_has_expired():
    open_window = window_state(1_000, 39_000, now=1_000 + HOUR, window_seconds=6 * HOUR, limit=40_000)
    assert (open_window.tokens_used, open_window.percent_used, open_window.exhausted) == (39_000, 97, False)
    assert open_window.resets_at == 1_000 + 6 * HOUR
    expired = window_state(1_000, 45_000, now=1_000 + 6 * HOUR, window_seconds=6 * HOUR, limit=40_000)
    assert (expired.tokens_used, expired.resets_at, expired.exhausted) == (0, None, False)
    assert window_state(None, 0, now=5, window_seconds=HOUR, limit=10).resets_at is None


def _settings(tmp_path, **overrides):
    _, base = configured(tmp_path)
    return base.model_copy(
        update={"usage_limit_enabled": True, "usage_tokens_per_window": 1_000, "usage_window_hours": 6, **overrides}
    )


async def _sessions(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'usage.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_charges_add_up_then_the_window_restarts_after_six_hours(tmp_path):
    config = _settings(tmp_path)

    async def run():
        engine, sessions = await _sessions(tmp_path)
        try:
            async with sessions() as db:
                assert await charge(db, "owner", 600, config, now=10_000) == 600
                assert await charge(db, "owner", 500, config, now=10_000 + HOUR) == 1_100
                await db.commit()
                refused = refusal(await db.get(UsageWindow, "owner"), config, now=10_000 + 2 * HOUR)
                assert refused is not None and refused["code"] == USAGE_LIMIT_REACHED
                assert refused["resets_in_seconds"] == 4 * HOUR
                # The window opened at the first charge; six hours later the next charge starts a new one.
                assert refusal(await db.get(UsageWindow, "owner"), config, now=10_000 + 6 * HOUR) is None
                assert await charge(db, "owner", 70, config, now=10_000 + 6 * HOUR) == 70
                await db.commit()
                row = await db.get(UsageWindow, "owner")
                assert (row.window_started_at, row.tokens_used) == (10_000 + 6 * HOUR, 70)
                assert await charge(db, "owner", 0, config, now=10_000 + 6 * HOUR) == 0
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_the_limit_switch_off_never_refuses(tmp_path):
    config = _settings(tmp_path, usage_limit_enabled=False)

    async def run():
        engine, sessions = await _sessions(tmp_path)
        try:
            async with sessions() as db:
                await charge(db, "owner", 5_000, config, now=10)
                await db.commit()
                assert refusal(await db.get(UsageWindow, "owner"), config, now=20) is None
        finally:
            await engine.dispose()

    asyncio.run(run())


def _set_window(file, owner, started, used):
    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO usage_windows (owner_id, window_started_at, tokens_used) VALUES (?,?,?)",
            (owner, started, used),
        )


def _window(file, owner):
    with closing(sqlite3.connect(file)) as db:
        return db.execute(
            "SELECT window_started_at, tokens_used FROM usage_windows WHERE owner_id = ?", (owner,)
        ).fetchone()


def _app(tmp_path, **overrides):
    file, base = configured(tmp_path)
    settings = base.model_copy(
        update={"usage_limit_enabled": True, "usage_tokens_per_window": 1_000, "usage_window_hours": 6, **overrides}
    )
    return file, create_app(settings, embedding_adapter=FakeEmbedder())


def test_a_used_up_window_refuses_turn_start_with_the_reset_time(tmp_path):
    import time

    file, app = _app(tmp_path)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        _set_window(file, owner, int(time.time()) - HOUR, 1_000)
        refused = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"})
        assert refused.status_code == 429, refused.text
        detail = refused.json()["detail"]
        assert detail["code"] == USAGE_LIMIT_REACHED
        assert 4 * HOUR < detail["resets_in_seconds"] <= 5 * HOUR
        meter = client.get("/v1/usage").json()
        assert meter["enabled"] is True and meter["percent_used"] == 100 and meter["resets_at"]
        # An expired window lets the owner talk again.
        _set_window(file, owner, int(time.time()) - 7 * HOUR, 1_000)
        allowed = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "r2", "text": "Hi"})
        assert allowed.status_code == 200, allowed.text
        assert client.get("/v1/usage").json() == {"enabled": True, "percent_used": 0, "resets_at": None}


def test_the_usage_check_rides_the_locked_read_and_costs_turn_start_no_statement(tmp_path):
    import time

    from test_turn_start_statements import STATEMENTS_AFTER, capture_statements

    file, app = _app(tmp_path)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        _set_window(file, owner, int(time.time()) - HOUR, 999)
        with capture_statements() as statements:
            allowed = client.post(
                "/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"}
            )
        assert allowed.status_code == 200, allowed.text
        # Lock (with the owner's window joined), combined read, insert: the limit adds no round trip.
        assert len(statements) == STATEMENTS_AFTER
        assert sum("usage_windows" in statement for statement in statements) == 1
        # Read with the lock statement, but only the conversation row is locked.
        assert "LEFT OUTER JOIN usage_windows" in statements[0]
        assert statements[0].rstrip().endswith("FOR UPDATE OF conversations") or "FOR UPDATE" not in statements[0]
        _set_window(file, owner, int(time.time()) - HOUR, 1_000)
        with capture_statements() as statements:
            refused = client.post(
                "/internal/agent/turn/start", headers=headers, json={"request_id": "r2", "text": "Hi"}
            )
        assert refused.status_code == 429 and refused.json()["detail"]["code"] == USAGE_LIMIT_REACHED
        assert len(statements) == 1


def test_a_used_up_window_still_replays_a_turn_it_already_started(tmp_path):
    import time

    file, app = _app(tmp_path)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        first = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"})
        assert first.status_code == 200, first.text
        _set_window(file, owner, int(time.time()) - HOUR, 1_000)
        # A retry of the turn in progress is never cut off; only a new turn is refused.
        again = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"})
        assert again.status_code == 200 and again.json()["turn_id"] == first.json()["turn_id"]
        fresh = client.post("/internal/agent/turn/start", headers=headers, json={"request_id": "r2", "text": "Hi"})
        assert fresh.status_code == 429


def test_metrics_charge_the_turn_once_and_store_every_call(tmp_path):
    file, app = _app(tmp_path)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        turn_id = client.post(
            "/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"}
        ).json()["turn_id"]
        payload = {
            "turn_id": turn_id,
            "usage_calls": [{"prompt": 2000, "completion": 20}, {"prompt": 2100, "completion": 90}],
        }
        first = client.post("/internal/agent/turn/metrics", headers=headers, json=payload)
        again = client.post("/internal/agent/turn/metrics", headers=headers, json=payload)
        assert first.json() == {"recorded": True} and again.json() == {"recorded": False}
        assert _window(file, owner)[1] == 20 + 90 + 4100 // 50
        with closing(sqlite3.connect(file)) as db:
            stored = db.execute("SELECT usage FROM turn_metrics").fetchone()[0]
        assert '"calls"' in stored and '"completion": 90' in stored


def test_metrics_never_charge_while_the_limit_is_off(tmp_path):
    file, app = _app(tmp_path, usage_limit_enabled=False)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        turn_id = client.post(
            "/internal/agent/turn/start", headers=headers, json={"request_id": "r1", "text": "Hi"}
        ).json()["turn_id"]
        client.post(
            "/internal/agent/turn/metrics",
            headers=headers,
            json={"turn_id": turn_id, "usage_calls": [{"prompt": 10, "completion": 900}]},
        )
        assert client.get("/v1/usage").json() == {"enabled": False, "percent_used": 0, "resets_at": None}
    assert _window(file, owner) is None


def test_global_limits_off_write_no_ledger_rows_and_never_refuse(tmp_path):
    file, app = _app(tmp_path, global_limits_enabled=False)
    try:
        with TestClient(app) as client:
            owner = client.post("/v1/demo-session").json()["id"]
            chat = client.post("/v1/conversations").json()["id"]
            headers = add_turn_session(file, chat, owner)
            for _ in range(3):
                reserved = client.post(
                    "/internal/development/reserve",
                    headers=headers,
                    json={"provider": "deepgram_tts", "characters": 400},
                )
                assert reserved.status_code == 200, reserved.text
                assert reserved.json()["enabled"] is False

        async def ledger_rows():
            engine, sessions = await _sessions(tmp_path)
            try:
                async with sessions() as db:
                    result = await budget.reserve_in_transaction(db, "deepseek", units=10**12, limit=1)
                    count = await db.scalar(select(func.count()).select_from(DevelopmentBudget))
                return result, count
            finally:
                await engine.dispose()

        result, count = asyncio.run(ledger_rows())
        assert result["enabled"] is False and count == 0
        with closing(sqlite3.connect(file)) as db:
            assert db.execute("SELECT COUNT(*) FROM development_budgets").fetchone()[0] == 0
    finally:
        budget.set_global_limits(True)


def test_global_limits_default_on_still_refuse(tmp_path):
    budget.set_global_limits(True)

    async def run():
        engine, sessions = await _sessions(tmp_path)
        try:
            async with sessions() as db:
                with pytest.raises(ValueError, match="DAILY_BUDGET_EXHAUSTED"):
                    await budget.reserve_in_transaction(db, "deepseek", units=2, limit=1)
        finally:
            await engine.dispose()

    asyncio.run(run())
