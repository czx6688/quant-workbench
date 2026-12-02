from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from workbench_client import AuthenticatedClient as TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from quant_workbench.backtest.ledger import Ledger
from quant_workbench.backtest.models import Fees
from quant_workbench.config import Settings
from quant_workbench.data.contracts import SyntheticSpec
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.market_history import CorporateAction, MarketHistory, PriceAdjustments
from quant_workbench.data.synthetic import generate
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository
from quant_workbench.infrastructure.results import read_page
from quant_workbench.jobs.service import JobRepository, RunRequest, digest, encode
from quant_workbench.jobs.worker import JobManager, calculate
from quant_workbench.main import create_app
from test_foundation import migration_config
from test_jobs import setup, wait

DAYS = ('2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05', '2024-01-08')
A, B = 'SH.600000', 'SZ.000001'


def shard(symbol, prices, previous):
    rows = ['date,symbol,open,high,low,close,volume,pre_close']
    for day, price, reference in zip(DAYS, prices, previous):
        rows.append(f'{day},{symbol},{price},{price},{price},{price},100000,{reference}')
    return parse_csv('\n'.join(rows))


@pytest.fixture
def local_history(setup):
    engine, url, other = setup
    batches = BatchRepository(engine)
    a = batches.upload(shard(A, ['10', '10', '4.5', '4.5', '4.5'], ['', '10', '4.5', '4.5', '4.5']))['id']
    b = batches.upload(shard(B, ['20', '20', '20', '21', '22'], ['', '20', '20', '20', '21']))['id']
    snapshot = batches.finalize([a, b])
    data = {'snapshot': snapshot, 'name': '合成历史资料', 'source': '测试构造',
            'coverage_start': DAYS[0], 'coverage_end': DAYS[-1],
            'universes': [{'key': 'test', 'name': '时点测试', 'changes': [
                {'effective_date': DAYS[0], 'available_at': '2024-01-01T16:00:00+08:00', 'members': [A]},
                {'effective_date': DAYS[2], 'available_at': '2024-01-04T12:00:00+08:00', 'members': [B]}]}],
            'actions': [{'symbol': A, 'ex_date': DAYS[2], 'available_at': '2024-01-03T16:00:00+08:00',
                         'share_numerator': 2, 'cash_per_share_cents': 100, 'pay_date': DAYS[-1]}]}
    return engine, url, other.snapshot, data


def test_history_upload_hash_permissions_and_membership_clock(local_history):
    engine, url, other_snapshot, data = local_history
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with TestClient(app, base_url='http://localhost') as client:
        path = '/api/v1/market-history'
        assert client.post(path, json=data).status_code == 403
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        created = client.post(path, json=data, headers=headers)
        assert created.status_code == 200, created.text
        summary = created.json()
        identity = summary['id']
        change_set = data['universes'][0]
        reordered = data | {'universes': [change_set | {'changes': change_set['changes'][::-1]}]}
        assert client.post(path, json=reordered, headers=headers).json()['id'] == identity
        assert client.get(path, params={'snapshot': data['snapshot']}).json()['items'] == [summary]
        assert client.get(path, params={'snapshot': other_snapshot}).json()['items'] == []
        assert client.post(path, json=data | {'snapshot': other_snapshot}, headers=headers).status_code == 422
        # The afternoon release of an already effective list cannot be used at 09:25.
        for session, expected in [('open', A), ('close', B)]:
            observed = client.get(f'{path}/{identity}/members', params={'day': DAYS[2], 'universe': 'test', 'session': session})
            assert observed.json()['members'] == [expected]
        invalid = data | {'actions': [data['actions'][0] | {'cash_per_share_cents': 900}]}
        assert '参考前收不符' in client.post(path, json=invalid, headers=headers).json()['detail']['message']
        with engine.begin() as connection:
            connection.execute(text('UPDATE market_history_versions SET payload=:bad WHERE id=:id'), {'bad': '{}', 'id': identity})
        assert client.get(f'{path}/{identity}').status_code == 422


