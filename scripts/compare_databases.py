"""Compare two PostgreSQL databases table by table after a dump and restore.

Reads the two URLs from the environment (``SOURCE_DATABASE_URL`` and ``TARGET_DATABASE_URL`` by default) so neither
is ever typed on a command line or printed. For every table in the schema it compares the row count, an md5 over the
rows' text sorted, and a fingerprint of its definition (columns with types, nullability and defaults; indexes;
constraints; triggers; row-level security), and for every sequence its ``last_value``. Only names, counts and match flags are printed.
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


# Session settings that change how a row renders as text; pinned so two servers render equal data the same way.
TEXT_SETTINGS = {"TimeZone": "UTC", "DateStyle": "ISO, MDY", "IntervalStyle": "postgres", "extra_float_digits": "1"}

# One line per definition item of a table, schema-qualified names stripped so equal tables in different schemas
# fingerprint alike. $1 is the schema, $2 the table.
DEFINITION_SQL = """
with target as (
    select c.oid, n.nspname
    from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname = $1 and c.relname = $2
)
select coalesce(string_agg(line, E'\\n' order by line collate "C"), '')
from (select replace(item, quote_ident(t.nspname) || '.', '') as line
from target t, lateral (
    select format('column %s %s %s %s', a.attname, format_type(a.atttypid, a.atttypmod),
                  case when a.attnotnull then 'not null' else 'null' end,
                  coalesce(pg_get_expr(d.adbin, d.adrelid), '')) as item
    from pg_attribute a left join pg_attrdef d on d.adrelid = a.attrelid and d.adnum = a.attnum
    where a.attrelid = t.oid and a.attnum > 0 and not a.attisdropped
    union all
    select format('index %s', pg_get_indexdef(i.indexrelid)) from pg_index i where i.indrelid = t.oid
    union all
    select format('constraint %s %s', co.conname, pg_get_constraintdef(co.oid))
    from pg_constraint co where co.conrelid = t.oid
    union all
    select format('trigger %s', pg_get_triggerdef(tg.oid)) from pg_trigger tg where tg.tgrelid = t.oid and not tg.tgisinternal
    union all
    select format('rls %s %s', c.relrowsecurity, c.relforcerowsecurity) from pg_class c where c.oid = t.oid
) items) lines
"""


@dataclass(frozen=True)
class Snapshot:
    tables: dict[str, tuple[int, str]]
    definitions: dict[str, str]
    sequences: dict[str, int | None]


async def snapshot(url: str, schema: str) -> Snapshot:
    connection = await asyncpg.connect(libpq_url(url), timeout=30, server_settings=TEXT_SETTINGS)
    try:
        async with connection.transaction(isolation="repeatable_read", readonly=True):
            # A role that neither owns the tables nor bypasses row-level security must fail, not see fewer rows.
            await connection.execute("set local row_security = off")
            names = [
                row["tablename"]
                for row in await connection.fetch(
                    "select tablename from pg_tables where schemaname = $1 order by tablename", schema
                )
            ]
            tables, definitions = {}, {}
            for name in names:
                qualified = f"{_quote(schema)}.{_quote(name)}"
                row = await connection.fetchrow(
                    "select count(*) as rows,"
                    " md5(coalesce(string_agg(line, E'\\n' order by line collate \"C\"), '')) as digest"
                    f" from (select t::text as line from {qualified} t) lines"
                )
                tables[name] = (row["rows"], row["digest"])
                definitions[name] = await connection.fetchval(DEFINITION_SQL, schema, name)
            sequences = {
                row["sequencename"]: row["last_value"]
                for row in await connection.fetch(
                    "select sequencename, last_value from pg_sequences where schemaname = $1 order by sequencename",
                    schema,
                )
            }
        return Snapshot(tables, definitions, sequences)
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
    for name in sorted(source.definitions.keys() | target.definitions.keys()):
        same = name in source.definitions and source.definitions.get(name) == target.definitions.get(name)
        equal &= same
        lines.append(f"schema   {name:40} {'':>17}  {'ok' if same else 'DIFFERENT'}")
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
