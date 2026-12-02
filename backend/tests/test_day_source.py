from dataclasses import asdict
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from quant_workbench.backtest.engine import run
from quant_workbench.backtest.models import BacktestConfig
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.day_source import BatchDaySource
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.datasets import DatasetRepository, SnapshotCorruptError
from quant_workbench.infrastructure.results import read_page
from quant_workbench.jobs.service import JobRepository, RunRequest
from quant_workbench.jobs.worker import JobManager
from quant_workbench.strategies.builtin import EqualWeight, Momentum
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository
from test_jobs import setup, wait


def slow_cache_worker(manifest, pipe, database_url, cache_directory):
    import sqlite3
    import time
    from pathlib import Path
    connection=sqlite3.connect(str(Path(cache_directory)/'daily.db'))
    connection.execute('CREATE TABLE test(value INTEGER)')
    pipe.send(('progress',1))
    time.sleep(20)
    connection.close()


@pytest.mark.parametrize('decision',['open','close','both'])
@pytest.mark.parametrize('frequency',['daily','weekly'])
@pytest.mark.parametrize('strategy',[EqualWeight(),Momentum(2,1)])
def test_stream_matches_orders_positions_benchmark_and_metrics(setup,tmp_path,decision,frequency,strategy):
    engine,_,_=setup
    repo=BatchRepository(engine);ids=[]
    for symbol,prices in [('SH.600000',[10,10.1,10.2,10.1,10.4,10.5]),('SZ.000001',[20,19.9,20.2,20.4,20.1,20.6])]:
        days=['2024-01-02','2024-01-03','2024-01-04','2024-01-05','2024-01-08','2024-01-09']
        rows='date,symbol,open,high,low,close,volume\n'+''.join(f'{d},{symbol},{p},{p},{p},{p},100000\n' for d,p in zip(days,prices))
        ids.append(repo.upload(parse_csv(rows))['id'])
    batch,_=DatasetRepository(engine).get(repo.finalize(ids))
    start,end=date(2024,1,4),date(2024,1,9)
    symbols=set(batch.value['symbols']);limit=3 if isinstance(strategy,Momentum) else 1
    memory=repo.window(batch.value,start,end,symbols,limit)
    config=BacktestConfig(initial_cash_cents=10000000,fee_rate=Decimal('.0003'),decision_time=decision,frequency=frequency,slippage_bps=7)
    expected=run(memory,strategy,config,start=start,end=end)
    with BatchDaySource(repo,batch.value,start,end,symbols,limit,tmp_path/'stream.db') as source:
        actual=run(source,strategy,config,start=start,end=end)
        assert asdict(actual)==asdict(expected)
        assert source.max_daily_rows==2
        assert not hasattr(source,'bars')
    from fastapi.encoders import jsonable_encoder
    from quant_workbench.infrastructure.results import ResultWriter, read_page
    sink=ResultWriter(engine)
    with BatchDaySource(repo,batch.value,start,end,symbols,limit,tmp_path/'chunked.db') as source:
        result=sink.finish(run(source,strategy,config,start=start,end=end,result_sink=sink))
    assert result['metrics']==expected.metrics
    orders,_=read_page(engine,result,'orders',0,100)
    assert [{k:v for k,v in row.items() if k!='row_index'} for row in orders]==jsonable_encoder([asdict(o) for o in expected.orders])
    for point in expected.curve:
        holdings,_=read_page(engine,result,'holdings',0,100,point.trade_date)
        assert [(r['symbol'],r['quantity']) for r in holdings]==list(point.positions)
        assert [(r['symbol'],r['sellable']) for r in holdings]==list(point.sellable)


def test_benchmark_outside_universe_and_no_future_bars(setup,tmp_path):
    from test_batches import csv
    engine,_,_=setup;repo=BatchRepository(engine)
    ids=[repo.upload(parse_csv(csv(symbol)))['id'] for symbol in ('SH.600000','SZ.000001')]
    batch,_=DatasetRepository(engine).get(repo.finalize(ids))
    class Inspect:
        name='inspect';version='1'
        def target_weights(self,ctx):
            assert len(ctx.history['SH.600000'])<=1
            assert all(b.available_at<=ctx.as_of for b in ctx.history['SH.600000'])
            return {'SH.600000':Decimal('.5')}
    with BatchDaySource(repo,batch.value,date(2024,1,2),date(2024,1,3),set(batch.value['symbols']),1,tmp_path/'daily.db') as source:
        result=run(source,Inspect(),BacktestConfig(benchmark='SZ.000001',decision_time='both'),universe=['SH.600000'])
        assert result.curve[-1].benchmark_nav==1
        assert all(order.symbol=='SH.600000' for order in result.orders)


