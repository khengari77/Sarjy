"""A platform-issued Postgres URL works as DATABASE_URL without hand editing."""

import pytest
from app.config import Settings, async_database_url


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("postgres://u:p@db.internal:5432/sarjy", "postgresql+asyncpg://u:p@db.internal:5432/sarjy"),
        ("postgresql://u:p@db:5432/sarjy", "postgresql+asyncpg://u:p@db:5432/sarjy"),
        ("postgresql+asyncpg://u:p@db:5432/sarjy", "postgresql+asyncpg://u:p@db:5432/sarjy"),
        ("postgres://u:p@db/sarjy?sslmode=require", "postgresql+asyncpg://u:p@db/sarjy?ssl=require"),
        (
            "postgresql://u:p@db/sarjy?application_name=api&sslmode=verify-full",
            "postgresql+asyncpg://u:p@db/sarjy?application_name=api&ssl=verify-full",
        ),
        ("sqlite+aiosqlite:///./sarjy.db", "sqlite+aiosqlite:///./sarjy.db"),
        ("mysql://u:p@db/sarjy", "mysql://u:p@db/sarjy"),
    ],
)
def test_postgres_urls_take_the_asyncpg_form_and_everything_else_is_unchanged(given, expected):
    assert async_database_url(given) == expected


def test_settings_normalize_the_environment_value(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@db:5432/sarjy?sslmode=require")
    assert Settings(_env_file=None).database_url == "postgresql+asyncpg://u:p@db:5432/sarjy?ssl=require"
