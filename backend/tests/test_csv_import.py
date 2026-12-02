from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from workbench_client import AuthenticatedClient as TestClient

from quant_workbench.config import Settings
from quant_workbench.main import create_app
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.jobs.service import JobRepository
from quant_workbench.jobs.worker import JobManager
from quant_workbench.backtest.metrics import summarize
from test_jobs import setup, wait

CSV = ('date,symbol,open,high,low,close,volume,suspended,limit_up,limit_down\n'
       '2024-01-02,SH.600000,10,10.2,9.9,10.1,100000,0,11,9\n'
       '2024-01-03,SH.600000,10.1,10.3,10,10.2,120000,0,11.11,9.09\n')


def test_csv_values_provenance_and_reordering():
    dataset = parse_csv('\ufeff'+CSV)
    assert dataset.is_synthetic is False
    assert dataset.bars[0].open_cents == 1000
    assert dataset.bars[1].close_cents == 1020
    assert dataset.bars[0].available_at.hour == 16
    lines=CSV.splitlines()
    reversed_columns='\n'.join(','.join(reversed(line.split(','))) for line in lines)
    assert parse_csv(reversed_columns) == dataset


def test_stock_export_normalizes_volume_turnover_and_halts():
    text = ('日期,开盘,最高,最低,收盘,成交量,成交额,换手率,是否ST,是否星ST\n'
            '2024-01-02,10,11,9,10,150000.0,1500000,0.0259955884638991,0,1\n'
            '2024-01-03,10,11,9,10,150000.0,1750000,0.025,0,0\n'
            '2024-01-04,0,0,0,10,0.0,0,0,0,0\n')
    first, fallback, halted = parse_csv(text, '000001 不复权.csv').bars
    assert first.volume_shares == fallback.volume_shares == 150000
    assert first.turnover_rate == Decimal('2.59955885') and first.is_st
    assert fallback.turnover_rate == Decimal('2.5') and not fallback.is_st
    assert halted.suspended and halted.volume_shares == 0
    assert halted.open_cents == halted.high_cents == halted.low_cents == halted.close_cents == 1000

    lots_row = '2024-01-05,10,11,9,10,1200,1200000,0.6,0,0\n'
    with pytest.raises(ValueError, match='第 3 行.*无法确认成交量单位'):
        parse_csv(text + lots_row, '000001 不复权.csv')
    mixed = ''.join(line for line in text.splitlines(keepends=True) if '2024-01-03' not in line) + lots_row
    assert parse_csv(mixed, '000001 不复权.csv').bars[-1].turnover_rate == Decimal('0.6')
    assert parse_csv(mixed, '000001 不复权.csv').bars[-1].volume_shares == 120000


@pytest.mark.parametrize('filename', ['000001 前复权.csv', '000001 后复权.csv', '000001_hfq.csv'])
def test_adjusted_filenames_cannot_supply_execution_prices(filename):
    with pytest.raises(ValueError, match='不复权'):
        parse_csv(CSV, filename)


@pytest.mark.parametrize('text,reason',[
    (CSV.replace('date,symbol','date,date'),'第 1 行'),
    (CSV.replace('10,10.2','10.001,10.2'),'第 2 行'),
    (CSV.replace('100000','1.5'),'第 2 行'),
    (CSV+CSV.splitlines()[1]+'\n','重复'),
    (CSV.replace('10,10.2','12,10.2'),'第 2 行'),
    (CSV.replace('100000,0','100000,1'),'第 2 行'),
    (CSV.replace('11,9','11,0'),'成对'),
])
def test_csv_rejects_bad_rows(text,reason):
    with pytest.raises(ValueError,match=reason):
        parse_csv(text)


def test_csv_api_atomic_import_and_worker(setup):
    engine,url,request=setup
    app=create_app(Settings(database_url=url,jobs_enabled=False,_env_file=None))
    with TestClient(app,base_url='http://localhost') as client:
        assert client.post('/api/v1/datasets/import-csv',content=CSV).status_code==403
        headers={'origin':'http://localhost:5173','X-Workbench-Token':client.get('/api/v1/session').json()['token'],'content-type':'text/csv'}
        assert client.post('/api/v1/datasets/import-csv',content=CSV.replace('100000','-1'),headers=headers).status_code==422
        response=client.post('/api/v1/datasets/import-csv',content=CSV,headers=headers)
        assert response.status_code==200,response.text
        summary=response.json()
        assert not summary['is_synthetic']
        assert client.post('/api/v1/datasets/import-csv',content=CSV,headers=headers).json()['id']==summary['id']
    data,_=DatasetRepository(engine).get(summary['id'])
    parameters=request.model_copy(update={'snapshot':summary['id'],'data_source':'local','start':data.calendar[0],'end':data.calendar[-1],'universe':'synthetic_all','symbols':(),
        'config':request.config.model_copy(update={'fee_rate':Decimal('.001')})})
    repo=JobRepository(engine)
    job=repo.submit(parameters,str(uuid4()))
    manager=JobManager(engine);manager.start()
    try:
        finished=wait(repo,job['id'])
        assert finished['status']=='succeeded',finished['error']
        assert finished['result']['is_synthetic'] is False
        assert finished['result']['orders'][0]['symbol']=='SH.600000'
        assert finished['result']['metrics']['max_drawdown']>=0
    finally:
        manager.stop()


def test_missing_limits_are_inferred_for_backtest(setup):
    from quant_workbench.backtest.engine import run
    from quant_workbench.strategies.builtin import EqualWeight
    engine,_,request=setup
    data=parse_csv(CSV.replace('11,9',',').replace('11.11,9.09',','))
    identity=DatasetRepository(engine).save(data)
    JobRepository(engine).submit(request.model_copy(update={'snapshot':identity,'data_source':'local','start':data.calendar[0],'end':data.calendar[-1], 'symbols':('SH.600000',)}),str(uuid4()))
    result=run(data,EqualWeight(),request.config)
    assert result.orders[0].status == 'filled'


def test_metrics_hand_calculation():
    result=summarize([SimpleNamespace(equity_cents=v) for v in (110,88,99)],100)
    assert result['max_drawdown']==pytest.approx(.2)
    assert result['total_return']==pytest.approx(-.01)
    assert result['positive_day_ratio']==pytest.approx(2/3)
    flat=summarize([SimpleNamespace(equity_cents=100)]*3,100)
    assert flat['sharpe'] is None
    assert flat['annual_volatility']==0


def test_report_uses_weekly_equity_cycles_and_unrecovered_drawdown():
    from quant_workbench.backtest.report import report_metrics

    days = ('2024-01-02', '2024-01-03', '2024-01-05', '2024-01-08', '2024-01-09')
    curve = [{'trade_date': day, 'equity_cents': equity} for day, equity in zip(days, (110, 100, 90, 99, 108))]
    report = report_metrics(curve, {'config': {'initial_cash_cents': 100, 'frequency': 'weekly'},
                                    'metrics': {'turnover': .5}})
    assert (report['trading_periods'], report['winning_periods'], report['losing_periods']) == (2, 1, 1)
    assert report['period_win_rate'] == .5
    assert report['profit_loss_ratio'] == pytest.approx(2)
    assert report['average_period_return'] == pytest.approx(.05)
    assert report['max_period_gain'] == pytest.approx(.2)
    assert report['max_period_loss'] == pytest.approx(-.1)
    assert report['max_drawdown_days'] == 4
    assert report['average_daily_turnover'] == .1
