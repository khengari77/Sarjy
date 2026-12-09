"""/readyz is the uptime monitor's database check: 200 only when the database answers."""

from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient


def test_ready_when_the_database_answers(tmp_path):
    settings = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path}/ready.db")
    with TestClient(create_app(settings)) as client:
        response = client.get("/readyz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["cache-control"] == "no-store"


def test_not_ready_when_the_database_is_unreachable():
    # Nothing listens on port 1; the lifespan is skipped so startup never touches the database.
    settings = Settings(_env_file=None, database_url="postgresql+asyncpg://sarjy:unused@127.0.0.1:1/sarjy")
    client = TestClient(create_app(settings))
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "database_unavailable"}
    assert client.get("/healthz").status_code == 200


def test_ready_needs_no_web_service_secret(tmp_path):
    settings = Settings(
        _env_file=None,
        development_protected=True,
        web_service_secret="independent-secret",
        database_url=f"sqlite+aiosqlite:///{tmp_path}/ready.db",
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/readyz").status_code == 200
