import pytest
from workbench_client import AuthenticatedClient as TestClient
from pydantic import ValidationError
from sqlalchemy import text

from quant_workbench.config import Settings
from quant_workbench.main import create_app
from quant_workbench.factors.repository import FactorDraft, FactorRepository
from test_jobs import setup


def test_factor_save_versions_permissions_and_inert_code(setup, tmp_path):
    engine, url, _ = setup
    marker = tmp_path / 'must-not-exist'
    code = f'from pathlib import Path\nPath({str(marker)!r}).write_text("executed")'
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with TestClient(app, base_url='http://localhost') as client:
        body = {'name':'动量因子','category':'量价','code':code,'parameters':{'window':20}}
        assert client.post('/api/v1/factors',json=body).status_code == 403
        headers = {'origin':'http://localhost:5173','X-Workbench-Token':client.get('/api/v1/session').json()['token']}
        first = client.post('/api/v1/factors',json=body,headers=headers)
        assert first.status_code == 200, first.text
        first = first.json()
        second = client.post('/api/v1/factors',json=body | {'parent':first['id'],'code':'# 修改的草稿','parameters':{'window':10}},headers=headers).json()
        assert second['version'] == 2
        assert second['factor_id'] == first['factor_id']
        assert client.get('/api/v1/factors/'+first['id']).json()['code'] == code
        assert len(client.get('/api/v1/factors').json()['items']) == 2
        assert not marker.exists()
    assert FactorRepository(engine).get(first['id'])['parameters'] == {'window':20}
    with engine.begin() as conn:
        conn.execute(text('UPDATE factor_versions SET payload=:payload WHERE id=:id'),{'payload':'{}','id':first['id']})
    with pytest.raises(ValueError,match='完整性'):
        FactorRepository(engine).get(first['id'])


@pytest.mark.parametrize('changes',[{'name':'  '},{'parameters':{'bad':float('nan')}},{'code':''},{'code':'a'*50001}])
def test_invalid_drafts(changes):
    with pytest.raises(ValidationError):
        FactorDraft.model_validate({'name':'因子','code':'# draft'} | changes)


def test_momentum_snapshot_clock_and_missing_values(setup):
    from quant_workbench.infrastructure.datasets import DatasetRepository
    from quant_workbench.infrastructure.batches import BatchRepository
    from quant_workbench.data.csv_import import parse_csv
    from test_batches import csv

    engine, url, request = setup
    data, _ = DatasetRepository(engine).get(request.snapshot)
    bars = [bar for bar in data.bars if bar.symbol == 'SYN0001']
    params = {'snapshot': request.snapshot, 'day': str(data.calendar[3]), 'symbol': 'SYN0001', 'lookback': 2}
    app = create_app(Settings(database_url=url, jobs_enabled=False))
    with TestClient(app, base_url='http://localhost') as client:
        def observe(**changes):
            return client.get('/api/v1/factors/builtin/momentum', params=params | {'session':'close'} | changes)
        for session, end in [('open', 2), ('close', 3)]:
            observation = observe(session=session).json()
            assert observation['value'] == pytest.approx(bars[end].close_cents / bars[end-2].close_cents - 1)
            assert observation['end_day'] == str(bars[end].trade_date)
        assert observe(day=str(data.calendar[0]), session='open').json()['value'] is None
        assert observe(symbol='INVALID').status_code == 422
        assert observe(lookback=0).status_code == 422
        assert observe(day='1990-01-01').status_code == 422
        repo = BatchRepository(engine)
        a = repo.upload(parse_csv(csv(days=('2024-01-02','2024-01-04'))))
        b = repo.upload(parse_csv(csv('SZ.000001', days=('2024-01-02','2024-01-03','2024-01-04'))))
        batch = repo.finalize([a['id'], b['id']])
        missing = observe(snapshot=batch, symbol='SH.600000', day='2024-01-04').json()
        assert missing['value'] is None and missing['reason'] == '窗口内缺少可见日线'


