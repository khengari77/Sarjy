"""The turn-latency report reads metric windows and summarizes them without writing."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

from app.infrastructure.database import Base, Conversation, Identity, Turn, TurnMetric
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import create_async_engine

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import turn_latency_report as report  # noqa: E402


def test_percentile_uses_linear_interpolation() -> None:
    values = [100, 200, 300, 400]

    assert report.percentile(values, 50) == 250
    assert report.percentile(values, 95) == 385
    assert report.percentile(values, 99) == 397
    assert report.percentile([42], 95) == 42


def test_percentile_rejects_empty_values_and_bad_quantiles() -> None:
    for values, quantile in (([], 50), ([1], -1), ([1], 101)):
        try:
            report.percentile(values, quantile)
        except ValueError:
            continue
        raise AssertionError("percentile should reject invalid input")


def test_summarize_skips_nulls_and_collects_numeric_stages() -> None:
    rows = [
        {
            "ttfa_ms": 100,
            "eot_ms": None,
            "stt_ms": 10,
            "tts_ttfb_ms": 40,
            "usage": {"stages": {"turn_start_ms": 5, "not_a_number": "x"}},
        },
        {
            "ttfa_ms": 300,
            "eot_ms": None,
            "stt_ms": None,
            "tts_ttfb_ms": 60,
            "usage": {"stages": {"turn_start_ms": 15, "command_ms": 20}},
        },
    ]

    stats = {item.metric: item for item in report.summarize(rows)}

    assert list(stats) == ["ttfa_ms", "eot_ms", "stt_ms", "tts_ttfb_ms", "command_ms", "turn_start_ms"]
    assert (stats["ttfa_ms"].n, stats["ttfa_ms"].p50) == (2, 200)
    assert (stats["eot_ms"].n, stats["eot_ms"].p50) == (0, None)
    assert (stats["stt_ms"].n, stats["stt_ms"].p50) == (1, 10)
    assert (stats["command_ms"].n, stats["command_ms"].p50) == (1, 20)
    assert (stats["turn_start_ms"].n, stats["turn_start_ms"].p50) == (2, 10)
    assert "not_a_number" not in stats


def _create_database(path: Path, rows: list[dict[str, object]]) -> str:
    url = f"sqlite+aiosqlite:///{path}"

    async def create() -> None:
        engine = create_async_engine(url)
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
            for row in rows:
                await connection.execute(
                    insert(Turn).values(
                        id=row["id"],
                        conversation_id="c1",
                        request_id=row["id"],
                        role="user",
                        text="hi",
                        status="completed",
                        created_at=row["created_at"],
                    )
                )
                await connection.execute(
                    insert(TurnMetric).values(
                        id=f"m-{row['id']}",
                        turn_id=row["id"],
                        stt_ms=row.get("stt_ms"),
                        eot_ms=row.get("eot_ms"),
                        llm_ttft_ms=row.get("llm_ttft_ms"),
                        tts_ttfb_ms=row.get("tts_ttfb_ms"),
                        ttfa_ms=row.get("ttfa_ms"),
                        usage={"stages": {"turn_start_ms": int(str(row["id"])[1:])}},
                    )
                )
        await engine.dispose()

    asyncio.run(create())
    return url


ROWS = [
    {"id": "t1", "created_at": "2026-11-01T10:00:00+00:00", "ttfa_ms": 100},
    {"id": "t2", "created_at": "2026-11-02T10:00:00+00:00", "ttfa_ms": 200},
    {"id": "t3", "created_at": "2026-11-03T10:00:00+00:00", "ttfa_ms": 300},
]


def test_collect_honours_since_until_and_last(tmp_path) -> None:
    url = _create_database(tmp_path / "metrics.db", ROWS)

    since = asyncio.run(report.collect(url, since="2026-11-02T00:00:00+00:00"))
    until = asyncio.run(report.collect(url, until="2026-11-02T10:00:00+00:00"))
    last = asyncio.run(report.collect(url, last=2))

    assert [row["ttfa_ms"] for row in since] == [200, 300]
    assert [row["ttfa_ms"] for row in until] == [100, 200]
    assert [row["ttfa_ms"] for row in last] == [300, 200]


def test_main_prints_json_for_a_window(tmp_path, monkeypatch, capsys) -> None:
    url = _create_database(tmp_path / "metrics.db", ROWS)
    monkeypatch.setenv("DATABASE_URL", url)

    assert report.main(["--json", "--last", "2"]) == 0

    payload = json.loads(capsys.readouterr().out)
    metrics = {item["metric"]: item for item in payload["metrics"]}
    assert payload["last"] == 2
    assert metrics["ttfa_ms"]["n"] == 2
    assert metrics["ttfa_ms"]["p50"] == 250
    assert metrics["turn_start_ms"]["n"] == 2


def test_main_without_database_url_returns_2(monkeypatch, capsys) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    assert report.main([]) == 2
    assert "DATABASE_URL is not set" in capsys.readouterr().err


def test_main_compares_two_windows_side_by_side(tmp_path, monkeypatch, capsys) -> None:
    url = _create_database(tmp_path / "metrics.db", ROWS)
    monkeypatch.setenv("DATABASE_URL", url)
    window = ["--since", "2026-11-03T00:00:00", "--until", "2026-11-03T23:59:59"]
    against = ["--against-since", "2026-11-01T00:00:00", "--against-until", "2026-11-02T23:59:59"]

    assert report.main([*window, *against]) == 0
    lines = capsys.readouterr().out.splitlines()
    ttfa = next(line for line in lines if line.startswith("ttfa_ms")).split()
    assert lines[1].startswith("against: since 2026-11-01T00:00:00+00:00")
    # This window: one turn at 300. The second window: 100 and 200, p50 150. 300 is +100% against 150.
    assert ttfa == ["ttfa_ms", "1", "300.0", "300.0", "2", "150.0", "195.0", "+100%"]

    assert report.main(["--json", *window, *against]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {item["metric"]: item["p50"] for item in payload["metrics"]}["ttfa_ms"] == 300
    assert {item["metric"]: item["p50"] for item in payload["against"]["metrics"]}["ttfa_ms"] == 150


def test_main_refuses_a_comparison_with_last(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "sqlite+aiosqlite://")

    try:
        report.main(["--last", "5", "--against-since", "2026-11-01T00:00:00"])
    except SystemExit as exit_:
        assert exit_.code == 2
    else:
        raise AssertionError("--last with --against-since should be refused")
