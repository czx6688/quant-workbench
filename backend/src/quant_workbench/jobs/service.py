import hashlib
import importlib.metadata
import json
import platform
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import Field, model_validator
from sqlalchemy import Column, Integer, MetaData, String, Table, Text, select, update
from sqlalchemy.exc import IntegrityError

from quant_workbench.backtest.models import BacktestConfig
from quant_workbench.code_runner.interpreter import MAX_CELLS, RUNNER_VERSION
from quant_workbench.config import ROOT
from quant_workbench.data.contracts import Contract, Dataset
from quant_workbench.data.index_benchmark import IndexBenchmark
from quant_workbench.data.market_history import UniverseKey
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.factors.repository import FactorRepository
from quant_workbench.factors.scoring import Component, program_definitions
from quant_workbench.strategies.repository import StrategyRepository

UNIVERSES = [
    *[{'id': key, 'name': name, 'available': False} for key, name in [('hs','沪深 A 股'), ('sse','沪市 A 股'), ('szse','深市 A 股'), ('chinext','创业板'), ('bse','北交所'), ('star','科创板')]],
    {'id': 'synthetic_all', 'name': '全部模拟股票', 'available': True},
    {'id': 'synthetic_custom', 'name': '自选模拟股票', 'available': True},
    {'id': 'all_a', 'name': '全 A 股', 'available': False},
    {'id': 'sse_index', 'name': '上证指数成分股', 'available': False},
    {'id': 'csi500', 'name': '中证 500 成分股', 'available': False},
]
TERMINAL = ('succeeded', 'failed', 'cancelled', 'timed_out', 'interrupted')
table = Table('backtest_jobs', MetaData(),
    Column('id', String(36), primary_key=True), Column('request_key', String(36), unique=True, nullable=False),
    Column('status', String(20), nullable=False), Column('progress', Integer, nullable=False),
    Column('created_at', String(40), nullable=False), Column('updated_at', String(40), nullable=False),
    Column('manifest', Text, nullable=False), Column('manifest_hash', String(64), nullable=False),
    Column('result', Text), Column('result_hash', String(64)), Column('error', Text))


class RunRequest(Contract):
    snapshot: str = Field(pattern=r'^[0-9a-f]{64}$')
    strategy: Literal['equal_weight', 'momentum'] = 'equal_weight'
    strategy_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    data_source: Literal['builtin', 'local', 'provider'] = 'builtin'
    start: date
    end: date
    universe: Literal['synthetic_all', 'synthetic_custom', 'historical', 'all_a', 'sse_index', 'csi500'] = 'synthetic_all'
    symbols: tuple[str, ...] = ()
    market_history_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    financial_version_id: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    benchmark_index: IndexBenchmark | None = None
    historical_universe: UniverseKey | None = None
    lookback: int = Field(default=5, ge=1, le=503)
    top: int = Field(default=2, ge=1, le=20)
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)
    config: BacktestConfig = Field(default_factory=BacktestConfig)

    @model_validator(mode='after')
    def check(self):
        if (self.config.benchmark == 'index') != (self.benchmark_index is not None):
            raise ValueError('使用指数基准时需要提供对应指数行情')
        if self.start >= self.end:
            raise ValueError('开始日期必须早于结束日期')
        if self.start < date(1990, 1, 1) or self.end > date.today():
            raise ValueError('日期范围应为 1990-01-01 至系统今天')
        if self.data_source == 'provider':
            raise ValueError('请在数据中心获取并保存行情快照，再通过本地数据来源运行回测')
        if self.universe not in ('synthetic_all', 'synthetic_custom', 'historical'):
            raise ValueError('真实股票池缺少行情和历史成分数据，当前不可运行')
        if self.universe == 'historical':
            if not self.market_history_id or not self.historical_universe or self.symbols:
                raise ValueError('按历史成分回测须选择历史资料版本和股票池，且不能提交自选代码')
        elif self.historical_universe:
            raise ValueError('历史股票池仅用于按历史成分回测')
        if self.universe == 'synthetic_custom' and not self.symbols:
            raise ValueError('请至少选择一只模拟股票')
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError('股票池包含重复代码')
        if self.universe == 'synthetic_all' and self.symbols:
            raise ValueError('全部模拟股票模式不能同时提交自选代码')
        return self


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def runtime():
    package = Path(__file__).resolve().parents[1]
    paths = ['backtest/engine.py', 'backtest/ledger.py', 'backtest/models.py', 'strategies/builtin.py',
             'strategies/interfaces.py', 'strategies/repository.py', 'data/contracts.py', 'data/csv_import.py', 'backtest/metrics.py', 'data/price_limits.py', 'data/day_source.py', 'infrastructure/batches.py', 'infrastructure/datasets.py', 'infrastructure/results.py', 'jobs/worker.py', 'jobs/service.py']
    paths += ['data/market_history.py', 'infrastructure/market_history.py', 'code_runner/interpreter.py',
              'factors/catalog.py', 'factors/scoring.py', 'factors/market_signals.py', 'strategies/factor_combo.py', 'mining/native.py', 'mining/expression.py',
              'data/csv_table.py', 'data/financial_data.py', 'infrastructure/financial_data.py', 'data/index_benchmark.py']
    return {'sources': {path: (package / path).read_text(encoding='utf-8') for path in paths},
            'python': platform.python_version(), 'dependencies': {name: importlib.metadata.version(name) for name in ('pydantic', 'sqlalchemy')},
            'lockfile': (ROOT / 'backend' / 'uv.lock').read_text(encoding='utf-8')}


