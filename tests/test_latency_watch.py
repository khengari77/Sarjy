"""The latency watch: per-stage samples, the drift rule, its daily windows and the logged result."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path

import pytest
from app.config import Settings
from app.domain.latency_watch import (
    Drift,
    drift_windows,
    find_drifts,
    metric_values,
    seconds_until_utc_hour,
)
from app.infrastructure.database import Base, Conversation, Identity, Turn, TurnMetric
from app.main import _latency_watch_task
from app.services.latency_watch import check_drift, latency_watch_loop, run_check
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

NOW = datetime(2026, 12, 8, 4, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _captured_logger(monkeypatch):
    # The watch logs through its own handler (uvicorn leaves app loggers at WARNING); let caplog see it too.
    monkeypatch.setattr(logging.getLogger("sarjy.latency_watch"), "propagate", True)


def _rows(stage: str, value: float, count: int) -> list[dict[str, object]]:
    return [{"usage": {"stages": {stage: value}}} for _ in range(count)]


def test_samples_skip_booleans_nulls_and_text_and_add_prompt_tokens() -> None:
    rows = [
        {
            "ttfa_ms": 900,
            "eot_ms": None,
            "usage": {
                "stages": {
                    "speculation_used": True,
                    "command_ms": "fast",
                    "prompt_cache_hit_tokens": 1200,
                    "prompt_cache_miss_tokens": 150,
                }
            },
        },
        # A driver that returns the JSON column as text, and a turn with only one of the two token counts.
        {"ttfa_ms": False, "usage": '{"stages": {"model_first_chunk_ms": 600, "prompt_cache_hit_tokens": 900}}'},
    ]

    values = metric_values(rows)

    assert values["ttfa_ms"] == [900]
    assert values["eot_ms"] == []
    assert "speculation_used" not in values
    assert "command_ms" not in values
    assert values["model_first_chunk_ms"] == [600]
    assert values["prompt_tokens"] == [1350]


def test_an_empty_window_drifts_nothing() -> None:
    assert find_drifts([], []) == ()
    assert find_drifts([], _rows("model_first_chunk_ms", 500, 40)) == ()


def test_a_stage_25_percent_slower_drifts_and_24_percent_does_not() -> None:
    baseline = _rows("model_first_chunk_ms", 1000, 40)

    drifts = find_drifts(_rows("model_first_chunk_ms", 1250, 40), baseline)
    assert drifts == (Drift("model_first_chunk_ms", 1250, 1000, 40, 40),)
    assert find_drifts(_rows("model_first_chunk_ms", 1240, 40), baseline) == ()


def test_both_windows_need_30_turns_with_the_stage() -> None:
    slow = _rows("command_ms", 900, 30)
    usual = _rows("command_ms", 300, 30)

    assert len(find_drifts(slow, usual)) == 1
    assert find_drifts(slow[:29], usual) == ()
    assert find_drifts(slow, usual[:29]) == ()


def test_a_small_stage_needs_50_ms_more_not_only_a_percentage() -> None:
    assert find_drifts(_rows("turn_start_db_ms", 30, 40), _rows("turn_start_db_ms", 12, 40)) == ()
    assert len(find_drifts(_rows("turn_start_db_ms", 62, 40), _rows("turn_start_db_ms", 12, 40))) == 1


def test_faster_stages_and_unwatched_keys_never_drift() -> None:
    assert find_drifts(_rows("ttfa_ms", 900, 40), _rows("ttfa_ms", 1400, 40)) == ()
    assert find_drifts(_rows("prompt_cache_miss_tokens", 900, 40), _rows("prompt_cache_miss_tokens", 100, 40)) == ()
    assert find_drifts(_rows("t_tts_first_ms", 3000, 40), _rows("t_tts_first_ms", 1000, 40)) == ()


def test_drift_line_names_the_stage_both_medians_and_the_day() -> None:
    line = Drift("model_first_chunk_ms", 887, 564, 112, 800).log_line("2026-12-07")

    assert line == (
        "LATENCY_DRIFT stage=model_first_chunk_ms now=887 baseline=564 slower=57% n_now=112 n_baseline=800 day=2026-12-07"
    )
    assert "slower=new" in Drift("provider_connect_ms", 80, 0, 40, 40).log_line("2026-12-07")


def test_windows_are_yesterday_in_utc_against_the_week_before() -> None:
    windows = drift_windows(datetime(2026, 12, 8, 7, 30, tzinfo=UTC))

    assert windows.baseline_start == "2026-11-30T00:00:00+00:00"
    assert windows.recent_start == "2026-12-07T00:00:00+00:00"
    assert windows.end == "2026-12-08T00:00:00+00:00"
    assert windows.day == "2026-12-07"
    # Stored created_at values compare as text with these bounds, fractional seconds included.
    assert windows.recent_start <= "2026-12-07T00:00:00.000001+00:00" < windows.end
    assert windows.recent_start > "2026-12-06T23:59:59.999999+00:00"


def test_the_check_waits_for_the_next_hour_in_utc() -> None:
    assert seconds_until_utc_hour(datetime(2026, 12, 8, 3, 30, tzinfo=UTC), 4) == 1800
    assert seconds_until_utc_hour(datetime(2026, 12, 8, 4, 0, tzinfo=UTC), 4) == 86400
    assert seconds_until_utc_hour(datetime(2026, 12, 8, 5, 0, tzinfo=UTC), 4) == 82800


def _database(path: Path, turns: list[tuple[str, int]]) -> str:
    """A SQLite database with one metric row per (created_at, model_first_chunk_ms); returns its URL."""
    url = f"sqlite+aiosqlite:///{path}"

    async def create() -> None:
        engine = create_async_engine(url)
        try:
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
                await connection.execute(
                    insert(Identity).values(id="o1", token_hash="h", expires_at="2030-01-01T00:00:00+00:00")
                )
                await connection.execute(
                    insert(Conversation).values(
                        id="c1", owner_id="o1", title="t", revision=0, created_at="2026-11-01T00:00:00+00:00"
                    )
                )
                for index, (created_at, first_chunk) in enumerate(turns):
                    await connection.execute(
                        insert(Turn).values(
                            id=f"t{index}",
                            conversation_id="c1",
                            request_id=f"r{index}",
                            role="user",
                            text="hi",
                            status="completed",
                            created_at=created_at,
                        )
                    )
                    await connection.execute(
                        insert(TurnMetric).values(
                            id=f"m{index}",
                            turn_id=f"t{index}",
                            ttfa_ms=1200,
                            usage={"stages": {"model_first_chunk_ms": first_chunk}},
                        )
                    )
        finally:
            await engine.dispose()

    asyncio.run(create())
    return url


def _with_sessions[T](url: str, use: Callable[[async_sessionmaker], Awaitable[T]]) -> T:
    """Run ``use`` with a session factory in one event loop, disposing the engine before the loop closes."""

    async def run() -> T:
        engine = create_async_engine(url)
        try:
            return await use(async_sessionmaker(engine, expire_on_commit=False))
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _week(first_chunk: int, recent_first_chunk: int) -> list[tuple[str, int]]:
    baseline = [
        (f"2026-12-0{day}T10:00:{second:02d}.5+00:00", first_chunk) for day in (1, 3, 6) for second in range(12)
    ]
    recent = [(f"2026-12-07T{hour:02d}:30:00.25+00:00", recent_first_chunk) for hour in range(0, 24)]
    recent += [(f"2026-12-07T23:59:{second:02d}.9+00:00", recent_first_chunk) for second in range(10)]
    # Outside both windows: today's turns and a turn from before the baseline week.
    outside = [("2026-12-08T01:00:00+00:00", 5000), ("2026-11-29T23:59:59.9+00:00", 5000)]
    return baseline + recent + outside


def test_check_reads_yesterday_against_the_week_before(tmp_path) -> None:
    url = _database(tmp_path / "watch.db", _week(564, 887))

    day, drifts = _with_sessions(url, lambda sessions: check_drift(sessions, NOW))

    assert day == "2026-12-07"
    assert drifts == (Drift("model_first_chunk_ms", 887, 564, 34, 36),)


def test_a_slow_day_logs_one_error_line_per_stage(tmp_path, caplog) -> None:
    url = _database(tmp_path / "watch.db", _week(564, 887))

    _with_sessions(url, lambda sessions: run_check(sessions, NOW))

    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert [record.getMessage() for record in errors] == [
        "LATENCY_DRIFT stage=model_first_chunk_ms now=887 baseline=564 slower=57% n_now=34 n_baseline=36 day=2026-12-07"
    ]


def test_a_usual_day_logs_one_info_line_and_no_error(tmp_path, caplog) -> None:
    url = _database(tmp_path / "watch.db", _week(564, 600))

    assert _with_sessions(url, lambda sessions: run_check(sessions, NOW)) == ()

    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert "latency watch day=2026-12-07 no stage drifted" in caplog.text


def test_a_failed_read_is_logged_and_never_raised(tmp_path, caplog) -> None:
    # No tables: the SELECT fails.
    url = f"sqlite+aiosqlite:///{tmp_path / 'empty.db'}"

    assert _with_sessions(url, lambda sessions: run_check(sessions, NOW)) == ()

    assert "latency watch check failed" in caplog.text
    assert "LATENCY_DRIFT" not in caplog.text


def test_the_loop_checks_once_at_the_hour_and_stops_when_cancelled(tmp_path, monkeypatch, caplog) -> None:
    url = _database(tmp_path / "watch.db", _week(564, 887))
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr("app.services.latency_watch.asyncio.sleep", fake_sleep)

    clock = lambda: datetime(2026, 12, 8, 3, 0, tzinfo=UTC)  # noqa: E731 - a fixed clock
    with pytest.raises(asyncio.CancelledError):
        _with_sessions(url, lambda sessions: latency_watch_loop(sessions, clock=clock))

    assert sleeps == [3600, 3600]
    assert caplog.text.count("LATENCY_DRIFT") == 1


def test_the_switch_is_off_by_default_and_starts_one_task_when_on(tmp_path) -> None:
    url = _database(tmp_path / "watch.db", [])
    assert Settings(_env_file=None).latency_watch_enabled is False

    async def start(sessions: async_sessionmaker) -> tuple[object, object]:
        off = _latency_watch_task(Settings(_env_file=None), sessions)
        on = _latency_watch_task(Settings(_env_file=None, latency_watch_enabled=True), sessions)
        assert on is not None
        on.cancel()
        with pytest.raises(asyncio.CancelledError):
            await on
        return off, on

    off, on = _with_sessions(url, start)
    assert off is None
    assert on is not None
