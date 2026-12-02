"""Immutable strategy definitions, including opt-in Python subset programs."""
import hashlib
import json
from dataclasses import asdict
from datetime import datetime, timezone
from quant_workbench.mining.store import factors as mined_factors
from decimal import Decimal, ROUND_DOWN
from typing import Literal
from uuid import uuid4

from pydantic import Field, field_validator, model_validator
from sqlalchemy import Column, MetaData, String, Table, Text, select

from quant_workbench.code_runner.interpreter import Program
from quant_workbench.data.contracts import Contract
from quant_workbench.factors.repository import FactorRepository
from quant_workbench.factors.scoring import MAX_COMPONENTS, Component, MissingPolicy, compile_programs, program_definitions
from .builtin import EqualWeight, Momentum
from .factor_combo import FactorCombination

table = Table('strategy_versions', MetaData(),
    Column('id', String(64), primary_key=True), Column('created_at', String(40), nullable=False),
    Column('payload', Text, nullable=False))


class StrategyDraft(Contract):
    name: str = Field(min_length=1, max_length=80)
    template: Literal['equal_weight', 'momentum', 'python_draft', 'python_subset', 'factor_combo'] = 'equal_weight'
    code: str = Field(default='', max_length=50000)
    target_weight: Decimal = Field(default=Decimal('.95'), gt=0, le=1)
    lookback: int = Field(default=5, ge=1, le=503)
    top: int = Field(default=2, ge=1, le=20)
    parent: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    factors: tuple[Component, ...] = Field(default=(), max_length=MAX_COMPONENTS)
    missing: MissingPolicy = 'exclude'

    @field_validator('name')
    @classmethod
    def name_not_blank(cls, value):
        if not value.strip():
            raise ValueError('策略名称不能为空')
        return value.strip()

    @model_validator(mode='after')
    def validate_template(self):
        if self.template in ('python_draft', 'python_subset') and not self.code.strip():
            raise ValueError('Python 策略代码不能为空')
        if self.template == 'factor_combo' and not self.factors:
            raise ValueError('请为组合策略至少选择一个因子')
        if self.template != 'factor_combo' and self.factors:
            raise ValueError('只有因子组合策略可保存因子列表')
        return self


class StrategyRepository:
    def __init__(self, engine):
        self.engine = engine

    def save(self, draft: StrategyDraft):
        if draft.template == 'python_subset':
            Program(draft.code, 'strategy')
        if draft.template == 'factor_combo':
            compile_programs(program_definitions(FactorRepository(self.engine), draft.factors))
        parent = self.get(draft.parent) if draft.parent else None
        value = draft.model_dump(mode='json', exclude=None if draft.template == 'factor_combo' else {'factors', 'missing'}) | {
            'strategy_id': parent['strategy_id'] if parent else str(uuid4()),
            'version': parent['version'] + 1 if parent else 1,
            'created_at': datetime.now(timezone.utc).isoformat()}
        payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        identity = hashlib.sha256(payload.encode()).hexdigest()
        with self.engine.begin() as conn:
            for component in draft.factors:
                if component.mining_id:
                    approved = conn.execute(select(mined_factors.c.proposal).where(
                        mined_factors.c.id==component.mining_id,mined_factors.c.state=="approved")).scalar_one_or_none()
                    if not approved or approved["expression"]!=asdict(component.expression):
                        raise ValueError("研究因子版本与已审核定义不一致")
            conn.execute(table.insert().values(id=identity, created_at=value['created_at'], payload=payload))
        return value | {'id': identity}

    def get(self, identity):
        with self.engine.connect() as conn:
            payload = conn.execute(select(table.c.payload).where(table.c.id == identity)).scalar_one_or_none()
        if payload is None:
            raise ValueError('请先在策略研究中保存策略，并选择已保存的版本')
        if hashlib.sha256(payload.encode()).hexdigest() != identity:
            raise ValueError('策略版本完整性校验失败')
        return json.loads(payload) | {'id': identity}

    def list(self):
        with self.engine.connect() as conn:
            ids = conn.execute(select(table.c.id).order_by(table.c.created_at.desc())).scalars().all()
        return [self.get(identity) for identity in ids]


class SavedStrategy:
    def __init__(self, definition, *, factor_programs=None, financial=None):
        if definition['template'] == 'python_draft':
            raise ValueError('Python 草稿不能回测，请另存为通过语法检查的 Python 计算策略')
        self.name = definition['name']
        self.version = str(definition['version']) + ':' + definition['id']
        self.target = Decimal(definition['target_weight'])
        if definition['template'] == 'python_subset':
            self.delegate = PythonStrategy(definition)
        elif definition['template'] == 'factor_combo':
            self.delegate = FactorCombination(definition, factor_programs or {}, financial)
        elif definition['template'] == 'momentum':
            self.delegate = Momentum(definition['lookback'], definition['top'])
        else:
            self.delegate = EqualWeight()

    def target_weights(self, context):
        weights = self.delegate.target_weights(context)
        return weights if isinstance(self.delegate, (PythonStrategy, FactorCombination)) else self.scale_weights(weights)

    @property
    def factor_observations(self):
        return getattr(self.delegate, 'factor_observations', False)

    @property
    def close_lookback(self):
        return getattr(self.delegate, 'close_lookback', None)

    @property
    def history_limit(self):
        return getattr(self.delegate, 'history_limit', None)

    def weights_from_closes(self, pairs):
        return self.scale_weights(self.delegate.weights_from_closes(pairs))

    def scale_weights(self, weights):
        return {symbol: (weight * self.target / Decimal('.95')).quantize(Decimal('.00000001'), rounding='ROUND_DOWN')
                for symbol, weight in weights.items()}


class PythonStrategy:
    def __init__(self, definition):
        self.program = Program(definition['code'], 'strategy')
        self.history_limit = definition['lookback'] + 1
        self.parameters = {
            'lookback': definition['lookback'],
            'top': definition['top'],
            'target_weight': float(definition['target_weight']),
        }

    def target_weights(self, context):
        closes = {symbol: tuple(bar.close_cents for bar in context.history[symbol])
                  for symbol in context.symbols}
        weights = self.program.execute(closes, self.parameters)
        return {symbol: Decimal(str(weight)).quantize(Decimal('.00000001'), rounding=ROUND_DOWN)
                for symbol, weight in weights.items()}
