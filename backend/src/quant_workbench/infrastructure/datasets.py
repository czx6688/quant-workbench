import json
from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

from quant_workbench.data.contracts import Dataset, quality_report, parse_dataset

table = Table("dataset_snapshots", MetaData(),
              Column("id", String(64), primary_key=True),
              Column("created_at", String(40), nullable=False),
              Column("payload", Text, nullable=False))


class SnapshotCorruptError(Exception):
    pass


def canonical_payload(dataset: Dataset) -> str:
    return json.dumps(dataset.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


class DatasetRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def save(self, dataset: Dataset) -> str:
        payload = canonical_payload(dataset)
        parse_dataset(payload)
        identity = sha256(payload.encode("utf-8")).hexdigest()
        try:
            with self.engine.begin() as conn:
                conn.execute(table.insert().values(id=identity, payload=payload, created_at=datetime.now(timezone.utc).isoformat()))
        except IntegrityError:
            # An identical request is idempotent, but a corrupt existing snapshot is not success.
            existing, _ = self.get(identity)
            if canonical_payload(existing) != payload:
                raise SnapshotCorruptError(identity)
        return identity

    def get(self, identity: str) -> tuple[Dataset, str]:
        with self.engine.connect() as conn:
            row = conn.execute(select(table).where(table.c.id == identity)).mappings().first()
        if row is None:
            raise KeyError(identity)
        if sha256(row["payload"].encode("utf-8")).hexdigest() != identity:
            raise SnapshotCorruptError(identity)
        value = json.loads(row['payload'])
        if value.get('schema_version') == 'local-batch-v1':
            from .batches import BatchSnapshot
            return BatchSnapshot(value), row['created_at']
        return parse_dataset(value), row["created_at"]

    def list(self, limit: int, offset: int) -> list[dict]:
        with self.engine.connect() as conn:
            identities = conn.execute(select(table.c.id).order_by(table.c.created_at.desc(), table.c.id).limit(limit).offset(offset)).scalars().all()
        return [self.describe(identity) for identity in identities]

    def describe(self, identity: str) -> dict:
        dataset, created_at = self.get(identity)
        if dataset.schema_version == 'local-batch-v1':
            value = dataset.value
            return {k:v for k,v in value.items() if k not in ('calendar','shards')} | {'id':identity,'created_at':created_at,'coverage':value['shards']}
        source = getattr(dataset, 'source', None)
        return {"id": identity, "created_at": created_at, "is_synthetic": dataset.is_synthetic,
                "symbols": [item.symbol for item in dataset.instruments],
                "schema_version": dataset.schema_version, "generator_version": dataset.generator_version,
                "spec": dataset.spec.model_dump(mode="json"),
                "start": dataset.calendar[0].isoformat(), "end": dataset.calendar[-1].isoformat(),
                "quality": quality_report(dataset)} | ({'source': source} if source is not None else {})
