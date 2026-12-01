"""DeepSeek daily budget: real spend counted from turn metrics, checked at turn start; no per-call reservation."""

import asyncio
import sqlite3
from contextlib import closing

import pytest
from app.config import Settings
from app.domain.budget import budget_day, deepseek_cost_micro_usd
from app.infrastructure.database import Base
from app.main import create_app
from app.services import budget
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from test_memory import FakeEmbedder
from test_memory_capture import add_turn_session
from test_memory_capture import configured as chat_configured

HEADERS = {"x-agent-secret": "test-service-secret"}


def configured(tmp_path, **overrides):
    file = tmp_path / "deepseek.db"
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{file}",
        agent_service_secret="test-service-secret",
        _env_file=None,
        **overrides,
    )
    return file, create_app(settings)


def reserve(client, provider="deepseek"):
    return client.post("/internal/development/reserve", headers=HEADERS, json={"provider": provider})


def test_the_reserve_route_reserves_nothing_for_deepseek(tmp_path):
    """The model's daily budget counts real spend from turn metrics; a reservation would count a call twice."""
    file, app = configured(tmp_path, deepseek_daily_micro_usd=14_000, deepseek_request_micro_usd=7_000)
    with TestClient(app) as client:
        for _ in range(5):
            answer = reserve(client)
            assert answer.status_code == 200 and answer.json()["reserved_units"] == 0
        assert reserve(client, "openai").status_code == 200
    with closing(sqlite3.connect(file)) as db, db:
        rows = dict(db.execute("SELECT provider, reserved_units FROM development_budgets").fetchall())
        assert rows == {"openai": 20_000}


def test_disabled_guard_sends_without_a_ledger(tmp_path):
    file, app = configured(tmp_path, deepseek_budget_enabled=False, deepseek_daily_micro_usd=0)
    with TestClient(app) as client:
        for _ in range(5):
            response = reserve(client)
            assert response.status_code == 200
            assert response.json()["enabled"] is False
    with closing(sqlite3.connect(file)) as db, db:
        assert db.execute("SELECT COUNT(*) FROM development_budgets").fetchone()[0] == 0


def test_reservation_covers_the_peak_token_bound():
    from app.domain.budget import DEEPSEEK_MINIMUM_REQUEST_MICRO_USD, deepseek_reservation_micro_usd

    assert deepseek_reservation_micro_usd() == 6_144
    assert deepseek_reservation_micro_usd(1_000_000, 0) == 300_000
    assert deepseek_reservation_micro_usd(0, 1_000_000) == 1_200_000
    assert deepseek_reservation_micro_usd(1_000, 1_000) == 1_500
    assert DEEPSEEK_MINIMUM_REQUEST_MICRO_USD == 6_144


def test_invalid_enabled_configuration_fails_fast():
    import pytest
    from app.config import Settings
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="DEEPSEEK_BUDGET_CONFIGURATION_INVALID"):
        Settings(deepseek_request_micro_usd=2000, deepseek_daily_micro_usd=1000, _env_file=None)
    with pytest.raises(ValidationError, match="DEEPSEEK_BUDGET_CONFIGURATION_INVALID"):
        Settings(deepseek_request_micro_usd=6000, deepseek_daily_micro_usd=250_000, _env_file=None)
    Settings(
        deepseek_budget_enabled=False, deepseek_request_micro_usd=2000, deepseek_daily_micro_usd=1000, _env_file=None
    )


def test_a_call_costs_what_its_tokens_cost_at_peak_prices():
    # Uncached input $0.30, cached input $0.006, output $1.20 per million tokens; rounded up to a micro-USD.
    assert deepseek_cost_micro_usd([{"prompt": 1_000_000, "completion": 0}]) == 300_000
    assert deepseek_cost_micro_usd([{"prompt": 1_000_000, "completion": 0, "cached": 1_000_000}]) == 6_000
    assert deepseek_cost_micro_usd([{"prompt": 0, "completion": 1_000_000}]) == 1_200_000
    # A typical voice call: 1,819 prompt tokens, 1,600 of them cached, 36 spoken.
    assert deepseek_cost_micro_usd([{"prompt": 1_819, "completion": 36, "cached": 1_600}]) == 119
    # No cache split reported: all input at the full price. Several calls add up before rounding.
    assert deepseek_cost_micro_usd([{"prompt": 1_819, "completion": 36}]) == 589
    assert deepseek_cost_micro_usd([{"prompt": 1, "completion": 0}, {"prompt": 1, "completion": 0}]) == 1
    # A cached count above the prompt is capped; nothing reported costs nothing.
    assert deepseek_cost_micro_usd([{"prompt": 10, "completion": 0, "cached": 99}]) == 1
    assert deepseek_cost_micro_usd([]) == 0


def spent(file):
    with closing(sqlite3.connect(file)) as db:
        row = db.execute("SELECT reserved_units FROM development_budgets WHERE provider='deepseek'").fetchone()
    return None if row is None else row[0]


