from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from quant_workbench.config import Settings
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.financial_data import FINANCIAL_METRICS, FinancialData, FinancialObservation, FinancialView, parse_financial_csv
from quant_workbench.factors.catalog import CATALOG
from quant_workbench.factors.research import ResearchRequest, research
from quant_workbench.factors.scoring import MAX_COMPONENTS, Component, calculate
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.infrastructure.results import read_page
from quant_workbench.jobs.service import JobRepository
from quant_workbench.jobs.worker import JobManager
from quant_workbench.main import create_app
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository
from test_jobs import setup, wait
from workbench_client import AuthenticatedClient

DATES = ('2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05')
SYMBOLS = ('SH.600000', 'SH.600001')
HEADER = 'symbol,date,open,high,low,close,volume,pre_close,amount,turnover_rate\n'


def quote_rows(symbol, price, volume):
    return '\n'.join(f'{symbol},{day},{price},{price},{price},{price},{volume},{price},300000,1.5'
                     for day in DATES)


def quote_snapshot(engine, streamed=False):
    rows = [quote_rows(symbol, price, volume) for symbol, price, volume in
            zip(SYMBOLS, (10, 12), (100000, 200000))]
    if streamed:
        repository = BatchRepository(engine)
        return repository.finalize([repository.upload(parse_csv(HEADER + data))['id'] for data in rows])
    return DatasetRepository(engine).save(parse_csv(HEADER + '\n'.join(rows)))


def financial_snapshot(engine, snapshot):
    observations = [
        FinancialObservation(symbol=SYMBOLS[0], period_end=DATES[0],
                             available_at='2024-01-02T16:00:00+08:00', values={'roe': 2}),
        FinancialObservation(symbol=SYMBOLS[0], period_end=DATES[0],
                             available_at='2024-01-03T12:00:00+08:00', values={'roe': 18}),
        FinancialObservation(symbol=SYMBOLS[1], period_end=DATES[0],
                             available_at='2024-01-02T16:00:00+08:00', values={'roe': 9}),
    ]
    return FinancialRepository(engine).save(snapshot, '财务因子验收数据', observations)['id']


def test_catalog_lists_only_supported_inputs_and_research_uses_raw_quote_units(setup):
    engine, url, _ = setup
    snapshot = quote_snapshot(engine)
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        response = client.get('/api/v1/factors/catalog')
    assert response.status_code == 200, response.text
    items = response.json()['items']
    assert len(items) >= 50 and len({item['id'] for item in items}) == len(items)
    assert {item['group'] for item in items} == {'market', 'fundamental', 'financial'}
    assert {field for item in CATALOG.values() for field in item.financial_fields} <= FINANCIAL_METRICS.keys()
    assert all(item['category'] for item in items)

    spec = ResearchRequest(snapshot=snapshot, day=DATES[0], session='close', missing='neutral',
                           factors=tuple({'kind': kind} for kind in ('close_price', 'previous_close', 'turnover_rate',
                                                                    'amount', 'limit_flag', 'roe')))
    results = research(engine, spec)
    assert results['rows'][0]['values'] == [10, 10, .015, 300000, None, None]
    assert results['rows'][1]['values'] == [12, 12, .015, 300000, None, None]
    assert results['components'][-1]['coverage'] == results['components'][-2]['coverage'] == 0
    assert research(engine, spec.model_copy(update={'session': 'open'}))['scored_count'] == 0


def test_rolling_factors_use_matching_windows_and_units():
    bars = parse_csv(HEADER + '\n'.join((
        'SH.600000,2024-01-02,10,11,9,10,100,10,1000000,1',
        'SH.600000,2024-01-03,11,13,11,12,200,10,2000000,2',
        'SH.600000,2024-01-04,9,10,8,9,300,12,3000000,4',
        'SH.600000,2024-01-05,10,12,10,11,500,9,4000000,8',
    ))).bars
    as_of = bars[-1].available_at

    def value(kind, lookback, window=bars):
        return calculate(Component(kind=kind, lookback=lookback), SYMBOLS[0], window,
                         {}, None, as_of, as_of.date())

    assert value('reversal', 3) == pytest.approx(-.1)
    assert value('relative_turnover', 3) == pytest.approx(24 / 7)
    assert value('relative_turnover', 3, bars[:-1]) is None
    assert value('average_turnover', 3) == pytest.approx(.14 / 3)
    assert value('amount_ratio', 3) == 2
    assert value('average_true_range', 3) == pytest.approx(10 / 3)
    assert value('range_position', 4) == pytest.approx(.6)
    assert value('max_drawdown', 4) == pytest.approx(-.25)
    assert value('signed_volume_ratio', 3) == pytest.approx(.4)
    assert value('amihud_illiquidity', 3) == pytest.approx((.1 + 1/12 + 1/18) / 3)
    for definition in CATALOG.values():
        if not definition.requires_financial:
            value(definition.id, min(3, definition.max_lookback))


