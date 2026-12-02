"""Compare two PostgreSQL databases table by table after a dump and restore.

Reads the two URLs from the environment (``SOURCE_DATABASE_URL`` and ``TARGET_DATABASE_URL`` by default) so neither
is ever typed on a command line or printed. For every table in the schema it compares the row count and an md5 over
the rows' text sorted, and for every sequence its ``last_value``. Only names, counts and match flags are printed.
Exits 0 when everything matches, 1 on any difference, 2 on a usage error.

    uv run python scripts/compare_databases.py [--schema public]
"""

import argparse
import asyncio
import os
import sys
from dataclasses import dataclass

import asyncpg


def libpq_url(url: str) -> str:
    """The URL asyncpg.connect accepts: no SQLAlchemy driver suffix, libpq's ``sslmode`` instead of ``ssl``."""
    scheme, separator, rest = url.partition("://")
    if not separator:
        raise ValueError("not a database URL")
    if scheme not in {"postgres", "postgresql", "postgresql+asyncpg"}:
        raise ValueError("not a PostgreSQL URL")
    address, question, query = rest.partition("?")
    if question:
        query = "&".join(f"sslmode={part[4:]}" if part.startswith("ssl=") else part for part in query.split("&"))
    return f"postgresql://{address}{question}{query}"


@dataclass(frozen=True)
class Snapshot:
    tables: dict[str, tuple[int, str]]
    sequences: dict[str, int | None]


async def snapshot(url: str, schema: str) -> Snapshot:
    connection = await asyncpg.connect(libpq_url(url), timeout=30)
    try:
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            names = [
                row["tablename"]
                for row in await connection.fetch(
                    "select tablename from pg_tables where schemaname = $1 order by tablename", schema
                )
            ]
            tables = {}
            for name in names:
                qualified = f"{_quote(schema)}.{_quote(name)}"
                row = await connection.fetchrow(
                    "select count(*) as rows, md5(coalesce(string_agg(line, E'\\n' order by line), '')) as digest"
                    f" from (select t::text as line from {qualified} t) lines"
                )
                tables[name] = (row["rows"], row["digest"])
            sequences = {
                row["sequencename"]: row["last_value"]
                for row in await connection.fetch(
                    "select sequencename, last_value from pg_sequences where schemaname = $1 order by sequencename",
                    schema,
                )
            }
        return Snapshot(tables, sequences)
    finally:
        await connection.close()


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def compare(source: Snapshot, target: Snapshot) -> tuple[list[str], bool]:
    lines, equal = [], True
    for name in sorted(source.tables.keys() | target.tables.keys()):
        left, right = source.tables.get(name), target.tables.get(name)
        same = left == right
        equal &= same
        counts = f"{left[0] if left else '-'} / {right[0] if right else '-'}"
        lines.append(f"table    {name:40} {counts:>17}  {'ok' if same else 'DIFFERENT'}")
    for name in sorted(source.sequences.keys() | target.sequences.keys()):
        left, right = source.sequences.get(name, "-"), target.sequences.get(name, "-")
        same = name in source.sequences and name in target.sequences and left == right
        equal &= same
        lines.append(f"sequence {name:40} {f'{left} / {right}':>17}  {'ok' if same else 'DIFFERENT'}")
    return lines, equal


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--schema", default="public")
    parser.add_argument("--source-env", default="SOURCE_DATABASE_URL")
    parser.add_argument("--target-env", default="TARGET_DATABASE_URL")
    args = parser.parse_args(argv)
    urls = [os.environ.get(args.source_env), os.environ.get(args.target_env)]
    if not all(urls):
        print(f"set {args.source_env} and {args.target_env}", file=sys.stderr)
        return 2
    source, target = await asyncio.gather(*(snapshot(url, args.schema) for url in urls))
    lines, equal = compare(source, target)
    print("\n".join(lines))
    print("ALL EQUAL" if equal else "DIFFERENCES FOUND")
    return 0 if equal else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