def test_weighted_research_directions_coverage_and_forward_labels(setup):
    from quant_workbench.data.csv_import import parse_csv
    from quant_workbench.infrastructure.batches import BatchRepository

    engine, url, _ = setup
    batch = BatchRepository(engine)
    days = ('2024-01-02', '2024-01-03', '2024-01-04')
    inputs = {
        'SH.600000': ((100, 110, 132), 100),
        'SH.600001': ((100, 100, 110), 300),
        'SH.600002': ((100, 90, 90), 200),
        'SH.600003': ((None, 80, 60), 400),
    }
    shards = []
    for symbol, (closes, volume) in inputs.items():
        rows = [f'{day},{symbol},{close},{close},{close},{close},{volume}'
                for day, close in zip(days, closes) if close is not None]
        csv = 'date,symbol,open,high,low,close,volume\n' + '\n'.join(rows)
        shards.append(batch.upload(parse_csv(csv))['id'])
    snapshot = batch.finalize(shards)
    body = {'snapshot': snapshot, 'day': days[1], 'session': 'close', 'forward_horizon': 1,
            'factors': [{'kind': 'momentum', 'lookback': 1, 'direction': 'high', 'weight': 3},
                        {'kind': 'average_volume', 'lookback': 1, 'direction': 'low', 'weight': 1}]}
    with TestClient(create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None)),
                    base_url='http://localhost') as client:
        url = '/api/v1/factors/research'
        assert client.post(url, json=body).status_code == 403
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}

        def observe(**changes):
            response = client.post(url, json=body | changes, headers=headers)
            assert response.status_code == 200, response.text
            return response.json()

        result = observe()
        assert [row['symbol'] for row in result['rows']] == list(inputs)
        assert result['requested_count'] == 4 and result['scored_count'] == 3
        assert result['coverage'] == .75
        assert [component['coverage'] for component in result['components']] == [.75, 1]
        assert [component['normalized_weight'] for component in result['components']] == [.75, .25]
        assert [row['score'] for row in result['rows'][:3]] == pytest.approx([1, -1/12, -2/3])
        assert [row['forward_return'] for row in result['rows']] == pytest.approx([.2, .1, 0, -.25])
        assert result['rows'][-1]['values'] == [None, 400]
        assert result['rows'][-1]['score'] is None
        evaluation = result['evaluation']
        assert (evaluation['horizon'], evaluation['start_day'], evaluation['end_day']) == (1, days[1], days[2])
        assert evaluation['paired_count'] == 3
        assert evaluation['ic'] == pytest.approx(0.9853292781642932)
        assert evaluation['rank_ic'] == pytest.approx(1)

        neutral = observe(missing='neutral', forward_horizon=None)
        assert neutral['scored_count'] == 4 and neutral['rows'][-1]['score'] == -.25
        assert neutral['evaluation'] is None
        assert all(row['forward_return'] is None for row in neutral['rows'])
        assert [{**row, 'forward_return': None} for row in result['rows'][:3]] == neutral['rows'][:3]

        opened = observe(session='open')
        assert opened['scored_count'] == 0
        assert opened['as_of'] == '2024-01-03T09:25:00+08:00'
        assert opened['evaluation'] == {'horizon': 1, 'start_day': days[0], 'end_day': days[1],
                                         'paired_count': 0, 'ic': None, 'rank_ic': None}
        assert opened['rows'][-1]['forward_return'] is None


def test_research_tied_ranks_and_missing_forward_window(setup):
    from quant_workbench.factors.research import ResearchRequest, directed_ranks, evaluate, research
    from quant_workbench.infrastructure.datasets import DatasetRepository

    engine, _, request = setup
    assert directed_ranks({'A': 1, 'B': 1, 'C': 3}, 'high') == {'A': -.5, 'B': -.5, 'C': 1}
    assert evaluate({'A': 0, 'B': 0}, {'A': .1, 'B': .2}, 1, None, None)['rank_ic'] is None
    dataset, _ = DatasetRepository(engine).get(request.snapshot)
    result = research(engine, ResearchRequest(snapshot=request.snapshot, day=dataset.calendar[-1], session='close',
        symbols=('SYN0001',), factors=({'kind': 'volatility', 'lookback': 1},), forward_horizon=1))
    assert result['rows'] == [{'symbol': 'SYN0001', 'values': [0], 'normalized': [0], 'score': 0, 'forward_return': None}]
    assert result['evaluation']['end_day'] is None


def test_research_python_factor_uses_saved_parameters_and_visible_closes(setup):
    from quant_workbench.factors.research import ResearchRequest, research
    from quant_workbench.infrastructure.datasets import DatasetRepository

    engine, _, request = setup
    repository = FactorRepository(engine)
    version = repository.save(FactorDraft(name='参数因子',
        code='def factor(closes, params):\n    return (closes[-1] - closes[0]) * params["scale"]',
        parameters={'scale': 2}))
    repository.save(FactorDraft(name='参数因子', code=version['code'], parent=version['id'],
                               parameters={'scale': 10}))
    data, _ = DatasetRepository(engine).get(request.snapshot)
    result = research(engine, ResearchRequest(snapshot=request.snapshot, day=data.calendar[3], session='open',
        symbols=('SYN0001',), factors=({'kind': 'python', 'lookback': 2, 'version_id': version['id']},)))
    closes = [bar.close_cents for bar in data.bars if bar.symbol == 'SYN0001']
    assert result['components'][0]['version_id'] == version['id']
    assert result['rows'][0]['values'] == [2 * (closes[2] - closes[0])]
