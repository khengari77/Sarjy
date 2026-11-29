"""One-off database latency diagnostic: pooler against a direct connection.

Enabled only when ``DIAG_DIRECT_DATABASE_URL`` is set. It logs timings and failure classes only: a
connection string, host or password is never written anywhere. Remove the variable when the numbers are in.
"""

import asyncio
import os
import statistics
import time

from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.timing import timing_logger

DIRECT_URL_VARIABLE = "DIAG_DIRECT_DATABASE_URL"
SELECTS = 10
CONNECT_TIMEOUT_SECONDS = 15
# A dedicated INFO logger: uvicorn leaves ordinary app loggers at WARNING, which would drop these lines.
logger = timing_logger("sarjy.db_diag")


def _summary(values: list[float]) -> str:
    ordered = sorted(values)
    return f"p50={statistics.median(ordered):.1f} min={ordered[0]:.1f} max={ordered[-1]:.1f}"


async def measure(label: str, url: str) -> None:
    """Time a fresh connection and ``SELECT 1`` round trips without a transaction (one network trip each)."""
    engine = create_async_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        started = time.perf_counter()
        async with asyncio.timeout(CONNECT_TIMEOUT_SECONDS):
            connection = await engine.connect()
        connect_ms = (time.perf_counter() - started) * 1000
        try:
            times = []
            for _ in range(SELECTS):
                begun = time.perf_counter()
                await connection.execute(text("select 1"))
                times.append((time.perf_counter() - begun) * 1000)
        finally:
            await connection.close()
        logger.info("db_diag %s connect_ms=%.0f select1_ms %s", label, connect_ms, _summary(times))
    except Exception as exc:  # the class only: the message can carry the host
        logger.info("db_diag %s FAILED %s", label, type(exc).__name__)
    finally:
        await engine.dispose()


async def run_diagnostic(pooler_url: str, direct_url: str) -> None:
    """Pooler first, direct next, pooler again, so a warm-up effect shows."""
    await measure("pooler", pooler_url)
    await measure("direct", direct_url)
    await measure("pooler_again", pooler_url)


def diagnostic_task(engine, environ=os.environ):
    direct = environ.get(DIRECT_URL_VARIABLE, "").strip()
    if not direct or engine.url.get_backend_name() == "sqlite":
        return None
    try:
        make_url(direct)
    except Exception:
        logger.info("db_diag skipped: %s is not a database URL", DIRECT_URL_VARIABLE)
        return None
    return asyncio.create_task(run_diagnostic(engine.url.render_as_string(hide_password=False), direct))