def test_derived_financial_values_respect_publication_and_report_period():
    observations = parse_financial_csv(
        '证券代码,报告期,可用时间,市净率,投入资本回报率,负债合计,所有者权益合计\n'
        'SH.600000,2024-01-02,2024-01-02T16:00:00+08:00,4,7.5%,30,60\n'
        'SH.600000,2024-01-03,2024-01-03T16:00:00+08:00,-2,,40,\n'
        'SH.600000,2024-01-03,2024-01-04T12:00:00+08:00,,,45,100\n'
    )
    financial = FinancialView(FinancialData(snapshot='a' * 64, source='test', observations=observations))

    def value(kind, stamp):
        as_of = datetime.fromisoformat(stamp)
        return calculate(Component(kind=kind), SYMBOLS[0], (), {}, None, as_of, as_of.date(), financial=financial)

    assert value('book_to_price', '2024-01-03T09:25:00+08:00') == .25
    assert value('book_to_price', '2024-01-03T16:00:00+08:00') is None
    assert value('roic', '2024-01-03T16:00:00+08:00') == .075
    assert value('debt_to_equity', '2024-01-03T09:25:00+08:00') == .5
    assert value('debt_to_equity', '2024-01-04T09:25:00+08:00') is None
    assert value('debt_to_equity', '2024-01-04T16:00:00+08:00') == .45


def test_expanded_selection_can_save_research_and_backtest(setup):
    engine, _, parameters = setup
    strategy = StrategyRepository(engine).save(StrategyDraft(
        name='扩展行情因子组合', template='factor_combo', target_weight='.5', top=1,
        factors=tuple(Component(kind='reversal', lookback=n) for n in range(1, MAX_COMPONENTS)) +
                (Component(kind='average_true_range', lookback=3),),
        missing='neutral',
    ))
    parameters = parameters.model_copy(update={'strategy_id': strategy['id']})
    result = research(engine, ResearchRequest(
        snapshot=parameters.snapshot, day=parameters.end, session='close', factors=strategy['factors'], missing='neutral',
    ))
    assert len(result['components']) == MAX_COMPONENTS
    assert result['components'][-1]['coverage'] == 1
    repository = JobRepository(engine)
    job = repository.submit(parameters, str(uuid4()))
    manager = JobManager(engine)
    manager.start()
    try:
        finished = wait(repository, job['id'])
        assert finished['status'] == 'succeeded', finished['error']
        assert len(finished['manifest']['strategy_definition']['factors']) == MAX_COMPONENTS
    finally:
        manager.stop()


@pytest.mark.parametrize('streamed', [False, True])
def test_saved_combination_financial_revision_changes_visible_selection_only_after_publication(setup, streamed):
    engine, _, base = setup
    snapshot = quote_snapshot(engine, streamed)
    finance = financial_snapshot(engine, snapshot)
    repository = JobRepository(engine)
    strategy = StrategyRepository(engine).save(StrategyDraft(
        name='财务与成交量组合', template='factor_combo', target_weight='.5', top=1,
        factors=({'kind': 'roe', 'direction': 'high', 'weight': 3}, {'kind': 'volume', 'direction': 'low', 'weight': 1}),
    ))
    spec = ResearchRequest(snapshot=snapshot, financial_version_id=finance, day=DATES[1], session='open',
                           factors=strategy['factors'])
    opening = research(engine, spec)
    closing = research(engine, spec.model_copy(update={'session': 'close'}))
    assert [item['score'] for item in opening['rows']] == [-.5, .5]
    assert [item['score'] for item in closing['rows']] == [1, -1]
    assert [item['values'][0] for item in opening['rows']] == [.02, .09]
    assert [item['values'][0] for item in closing['rows']] == [.18, .09]

    parameters = base.model_copy(update={
        'snapshot': snapshot, 'start': date.fromisoformat(DATES[1]), 'end': date.fromisoformat(DATES[-1]),
        'symbols': (), 'universe': 'synthetic_all', 'data_source': 'local', 'strategy_id': strategy['id'],
        'config': base.config.model_copy(update={'decision_time': 'open', 'slippage_bps': 0, 'fee_rate': Decimal('0')}),
    })
    with pytest.raises(ValueError, match='财务'):
        repository.submit(parameters, str(uuid4()))
    parameters = parameters.model_copy(update={'financial_version_id': finance})
    job = repository.submit(parameters, str(uuid4()))
    manager = JobManager(engine)
    manager.start()
    try:
        finished = wait(repository, job['id'])
        assert finished['status'] == 'succeeded', finished['error']
        assert finished['manifest']['request']['financial_version_id'] == finance
        assert finished['manifest']['strategy_definition']['id'] == strategy['id']
        if streamed:
            orders, count = read_page(engine, finished['result'], 'orders', 0, 20)
            assert count >= 3
        else:
            orders = finished['result']['orders']
        assert [(item['symbol'], item['side'], item['trade_date'], item['status']) for item in orders[:3]] == [
            (SYMBOLS[1], 'buy', DATES[1], 'filled'),
            (SYMBOLS[1], 'sell', DATES[2], 'filled'),
            (SYMBOLS[0], 'buy', DATES[2], 'filled'),
        ]
        replay = repository.replay(finished['id'], str(uuid4()))
        assert wait(repository, replay['id'])['result_hash'] == finished['result_hash']
    finally:
        manager.stop()
