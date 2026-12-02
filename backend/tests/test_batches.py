from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from workbench_client import AuthenticatedClient as TestClient

from quant_workbench.config import Settings
from quant_workbench.main import create_app
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.price_limits import price_band
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.jobs.service import JobRepository
from quant_workbench.jobs.worker import JobManager
from quant_workbench.backtest.engine import run
from quant_workbench.strategies.builtin import EqualWeight
from test_jobs import setup, wait
from test_backtest import free_config


def csv(symbol='SH.600000',days=('2024-01-02','2024-01-03'),price='10'):
    return 'date,symbol,open,high,low,close,volume\n'+''.join(f'{d},{symbol},{price},{price},{price},{price},100000\n' for d in days)


@pytest.mark.parametrize('symbol,day,st,expected',[
    ('SH.600000','2024-01-02',False,(1100,900)),('SH.600000','2024-01-02',True,(1050,950)),
    ('SH.600000','2026-07-06',True,(1100,900)),('SZ.300001','2020-08-21',False,(1100,900)),
    ('SZ.300001','2020-08-24',False,(1200,800)),('SH.688001','2024-01-02',True,(1200,800)),
    ('BJ.920001','2024-01-02',False,(1300,700)),
])
def test_policy_dates(symbol,day,st,expected):
    assert price_band(symbol,date.fromisoformat(day),1000,is_st=st)==expected


def test_rounding_ipo_and_unsupported_history():
    assert price_band('SH.600000',date(2024,1,2),1005)==(1106,905)
    assert price_band('SZ.300001',date(2024,1,2),None,listing_session=3)==(0,0)
    assert price_band('BJ.920001',date(2024,1,2),None,listing_session=1)==(0,0)
    assert price_band('SH.600000',date(2024,1,2),None)==(None,None)
    with pytest.raises(ValueError,match='历史'):
        price_band('SH.600000',date(1991,1,2),1000)
    with pytest.raises(ValueError,match='IPO'):
        price_band('SH.600000',date(2020,1,2),1000,listing_session=1)


def test_filename_and_chinese_headers():
    text='日期,开盘,最高,最低,收盘,成交量\n2024-01-02,10,10,10,10,100\n2024-01-03,10,10,10,10,100\n'
    assert parse_csv(text,'600000.SH.csv').instruments[0].symbol=='SH.600000'
    assert parse_csv(text,'000001.csv').instruments[0].symbol=='SZ.000001'
    with pytest.raises(ValueError):parse_csv(text,'unknown.csv')


def test_batch_coverage_duplicate_conflict_and_preview(setup):
    engine,_,_=setup;repo=BatchRepository(engine);datasets=DatasetRepository(engine)
    first=repo.upload(parse_csv(csv()))['id']
    second=repo.upload(parse_csv(csv('SZ.000001',('2024-01-03','2024-01-04'))))['id']
    identity=repo.finalize([first,second,first]);summary=datasets.describe(identity)
    assert summary['start']=='2024-01-02' and summary['end']=='2024-01-04'
    assert summary['common_start']==summary['common_end']=='2024-01-03'
    assert summary['quality']['rows']==4
    assert len(summary['coverage'])==2
    batch,_=datasets.get(identity)
    assert repo.preview(batch.value,2,1)[0]['symbol']=='SZ.000001'
    extension=repo.upload(parse_csv(csv(days=('2024-01-03','2024-01-04'))))['id']
    merged=datasets.describe(repo.finalize([first,extension]))
    assert merged['quality']['rows']==3
    conflict=repo.upload(parse_csv(csv(price='11')))['id']
    with pytest.raises(ValueError,match='冲突'):repo.finalize([first,conflict])


def test_batch_api_and_worker_uses_shards(setup):
    engine,url,request=setup
    app=create_app(Settings(database_url=url,jobs_enabled=False,_env_file=None))
    with TestClient(app,base_url='http://localhost') as client:
        assert client.post('/api/v1/datasets/batch-files',content=csv()).status_code==403
        headers={'origin':'http://localhost:5173','X-Workbench-Token':client.get('/api/v1/session').json()['token']}
        uploaded=client.post('/api/v1/datasets/batch-files',content=csv(),headers=headers)
        assert uploaded.status_code==200,uploaded.text
        response=client.post('/api/v1/datasets/batch-finish',json={'files':[uploaded.json()['id']]},headers=headers)
        assert response.status_code==200,response.text
        identity=response.json()['id']
        preview=client.get(f'/api/v1/datasets/{identity}/bars').json()
        assert preview['total']==2 and len(preview['items'])==2
    parameters=request.model_copy(update={'snapshot':identity,'data_source':'local','start':date(2024,1,2),'end':date(2024,1,3),'universe':'synthetic_all','symbols':()})
    repo=JobRepository(engine);job=repo.submit(parameters,str(uuid4()))
    assert 'bars' not in job['manifest']['data']
    manager=JobManager(engine);manager.start()
    try:
        result=wait(repo,job['id'])
        assert result['status']=='succeeded',result['error']
        from quant_workbench.infrastructure.results import read_page
        assert result['result']['storage']=='chunked-v1'
        assert read_page(engine,result['result'],'orders',0,20)[0][0]['status']=='filled'
        replay=repo.replay(job['id'],str(uuid4()))
        repeated=wait(repo,replay['id'])
        assert repeated['status']=='succeeded',repeated['error']
        assert repeated['result_hash']==result['result_hash']
    finally:manager.stop()