class JobRepository:
    def __init__(self, engine):
        self.engine = engine

    def submit(self, request: RunRequest, key: str):
        data, _ = DatasetRepository(self.engine).get(request.snapshot)
        if (request.data_source == 'local') == data.is_synthetic:
            raise ValueError('数据来源与选定的数据不一致，请在数据中心重新选择')
        definition = StrategyRepository(self.engine).get(request.strategy_id) if request.strategy_id else None
        if definition and definition['template'] == 'python_draft':
            raise ValueError('Python 草稿不能回测，请另存为通过语法检查的 Python 计算策略')
        components = tuple(Component.model_validate(item) for item in definition['factors']) if (
            definition and definition['template'] == 'factor_combo'
        ) else ()
        if any(item.requires_financial for item in components) and not request.financial_version_id:
            raise ValueError('该策略依赖财务或估值数据，请选择与行情快照匹配的财务版本')
        if request.financial_version_id:
            FinancialRepository(self.engine).load(request.financial_version_id, request.snapshot)
        if request.start < data.calendar[0] or request.end > data.calendar[-1]:
            raise ValueError('日期必须在快照覆盖范围内')
        days = [day for day in data.calendar if request.start <= day <= request.end]
        if len(days) < 2:
            raise ValueError('区间内至少需要两个模拟交易日')
        if request.benchmark_index:
            if missing := next((day for day in days if day not in request.benchmark_index.prices), None):
                raise ValueError(f'指数行情缺少 {missing}，请导入覆盖所选回测区间的指数日线')
        symbols = sorted(request.symbols or [item.symbol for item in data.instruments])
        if request.market_history_id:
            history = MarketHistoryRepository(self.engine).for_snapshot(request.market_history_id, request.snapshot)
            history.check_range(days[0], days[-1])
            if request.historical_universe:
                if request.historical_universe not in history.membership:
                    raise ValueError('所选历史资料版本没有该股票池')
                symbols = sorted(history.candidate_symbols(request.historical_universe, days[0], days[-1]))
                if not symbols:
                    raise ValueError('区间内没有已公开的历史股票池成分')
        if not set(symbols) <= {item.symbol for item in data.instruments}:
            raise ValueError('自选股票不在所选快照内')
        excluded = []
        if data.schema_version == 'local-batch-v1':
            covered = {entry['symbol'] for entry in data.value['shards'] if entry['start'] <= str(request.end) and entry['end'] >= str(request.start)}
            excluded = sorted(set(symbols)-covered)
            symbols = sorted(set(symbols)&covered)
            if not symbols:
                raise ValueError('所选区间与股票池没有重叠行情')
        parameters = request.model_dump(mode='json')
        for optional in ('market_history_id', 'historical_universe', 'financial_version_id', 'benchmark_index'):
            if parameters[optional] is None:
                del parameters[optional]
        if request.benchmark_index:
            prices = parameters['benchmark_index']['prices']
            parameters['benchmark_index']['prices'] = {str(day): prices[str(day)] for day in days}
        manifest = {'format': 'backtest-manifest-v1', 'request': parameters,
                    'effective_start': days[0].isoformat(), 'effective_end': days[-1].isoformat(),
                    'symbols': symbols, 'excluded_no_coverage':excluded, 'is_synthetic': data.is_synthetic, 'data': data.model_dump(mode='json'),
                    'runtime': runtime(), 'strategy_definition': definition, 'strategy_version': str(definition['version']) if definition else '1', 'engine_version': 'daily-v3', 'data_loading': 'daily-sqlite-stream' if data.schema_version=='local-batch-v1' else 'in-memory',
                    'rules': ['T+1', 'decision-' + request.config.decision_time, 'synthetic-price-band' if data.is_synthetic else 'a-share-bands-2026-07-06-v1', 'no-partial-fills', 'versioned-corporate-actions' if request.market_history_id else 'no-corporate-actions', 'missing-status-assumes-ordinary'],
                    'warmup': 'pre-start visible history; pre-open uses prior closes; close fills next open; latest pre-open target replaces pending close target'}
        if definition and definition['template'] == 'python_subset':
            if len(symbols) * (definition['lookback'] + 1) > MAX_CELLS:
                raise ValueError(f'Python 策略的股票数 × 收盘价窗口不能超过 {MAX_CELLS}，请缩短回看期或缩小股票池')
            manifest.update(python_runner=RUNNER_VERSION, python_timeout_seconds=120)
        if any(component.version_id for component in components):
            if len(symbols) > 100 or len(symbols) * max(item.history_size for item in components) > MAX_CELLS:
                raise ValueError('含 Python 因子的回测最多选择 100 只证券，并须符合 Python 窗口资源限制')
            manifest.update(factor_programs=program_definitions(FactorRepository(self.engine), components),
                            python_runner=RUNNER_VERSION, python_timeout_seconds=120)
        return self.insert(manifest, key)

    def insert(self, manifest, key):
        identity = str(uuid4())
        payload = encode(manifest)
        try:
            with self.engine.begin() as conn:
                conn.execute(table.insert().values(id=identity, request_key=key, status='queued', progress=0,
                    created_at=now(), updated_at=now(), manifest=payload, manifest_hash=digest(payload)))
        except IntegrityError:
            with self.engine.connect() as conn:
                identity = conn.execute(select(table.c.id).where(table.c.request_key == key)).scalar_one()
            old = self.get(identity)
            if old['manifest']['request'] != manifest['request']:
                raise ValueError('重复提交标识对应不同配置，请重新提交')
        return self.get(identity)

    def get(self, identity):
        with self.engine.connect() as conn:
            row = conn.execute(select(table).where(table.c.id == identity)).mappings().first()
        if row is None:
            raise KeyError(identity)
        result = dict(row)
        if digest(result['manifest']) != result['manifest_hash']:
            raise ValueError('运行清单完整性校验失败')
        result['manifest'] = json.loads(result['manifest'])
        if result['result'] is not None:
            if digest(result['result']) != result['result_hash']:
                raise ValueError('结果完整性校验失败')
            result['result'] = json.loads(result['result'])
        return result

    def list(self, limit=20):
        with self.engine.connect() as conn:
            return [dict(row) for row in conn.execute(select(table.c.id, table.c.status, table.c.progress,
                table.c.created_at, table.c.error).order_by(table.c.created_at.desc()).limit(limit)).mappings()]

    def status(self, identity):
        with self.engine.connect() as conn:
            return conn.execute(select(table.c.status).where(table.c.id == identity)).scalar_one()

    def transition(self, identity, statuses, **values):
        with self.engine.begin() as conn:
            return conn.execute(update(table).where(table.c.id == identity, table.c.status.in_(statuses))
                                .values(updated_at=now(), **values)).rowcount > 0

    def cancel(self, identity):
        self.get(identity)
        self.transition(identity, ('queued', 'running'), status='cancelled', error='用户取消')
        return self.get(identity)

    def replay(self, identity, key):
        old = self.get(identity)
        if old['manifest']['runtime'] != runtime():
            raise ValueError('代码或运行环境已变化，不能按原版本复现；请用当前版本新建回测')
        history_id = old['manifest']['request'].get('market_history_id')
        if history_id:
            MarketHistoryRepository(self.engine).for_snapshot(history_id, old['manifest']['request']['snapshot'])
        financial_id = old['manifest']['request'].get('financial_version_id')
        if financial_id:
            FinancialRepository(self.engine).load(financial_id, old['manifest']['request']['snapshot'])
        return self.insert(old['manifest'], key)