def test_factor_signals_and_labels_use_their_own_adjustment_dates(local_history):
    engine, url, _, data = local_history
    identity = MarketHistoryRepository(engine).save(MarketHistory.model_validate(data))['id']
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with TestClient(app, base_url='http://localhost') as client:
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        factor = '/api/v1/factors/research'
        body = {'snapshot': data['snapshot'], 'market_history_id': identity, 'historical_universe': 'test',
                'factors': [{'kind': 'momentum', 'lookback': 1}], 'day': DAYS[1], 'session': 'close',
                'forward_horizon': 1}
        response = client.post(factor, json=body, headers=headers)
        assert response.status_code == 200, response.text
        observed = response.json()
        assert observed['price_basis'] == 'point-in-time-adjusted'
        assert observed['rows'] == [{'symbol': A, 'values': [0], 'normalized': [0], 'score': 0, 'forward_return': 0}]
        assert client.post(factor, json=body | {'day': DAYS[2], 'session': 'open'}, headers=headers).json()['rows'][0]['symbol'] == A
        assert client.post(factor, json=body | {'day': DAYS[2], 'session': 'close'}, headers=headers).json()['rows'][0]['symbol'] == B
        params = {'snapshot': data['snapshot'], 'symbol': A, 'day': DAYS[2], 'session': 'close', 'lookback': 1}
        momentum = '/api/v1/factors/builtin/momentum'
        assert client.get(momentum, params=params).json()['value'] == pytest.approx(-0.55)
        assert client.get(momentum, params=params | {'market_history_id': identity}).json()['value'] == 0


def test_streamed_backtest_corporate_actions_cash_flows_and_replay(local_history):
    engine, _, _, data = local_history
    identity = MarketHistoryRepository(engine).save(MarketHistory.model_validate(data))['id']
    repository = JobRepository(engine)
    request = RunRequest(snapshot=data['snapshot'], start=DAYS[0], end=DAYS[-1], data_source='local', universe='historical',
                         historical_universe='test', market_history_id=identity, config={'fee_rate': 0, 'slippage_bps': 0})
    scheduled = repository.submit(request, str(uuid4()))
    manager = JobManager(engine)
    manager.start()
    try:
        job = wait(repository, scheduled['id'])
        assert job['status'] == 'succeeded', job['error']
        result = job['result']
        curve, _ = read_page(engine, result, 'curve', 0, 20)
        holdings, _ = read_page(engine, result, 'holdings', 0, 20, DAYS[2])
        orders, _ = read_page(engine, result, 'orders', 0, 20)
        assert holdings == [{'symbol': A, 'quantity': 19000, 'sellable': 19000}]
        assert [daily['equity_cents'] for daily in curve] == [10_000_000] * len(DAYS)
        assert [daily['benchmark_nav'] for daily in curve] == [1] * len(DAYS)
        assert [daily['receivables_cents'] for daily in curve] == [0, 0, 950_000, 950_000, 0]
        assert [(row['trade_date'], row['symbol'], row['side'], row['reason']) for row in orders] == [
            (DAYS[1], A, 'buy', None), (DAYS[3], A, 'sell', None), (DAYS[3], B, 'buy', 'INSUFFICIENT_CASH'),
            (DAYS[4], B, 'buy', None),
        ]
        assert result['metrics']['closed_trades'] == 1
        assert result['metrics']['winning_trades'] == 0
        rerun = repository.replay(job['id'], str(uuid4()))
        assert wait(repository, rerun['id'])['result_hash'] == job['result_hash']
        ex_date_entry = RunRequest(snapshot=data['snapshot'], start=DAYS[2], end=DAYS[-1], data_source='local',
                                   universe='synthetic_custom', symbols=(B,), market_history_id=identity,
                                   config={'fee_rate': 0, 'slippage_bps': 0, 'benchmark': A})
        ex_date_job = wait(repository, repository.submit(ex_date_entry, str(uuid4()))['id'])
        assert ex_date_job['status'] == 'succeeded', ex_date_job['error']
        ex_date_curve, _ = read_page(engine, ex_date_job['result'], 'curve', 0, 20)
        assert [daily['benchmark_nav'] for daily in ex_date_curve] == [1] * 3
        assert all(daily['receivables_cents'] == 0 for daily in ex_date_curve)
    finally:
        manager.stop()


class ResultPipe:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)

    def close(self):
        pass


def test_history_migration_preserves_0007_job_and_snapshot(tmp_path):
    url = f"sqlite:///{(tmp_path / 'legacy.db').as_posix()}"
    config = migration_config(url)
    command.upgrade(config, '0007_result_chunks')
    engine = create_engine(url)
    try:
        data = generate(SyntheticSpec(sessions=4, instruments=2))
        snapshot = DatasetRepository(engine).save(data)
        repo = JobRepository(engine)
        request = RunRequest(snapshot=snapshot, start=data.calendar[0], end=data.calendar[-1])
        job = repo.submit(request, str(uuid4()))
        pipe = ResultPipe()
        calculate(job['manifest'], pipe, url)
        kind, result = pipe.messages[-1]
        assert kind == 'result', result
        # Simulate the previously persisted shape and frozen environment for the original application.
        for point in result['curve']:
            del point['receivables_cents']
        legacy = job['manifest']
        del legacy['runtime']['sources']['data/market_history.py']
        del legacy['runtime']['sources']['infrastructure/market_history.py']
        manifest_json, result_json = encode(legacy), encode(result)
        repo.transition(job['id'], ('queued',), status='succeeded', progress=100,
                        manifest=manifest_json, manifest_hash=digest(manifest_json),
                        result=result_json, result_hash=digest(result_json))

        command.upgrade(config, 'head')
        assert DatasetRepository(engine).get(snapshot)[0] == data
        assert repo.get(job['id'])['result'] == result
        assert MarketHistoryRepository(engine).list(snapshot, 0, 20) == []
        with pytest.raises(ValueError, match='代码或运行环境已变化'):
            repo.replay(job['id'], str(uuid4()))
    finally:
        engine.dispose()


