from datetime import date
from uuid import uuid4
import pytest
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.results import read_page
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository, SavedStrategy
from quant_workbench.jobs.service import JobRepository
from quant_workbench.jobs.worker import JobManager
from test_jobs import setup, wait


def test_python_strategy_versions_are_inert_and_not_runnable(setup,tmp_path):
    engine,_,request=setup
    marker=tmp_path/'not-executed'
    code=f'from pathlib import Path\nPath({str(marker)!r}).write_text("executed")'
    repo=StrategyRepository(engine)
    first=repo.save(StrategyDraft(name='研究草稿',template='python_draft',code=code))
    second=repo.save(StrategyDraft(name='研究草稿',template='python_draft',code='# revised',parent=first['id']))
    assert second['version']==2 and repo.get(first['id'])['code']==code
    assert not marker.exists()
    with pytest.raises(ValueError,match='不能回测'):
        JobRepository(engine).submit(request.model_copy(update={'strategy_id':first['id']}),str(uuid4()))
    with pytest.raises(ValueError,match='不能回测'):SavedStrategy(first)


def test_explicit_python_strategy_is_frozen_and_uses_only_visible_streamed_closes(setup):
    engine, _, request = setup
    csv = (
        'date,symbol,open,high,low,close,volume\n'
        '2024-01-02,SH.600000,10.00,10.00,10.00,10.00,100000\n'
        '2024-01-03,SH.600000,10.10,10.10,10.10,10.10,100000\n'
        '2024-01-04,SH.600000,10.20,10.20,10.20,10.20,100000\n'
    )
    batches = BatchRepository(engine)
    snapshot = batches.finalize([batches.upload(parse_csv(csv))['id']])
    strategies = StrategyRepository(engine)
    code = """def strategy(closes, params):
    series = closes['SH.600000']
    if len(series) == 2 and series[-1] == 1010:
        return {'SH.600000': params['target_weight']}
    return {}
"""
    saved = strategies.save(StrategyDraft(name='时点 Python', template='python_subset',
                                          code=code, lookback=1, target_weight='.50'))
    with pytest.raises(ValueError):
        strategies.save(StrategyDraft(name='无效 Python', template='python_subset',
                                      code='from pathlib import Path'))
    repo = JobRepository(engine)
    base = request.model_copy(update={
        'snapshot': snapshot, 'start': date(2024, 1, 3), 'end': date(2024, 1, 4),
        'symbols': ('SH.600000',), 'data_source': 'local', 'strategy_id': saved['id'],
    })
    jobs = []
    for session in ('open', 'close'):
        configured = base.model_copy(update={'config': base.config.model_copy(update={'decision_time': session})})
        jobs.append(repo.submit(configured, str(uuid4())))
    manager = JobManager(engine)
    manager.start()
    try:
        for job, signal_date in zip(jobs, ('2024-01-04', '2024-01-03')):
            finished = wait(repo, job['id'])
            assert finished['status'] == 'succeeded', finished['error']
            manifest = finished['manifest']
            assert manifest['python_runner'] == 'python_subset_v1'
            assert manifest['strategy_definition']['id'] == saved['id']
            rows, count = read_page(engine, finished['result'], 'orders', 0, 20)
            assert count == 1
            assert rows[0]['status'] == 'filled'
            assert rows[0]['signal_date'] == signal_date
            assert rows[0]['trade_date'] == '2024-01-04'
        requeued = repo.replay(jobs[-1]['id'], str(uuid4()))
        assert wait(repo, requeued['id'])['result_hash'] == finished['result_hash']
    finally:
        manager.stop()