def test_missing_held_rows_not_silently_filled():
    text=csv(days=('2024-01-02','2024-01-03'))+csv('SZ.000001',('2024-01-02','2024-01-03','2024-01-04')).split('\n',1)[1]
    with pytest.raises(ValueError,match='持仓证券缺少行情'):
        run(parse_csv(text),EqualWeight(),free_config(initial_cash_cents=10000000,lot_size=100))


def test_saved_momentum_window_from_web_submission(setup):
    engine, url, _ = setup
    repo = BatchRepository(engine)
    days = ('2024-01-02', '2024-01-03', '2024-01-04', '2024-01-05')
    snapshot = repo.finalize([repo.upload(parse_csv(csv(days=days)))['id']])
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with TestClient(app, base_url='http://localhost') as client:
        headers = {'origin':'http://localhost:5173', 'X-Workbench-Token':client.get('/api/v1/session').json()['token']}
        saved = client.post('/api/v1/strategies', headers=headers, json={
            'name':'窗口校验', 'template':'momentum', 'lookback':2, 'top':1, 'target_weight':'.40'})
        assert saved.status_code == 200, saved.text
        from urllib.parse import quote
        index = client.post('/api/v1/backtests/index-benchmark', headers=headers | {
            'X-File-Name': quote('000001 上证指数.csv')},
            content=('日期,开盘价,收盘价\n' + ''.join(f'{day},100,{100 + n}\n' for n, day in enumerate(days))).encode())
        assert index.status_code == 200, index.text
        names = client.post('/api/v1/datasets/security-names', headers=headers,
                            content='code,name\n600000,浦发银行\n'.encode())
        assert names.json() == {'count': 1}
        response = client.post('/api/v1/backtests', headers=headers, json={
            'request_key':str(uuid4()), 'parameters':{
                'strategy_id':saved.json()['id'], 'snapshot':snapshot, 'data_source':'local',
                'start':days[1], 'end':days[-1], 'benchmark_index': index.json(),
                'config':{'initial_cash_cents':10000000, 'fee_rate':0, 'slippage_bps':0, 'benchmark':'index'}}})
        assert response.status_code == 202, response.text
        identity = response.json()['id']
        manager = JobManager(engine)
        manager.start()
        try:
            job = wait(JobRepository(engine), identity)
            assert job['status'] == 'succeeded', job['error']
            orders = client.get(f'/api/v1/backtests/{identity}/results/orders').json()
            assert orders['total'] == 1
            order = orders['items'][0]
            assert (order['signal_date'], order['trade_date'], order['quantity'], order['status']) == (
                days[2], days[3], 4000, 'filled')
            report = client.get(f'/api/v1/backtests/{identity}/report').json()
            assert report['benchmark_name'] == '上证指数（000001）' and report['benchmark_nav'] == 1.03
            assert report['metrics']['trading_periods'] == 3
            assert report['metrics']['average_daily_turnover'] == pytest.approx(.4 / 2 / 3)
            joined = client.get(f'/api/v1/backtests/{identity}/results/daily?offset=2&limit=1').json()
            assert joined['total'] == 3 and joined['names'] == {'SH.600000': '浦发银行'}
            assert joined['items'][0]['held_symbols'] == joined['items'][0]['filled_symbols'] == ['SH.600000']
            from csv import DictReader
            export = client.get(f'/api/v1/backtests/{identity}/results/daily.csv')
            assert export.status_code == 200 and export.content.startswith(b'\xef\xbb\xbf')
            assert export.headers['content-type'] == 'text/csv; charset=utf-8'
            assert 'attachment;' in export.headers['content-disposition']
            exported = list(DictReader(export.content.decode('utf-8-sig').splitlines()))
            assert [row['日期'] for row in exported] == list(days[1:])
            assert exported[-1]['基准净值'] == '1.0300'
            assert exported[-1]['收盘持有证券'] == exported[-1]['当日成交证券'] == '浦发银行（600000）'
        finally:
            manager.stop()


def test_sparse_first_day_excludes_future_security():
    from test_backtest import Scripted
    text=csv(days=('2024-01-02','2024-01-03','2024-01-04'))+csv('SZ.000001',('2024-01-03','2024-01-04')).split('\n',1)[1]
    strategy=Scripted([{},{}])
    result=run(parse_csv(text),strategy,free_config())
    assert strategy.contexts[0].symbols==('SH.600000',)
    assert strategy.contexts[1].symbols==('SH.600000','SZ.000001')
    assert result.curve[-1].benchmark_nav==1
