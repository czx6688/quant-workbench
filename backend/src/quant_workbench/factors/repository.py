"""Factor source is inert text; this module never imports or evaluates it."""
import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import Field, field_validator
from sqlalchemy import Column, MetaData, String, Table, Text, select

from quant_workbench.data.contracts import Contract

table = Table('factor_versions', MetaData(),
    Column('id', String(64), primary_key=True), Column('created_at', String(40), nullable=False),
    Column('payload', Text, nullable=False))


class FactorDraft(Contract):
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default='未分类', min_length=1, max_length=40)
    description: str = Field(default='', max_length=2000)
    code: str = Field(min_length=1, max_length=50000)
    parameters: dict = Field(default_factory=dict)
    parent: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')

    @field_validator('name', 'category', 'code')
    @classmethod
    def not_blank(cls, value):
        if not value.strip():
            raise ValueError('名称、分类和代码不能全为空白')
        return value

    @field_validator('parameters')
    @classmethod
    def valid_parameters(cls, value):
        if len(json.dumps(value, ensure_ascii=False, allow_nan=False)) > 10000:
            raise ValueError('参数不能超过 10000 字符')
        return value


class FactorRepository:
    def __init__(self, engine):
        self.engine = engine

    def get(self, identity):
        with self.engine.connect() as conn:
            payload = conn.execute(select(table.c.payload).where(table.c.id == identity)).scalar_one_or_none()
        if payload is None:
            raise ValueError('因子版本不存在')
        if hashlib.sha256(payload.encode('utf-8')).hexdigest() != identity:
            raise ValueError('因子版本完整性校验失败')
        return json.loads(payload) | {'id': identity}

    def save(self, draft):
        parent = self.get(draft.parent) if draft.parent else None
        value = draft.model_dump(mode='json') | {
            'factor_id': parent['factor_id'] if parent else str(uuid4()),
            'version': parent['version'] + 1 if parent else 1,
            'created_at': datetime.now(timezone.utc).isoformat()}
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        identity = hashlib.sha256(payload.encode('utf-8')).hexdigest()
        with self.engine.begin() as conn:
            conn.execute(table.insert().values(id=identity, created_at=value['created_at'], payload=payload))
        return value | {'id': identity}

    def list(self):
        with self.engine.connect() as conn:
            identities = conn.execute(select(table.c.id).order_by(table.c.created_at.desc())).scalars().all()
        return [self.get(identity) for identity in identities]
