"""The database move's checker sees every row, every table and every sequence (runs against disposable Postgres)."""

import asyncio
import os
import runpy
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import asyncpg
import pytest

URL = os.environ.get("TEST_POSTGRES_URL")
SCRIPT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare_databases.py"))


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgresql+asyncpg://u:p@db:5432/x?ssl=require", "postgresql://u:p@db:5432/x?sslmode=require"),
        (
            "postgres://u:p@db/x?sslmode=require&application_name=a",
            "postgresql://u:p@db/x?sslmode=require&application_name=a",
        ),
        ("postgresql://u:p@db/x", "postgresql://u:p@db/x"),
    ],
)
def test_urls_take_the_form_asyncpg_connect_accepts(given, expected):
    assert SCRIPT["libpq_url"](given) == expected


@pytest.mark.parametrize("url", ["sqlite+aiosqlite:///x.db", "no-scheme"])
def test_non_postgres_urls_are_refused(url):
    with pytest.raises(ValueError):
        SCRIPT["libpq_url"](url)


@pytest.mark.skipif(not URL, reason="TEST_POSTGRES_URL requires disposable PostgreSQL")
def test_equal_copies_pass_and_any_changed_row_table_or_sequence_fails(monkeypatch, capsys):
    source, target = f"cmp_{uuid4().hex[:8]}", f"cmp_{uuid4().hex[:8]}"
    dsn = SCRIPT["libpq_url"](URL)

    async def run(sql):
        connection = await asyncpg.connect(dsn)
        try:
            await connection.execute(sql)
        finally:
            await connection.close()

    async def create(schema):
        await run(
            f"create schema {schema};"
            f"create table {schema}.notes (id serial primary key, body text, score double precision);"
            f"insert into {schema}.notes (body, score) values ('a', 1.5), (null, 2), ('c''s', -0.25);"
            f"create table {schema}.empty (id int primary key);"
        )

    def check(argv):
        monkeypatch.setenv("CMP_SOURCE", URL)
        monkeypatch.setenv("CMP_TARGET", URL)
        code = asyncio.run(SCRIPT["main"](["--source-env", "CMP_SOURCE", "--target-env", "CMP_TARGET", *argv]))
        return code, capsys.readouterr().out

    async def snapshots():
        return await asyncio.gather(SCRIPT["snapshot"](URL, source), SCRIPT["snapshot"](URL, target))

    asyncio.run(create(source))
    asyncio.run(create(target))
    try:
        left, right = asyncio.run(snapshots())
        assert SCRIPT["compare"](left, right)[1] is True
        assert left.tables["notes"][0] == 3 and left.sequences == {"notes_id_seq": 3}

        asyncio.run(run(f"update {target}.notes set body = 'b' where body is null"))
        lines, equal = SCRIPT["compare"](*asyncio.run(snapshots()))
        assert not equal and any("notes" in line and "DIFFERENT" in line for line in lines)

        asyncio.run(
            run(f"update {target}.notes set body = null where body = 'b'; select setval('{target}.notes_id_seq', 9)")
        )
        lines, equal = SCRIPT["compare"](*asyncio.run(snapshots()))
        assert not equal and any("notes_id_seq" in line and "DIFFERENT" in line for line in lines)

        asyncio.run(run(f"select setval('{target}.notes_id_seq', 3); create index notes_body on {target}.notes (body)"))
        lines, equal = SCRIPT["compare"](*asyncio.run(snapshots()))
        assert not equal, "an index missing from one copy must fail even when every row matches"
        assert [line.split()[:2] for line in lines if "DIFFERENT" in line] == [["schema", "notes"]]

        asyncio.run(run(f"drop index {target}.notes_body; alter table {target}.notes alter column score set not null"))
        assert not SCRIPT["compare"](*asyncio.run(snapshots()))[1], "a changed column definition must fail"

        asyncio.run(run(f"alter table {target}.notes alter column score drop not null; drop table {target}.empty"))
        lines, equal = SCRIPT["compare"](*asyncio.run(snapshots()))
        assert not equal and any("empty" in line and "DIFFERENT" in line for line in lines)

        code, out = check(["--schema", source])
        assert code == 0 and out.strip().endswith("ALL EQUAL")
        password = urlsplit(URL).password
        assert password and password not in out
    finally:
        asyncio.run(run(f"drop schema {source} cascade; drop schema {target} cascade"))
