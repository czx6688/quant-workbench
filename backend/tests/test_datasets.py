from datetime import datetime
from hashlib import sha256

import pytest
from alembic import command
from workbench_client import AuthenticatedClient as TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from quant_workbench.config import Settings
from quant_workbench.data.contracts import Dataset, SyntheticSpec
from quant_workbench.data.provider import SyntheticProvider
from quant_workbench.data.synthetic import generate
from quant_workbench.infrastructure.datasets import DatasetRepository, SnapshotCorruptError, canonical_payload
from quant_workbench.main import create_app
from test_foundation import migration_config


def test_deterministic_generation_and_seed_change():
    spec = SyntheticSpec(sessions=5, instruments=2)
    first = generate(spec)
    assert canonical_payload(first) == canonical_payload(generate(spec))
    assert first.bars != generate(spec.model_copy(update={"seed": 43})).bars
    assert len(first.bars) == 10
    assert all(day.weekday() < 5 for day in first.calendar)
    assert all(item.symbol.startswith("SYN") for item in first.instruments)


@pytest.mark.parametrize("mutation", ["ohlc", "duplicate", "missing", "future_time", "real_flag"])
def test_contract_rejects_invalid_data(mutation):
    payload = generate(SyntheticSpec(sessions=2, instruments=1)).model_dump(mode="json")
    if mutation == "ohlc":
        payload["bars"][0]["low_cents"] = 999999
    elif mutation == "duplicate":
        payload["bars"][1] = payload["bars"][0]
    elif mutation == "missing":
        payload["bars"].pop()
    elif mutation == "future_time":
        payload["bars"][0]["available_at"] = "2024-01-02T09:00:00+08:00"
    else:
        payload["is_synthetic"] = False
    with pytest.raises(ValidationError):
        Dataset.model_validate(payload)


def test_provider_enforces_data_availability():
    provider = SyntheticProvider(generate(SyntheticSpec(sessions=2, instruments=1)))
    assert provider.history("SYN0001", datetime.fromisoformat("2024-01-02T15:59:59+08:00")) == ()
    assert len(provider.history("SYN0001", datetime.fromisoformat("2024-01-02T16:00:00+08:00"))) == 1
    with pytest.raises(ValueError):
        provider.history("SYN0001", datetime(2024, 1, 3))
    with pytest.raises(KeyError):
        provider.history("UNKNOWN", datetime.fromisoformat("2024-01-02T16:00:00+08:00"))


def test_snapshot_idempotency_integrity_and_api(tmp_path):
    url = f"sqlite:///{(tmp_path / 'data.db').as_posix()}"
    command.upgrade(migration_config(url), "head")
    engine = create_engine(url)
    repo = DatasetRepository(engine)
    dataset = generate(SyntheticSpec(sessions=3, instruments=2))
    identity = repo.save(dataset)
    created = repo.describe(identity)["created_at"]
    assert repo.save(dataset) == identity
    assert repo.describe(identity)["created_at"] == created
    assert identity == sha256(canonical_payload(dataset).encode()).hexdigest()
    assert repo.get(identity)[0] == dataset
    with TestClient(create_app(Settings(database_url=url, _env_file=None)), base_url="http://localhost") as client:
        assert len(client.get("/api/v1/datasets").json()["items"]) == 1
        assert client.get(f"/api/v1/datasets/{identity}").json()["quality"]["status"] == "passed"
        page = client.get(f"/api/v1/datasets/{identity}/bars?limit=2&offset=2").json()
        assert page["total"] == 6 and len(page["items"]) == 2
        assert client.get(f"/api/v1/datasets/{'0' * 64}").status_code == 404
        assert client.get("/api/v1/datasets?limit=10000").status_code == 422
        assert client.post("/api/v1/datasets", json={}).status_code == 405
        with engine.begin() as conn:
            conn.execute(text("UPDATE dataset_snapshots SET payload='{}' WHERE id=:id"), {"id": identity})
        assert client.get(f"/api/v1/datasets/{identity}").status_code == 409
    with pytest.raises(SnapshotCorruptError):
        repo.save(dataset)
    engine.dispose()


def test_dataset_migration_preserves_existing_metadata(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migration.db').as_posix()}"
    config = migration_config(url)
    command.upgrade(config, "0001_foundation")
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO workspace_metadata VALUES ('test','preserved')"))
    command.upgrade(config, "head")
    command.downgrade(config, "0001_foundation")
    command.upgrade(config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT value FROM workspace_metadata WHERE key='test'")).scalar() == "preserved"
    engine.dispose()