def test_empty_initial_history_benchmark_stays_cash(local_history, tmp_path):
    engine, url, _, data = local_history
    initial, later = data['universes'][0]['changes']
    history = data | {'universes': [data['universes'][0] | {'changes': [initial | {'members': []}, later]}]}
    identity = MarketHistoryRepository(engine).save(MarketHistory.model_validate(history))['id']
    request = RunRequest(snapshot=data['snapshot'], start=DAYS[0], end=DAYS[-1], data_source='local', universe='historical',
                         historical_universe='test', market_history_id=identity, config={'fee_rate': 0, 'slippage_bps': 0})
    job = JobRepository(engine).submit(request, str(uuid4()))
    pipe = ResultPipe()
    calculate(job['manifest'], pipe, url, tmp_path)
    kind, result = pipe.messages[-1]
    assert kind == 'result', result
    curve, _ = read_page(engine, result, 'curve', 0, 20)
    orders, _ = read_page(engine, result, 'orders', 0, 20)
    assert [point['benchmark_nav'] for point in curve] == [1] * len(DAYS)
    assert all(order['symbol'] == B and order['signal_date'] >= DAYS[2] for order in orders)


def test_missing_holding_during_irrelevant_shards_day_stops_run(local_history, tmp_path):
    engine, url, _, data = local_history
    batches = BatchRepository(engine)
    a = batches.upload(shard(A, ['10', '10', '4.5'], ['', '10', '4.5']))['id']
    b = batches.upload(shard(B, ['20'] * len(DAYS), ['', '20', '20', '20', '20']))['id']
    snapshot = batches.finalize([a, b])
    universe = data['universes'][0]
    history = data | {'snapshot': snapshot, 'universes': [universe | {'changes': universe['changes'][:1]}]}
    identity = MarketHistoryRepository(engine).save(MarketHistory.model_validate(history))['id']
    request = RunRequest(snapshot=snapshot, start=DAYS[0], end=DAYS[-1], data_source='local', universe='historical',
                         historical_universe='test', market_history_id=identity, config={'fee_rate': 0, 'slippage_bps': 0})
    job = JobRepository(engine).submit(request, str(uuid4()))
    pipe = ResultPipe()
    calculate(job['manifest'], pipe, url, tmp_path)
    assert pipe.messages[-1][0] == 'error'
    assert f'{DAYS[3]} 持仓证券缺少行情' in pipe.messages[-1][1]


def test_late_action_and_fractional_ledger_settle_fail_closed(local_history):
    _, _, _, data = local_history
    action = data['actions'][0]
    with pytest.raises(ValidationError, match='开盘决策前已知'):
        CorporateAction.model_validate(action | {'available_at': '2024-01-04T09:25:00.000001+08:00'})
    split = CorporateAction.model_validate(action | {'share_numerator': 1, 'share_denominator': 3,
                                                     'available_at': '2024-01-04T09:25:00+08:00'})
    ledger = Ledger(1_000_000)
    ledger.advance(0)
    assert ledger.execute(A, 'buy', 100, 1000, Fees(0, 0, 0)) is None
    ledger.advance(1)
    with pytest.raises(ValueError, match='零碎股份'):
        ledger.apply_corporate_action(split)
    assert (ledger.positions, ledger.receivables_cents, ledger.cash) == ({A: 100}, 0, 900_000)

    basis = CorporateAction.model_validate(action | {'share_numerator': 3, 'cash_per_share_cents': 0, 'pay_date': None})
    adjustment = PriceAdjustments()
    adjustment.append(basis, 1000)
    raw_bars = shard(A, ['10', '10', '3.33'], ['', '10', '3.33']).bars
    previous = raw_bars[1]
    assert adjustment.close(previous, date.fromisoformat(DAYS[1])) == 1000
    assert adjustment.rounded_close(previous, basis.ex_date) == 333
    assert float(Decimal(333) / adjustment.close(previous, basis.ex_date) - 1) == pytest.approx(-0.001)