@pytest.mark.parametrize('batch_mode', [False, True], ids=['csv', 'batch'])
def test_job_prices_open_targets_without_current_day_coverage(setup, batch_mode):
    engine, _, _ = setup
    first_day, missing_day, last_day = '2024-01-02', '2024-01-03', '2024-01-04'
    full, sparse = 'SH.600000', 'SZ.000001'
    header = 'date,symbol,open,high,low,close,volume\n'
    full_rows = ''.join(f'{day},{full},10,10,10,10,100000\n' for day in (first_day, missing_day, last_day))
    sparse_rows = ''.join(f'{day},{sparse},10,10,10,10,100000\n' for day in (first_day, last_day))
    if batch_mode:
        batches = BatchRepository(engine)
        shards = [batches.upload(parse_csv(header + rows))['id'] for rows in (full_rows, sparse_rows)]
        snapshot = batches.finalize(shards)
    else:
        snapshot = DatasetRepository(engine).save(parse_csv(header + full_rows + sparse_rows))
    strategy = StrategyRepository(engine).save(StrategyDraft(name='开盘前等权'))
    repository = JobRepository(engine)
    job = repository.submit(RunRequest(
        snapshot=snapshot, strategy_id=strategy['id'], data_source='local', start=missing_day, end=last_day,
        config={'decision_time': 'open', 'fee_rate': 0, 'slippage_bps': 0},
    ), str(uuid4()))
    manager = JobManager(engine)
    manager.start()
    try:
        finished = wait(repository, job['id'])
    finally:
        manager.stop()
    assert finished['status'] == 'succeeded', finished['error']
    result = finished['result']
    if batch_mode:
        orders, _ = read_page(engine, result, 'orders', 0, 20)
        curve, _ = read_page(engine, result, 'curve', 0, 20)
    else:
        orders, curve = result['orders'], result['curve']
    first_orders = [order for order in orders if order['trade_date'] == missing_day]
    assert [(order['symbol'], order['quantity'], order['reason']) for order in first_orders] == [
        (full, 4700, None), (sparse, 4700, 'MISSING_DATA'),
    ]
    assert curve[0]['cash_cents'] == 5_300_000


@pytest.mark.parametrize('with_position', [False, True], ids=['pending-order', 'open-position'])
def test_batch_job_keeps_snapshot_sessions_missing_from_custom_pool(setup, with_position):
    from test_batches import csv

    engine, _, _ = setup
    start, second, missing, end = ('2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05')
    selected = 'SH.600000'
    covered_days = (start, second, end) if with_position else (second, end)
    batches = BatchRepository(engine)
    shards = [
        batches.upload(parse_csv(csv(selected, covered_days)))['id'],
        batches.upload(parse_csv(csv('SZ.000001', (start, second, missing, end))))['id'],
    ]
    snapshot = batches.finalize(shards)
    repository = JobRepository(engine)
    strategy = StrategyRepository(engine).save(StrategyDraft(name='收盘等权'))
    job = repository.submit(RunRequest(
        snapshot=snapshot, strategy_id=strategy['id'], data_source='local', start=start, end=end,
        universe='synthetic_custom', symbols=(selected,),
        config={'fee_rate': 0, 'slippage_bps': 0, 'benchmark': 'cash'},
    ), str(uuid4()))
    manager = JobManager(engine)
    manager.start()
    try:
        finished = wait(repository, job['id'])
    finally:
        manager.stop()
    if with_position:
        assert finished['status'] == 'failed'
        assert finished['result'] is None
        assert f'{missing} 持仓证券缺少行情：{selected}' in finished['error']
    else:
        assert finished['status'] == 'succeeded', finished['error']
        orders, _ = read_page(engine, finished['result'], 'orders', 0, 20)
        curve, _ = read_page(engine, finished['result'], 'curve', 0, 20)
        assert [point['trade_date'] for point in curve] == [start, second, missing, end]
        assert [(order['trade_date'], order['reason']) for order in orders] == [(missing, 'MISSING_DATA')]


def test_stream_checks_shard_integrity_and_closes_failed_cache(setup,tmp_path):
    from sqlalchemy import text
    from test_batches import csv
    engine,_,_=setup;repo=BatchRepository(engine)
    shard=repo.upload(parse_csv(csv()))['id']
    batch,_=DatasetRepository(engine).get(repo.finalize([shard]))
    with engine.begin() as conn:
        conn.execute(text('UPDATE data_shards SET payload=:payload WHERE id=:id'),{'payload':'{}','id':shard})
    path=tmp_path/'broken.db'
    with pytest.raises(SnapshotCorruptError):
        BatchDaySource(repo,batch.value,date(2024,1,2),date(2024,1,3),{'SH.600000'},1,path)
    path.unlink()  # Windows deletion succeeds only after the failed cache connection closes.


def test_cancel_kills_worker_before_removing_owned_temp_files(setup,monkeypatch):
    import time
    from pathlib import Path
    import quant_workbench.jobs.worker as worker
    engine,_,request=setup
    paths=[];factory=worker.tempfile.TemporaryDirectory
    def track(*args,**kwargs):
        directory=factory(*args,**kwargs);paths.append(Path(directory.name));return directory
    monkeypatch.setattr(worker.tempfile,'TemporaryDirectory',track)
    monkeypatch.setattr(worker,'calculate',slow_cache_worker)
    repo=JobRepository(engine);job=repo.submit(request,str(uuid4()))
    manager=worker.JobManager(engine,target=worker.calculate);manager.start()
    try:
        deadline=time.monotonic()+10
        while repo.get(job['id'])['progress']!=1 and time.monotonic()<deadline:time.sleep(.05)
        assert repo.get(job['id'])['progress']==1
        assert paths and paths[0].exists()
        repo.cancel(job['id'])
    finally:manager.stop()
    assert repo.get(job['id'])['status']=='cancelled'
    assert all(not p.exists() for p in paths)
