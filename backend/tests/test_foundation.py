from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from quant_workbench.config import Settings
from quant_workbench.main import create_app


def migration_config(url):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["database_url"] = url
    return config


def test_readiness_requires_migration_and_recovers(tmp_path):
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    app = create_app(Settings(database_url=url, _env_file=None))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/health/live").status_code == 200
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 503
        assert response.json()["code"] == "DATABASE_NOT_READY"
        assert str(tmp_path) not in response.text
        command.upgrade(migration_config(url), "head")
        response = client.get("/api/v1/health/ready")
        assert response.status_code == 200
        assert response.json()["mode"] == "local-research"
        assert response.headers["X-Request-ID"]


def test_migration_round_trip_and_schema_mismatch(tmp_path):
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    config = migration_config(url)
    command.upgrade(config, "head")
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert "workspace_metadata" in inspect(engine).get_table_names()
    command.downgrade(config, "base")
    assert "workspace_metadata" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(text("UPDATE alembic_version SET version_num='unsupported'"))
    with TestClient(create_app(Settings(database_url=url, _env_file=None)), base_url="http://localhost") as client:
        assert client.get("/api/v1/health/ready").status_code == 503
        assert client.get("/api/v1/health/live", headers={"host": "attacker.example"}).status_code == 400
    engine.dispose()


def test_environment_configuration(monkeypatch):
    monkeypatch.setenv("QW_APP_NAME", "Test workbench")
    assert Settings(_env_file=None).app_name == "Test workbench"