def set_spent(file, units):
    from datetime import UTC, datetime

    with closing(sqlite3.connect(file)) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO development_budgets (day, provider, reserved_units) VALUES (?, 'deepseek', ?)",
            (budget_day(datetime.now(UTC)), units),
        )


def chat_app(tmp_path, **overrides):
    file, base = chat_configured(tmp_path)
    return file, create_app(base.model_copy(update=overrides), embedding_adapter=FakeEmbedder())


def start(client, headers, request_id):
    return client.post("/internal/agent/turn/start", headers=headers, json={"request_id": request_id, "text": "Hi"})


CALLS = [{"prompt": 2_000, "completion": 20, "cached": 1_500}, {"prompt": 2_100, "completion": 90}]
# (500 uncached + 2,100 uncached) at 0.30, 1,500 cached at 0.006, 110 output at 1.20, per million.
CALLS_COST = (2_600 * 300_000 + 1_500 * 6_000 + 110 * 1_200_000 + 999_999) // 1_000_000


def test_metrics_add_the_turn_s_real_cost_once_whatever_the_usage_limit_says(tmp_path):
    file, app = chat_app(tmp_path, usage_limit_enabled=False)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        turn_id = start(client, headers, "r1").json()["turn_id"]
        payload = {"turn_id": turn_id, "usage_calls": CALLS}
        first = client.post("/internal/agent/turn/metrics", headers=headers, json=payload)
        again = client.post("/internal/agent/turn/metrics", headers=headers, json=payload)
        assert first.json() == {"recorded": True} and again.json() == {"recorded": False}
        assert spent(file) == CALLS_COST == 921  # 780 + 9 + 132
        # A second turn adds to the same day's row.
        other = start(client, headers, "r2").json()["turn_id"]
        client.post("/internal/agent/turn/metrics", headers=headers, json={"turn_id": other, "usage_calls": CALLS})
        assert spent(file) == 2 * CALLS_COST


def test_turn_start_refuses_once_the_day_s_spend_reaches_the_cap(tmp_path):
    file, app = chat_app(tmp_path, deepseek_daily_micro_usd=10_000)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_spent(file, 9_999)
        allowed = start(client, headers, "r1")
        assert allowed.status_code == 200, allowed.text
        set_spent(file, 10_000)
        refused = start(client, headers, "r2")
        assert refused.status_code == 429 and refused.json()["detail"] == {"code": "DAILY_BUDGET_EXHAUSTED"}
        # A turn that already started still replays, and its usage is still recorded past the cap.
        assert start(client, headers, "r1").status_code == 200
        recorded = client.post(
            "/internal/agent/turn/metrics",
            headers=headers,
            json={"turn_id": allowed.json()["turn_id"], "usage_calls": CALLS},
        )
        assert recorded.json() == {"recorded": True} and spent(file) == 10_000 + CALLS_COST


def test_the_cap_is_independent_of_the_global_limits_switch(tmp_path):
    file, app = chat_app(tmp_path, deepseek_daily_micro_usd=10_000, global_limits_enabled=False)
    try:
        with TestClient(app) as client:
            owner = client.post("/v1/demo-session").json()["id"]
            chat = client.post("/v1/conversations").json()["id"]
            headers = add_turn_session(file, chat, owner)
            set_spent(file, 10_000)
            assert start(client, headers, "r1").status_code == 429
    finally:
        budget.set_global_limits(True)


def test_with_the_budget_switched_off_nothing_is_counted_or_refused(tmp_path):
    file, app = chat_app(tmp_path, deepseek_budget_enabled=False, deepseek_daily_micro_usd=10_000)
    with TestClient(app) as client:
        owner = client.post("/v1/demo-session").json()["id"]
        chat = client.post("/v1/conversations").json()["id"]
        headers = add_turn_session(file, chat, owner)
        set_spent(file, 99_999)
        started = start(client, headers, "r1")
        assert started.status_code == 200, started.text
        client.post(
            "/internal/agent/turn/metrics",
            headers=headers,
            json={"turn_id": started.json()["turn_id"], "usage_calls": CALLS},
        )
        assert spent(file) == 99_999


def test_recorded_spend_is_never_refused_and_may_pass_the_limit(tmp_path):
    async def run():
        engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'spend.db'}")
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        try:
            async with sessions() as db, db.begin():
                await budget.record_spend(db, "deepseek", 700)
                await budget.record_spend(db, "deepseek", 0)
                await budget.record_spend(db, "deepseek", 10**6)
            async with sessions() as db:
                with pytest.raises(ValueError, match="DAILY_BUDGET_EXHAUSTED"):
                    await budget.reserve_in_transaction(db, "deepseek", units=1, limit=1_000)
        finally:
            await engine.dispose()

    asyncio.run(run())
    assert spent(tmp_path / "spend.db") == 1_000_700
    assert budget.spent_out(None, 1) is False and budget.spent_out(5, 5) is True and budget.spent_out(4, 5) is False
