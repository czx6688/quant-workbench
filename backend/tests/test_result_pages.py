from datetime import date,timedelta
from uuid import uuid4
from workbench_client import AuthenticatedClient as TestClient
from sqlalchemy import text
from quant_workbench.main import create_app
from quant_workbench.config import Settings
from quant_workbench.jobs.service import JobRepository,encode,digest
from test_jobs import setup


def test_summary_pages_holdings_bounds_and_integrity(setup):
    engine,url,request=setup;repo=JobRepository(engine);job=repo.submit(request,str(uuid4()))
    curve=[{'trade_date':str(date(2024,1,2)+timedelta(days=i)),'cash_cents':100,'market_value_cents':900,'equity_cents':1000,
            'positions':[[f'SYN{n:04d}',100] for n in range(25)],'sellable':[[f'SYN{n:04d}',0] for n in range(25)],'benchmark_nav':1,'excess_return':0} for i in range(45)]
    result={'config':{'initial_cash_cents':1000},'metrics':{},'curve':curve,'orders':[{'status':'filled','symbol':f'SYN{i:04d}'} for i in range(45)]}
    payload=encode(result);repo.transition(job['id'],('queued',),status='succeeded',result=payload,result_hash=digest(payload))
    with TestClient(create_app(Settings(database_url=url,jobs_enabled=False,_env_file=None)),base_url='http://localhost') as client:
        path='/api/v1/backtests/'+job['id']
        brief=client.get(path+'?view=summary').json()
        assert brief['result']['curve']==[] and brief['result']['orders']==[]
        assert brief['result']['summary']['filled']==45
        assert brief['result']['summary']['final_equity_cents']==1000
        assert client.get(path).json()['result']==result
        nav = client.get(path+'/nav').json()['points']
        assert len(nav) == 45 and nav[-1] == {'day':curve[-1]['trade_date'], 'strategy':1, 'benchmark':1}
        page=client.get(path+'/results/curve?offset=20&limit=20').json()
        assert page['total']==45 and len(page['items'])==20
        assert page['items'][0]['trade_date']==curve[20]['trade_date']
        assert 'positions' not in page['items'][0] and page['items'][0]['position_count']==25
        holdings=client.get(path+'/results/holdings?day=2024-01-02&offset=20&limit=20').json()
        assert holdings['total']==25 and len(holdings['items'])==5
        assert holdings['items'][0]=={'symbol':'SYN0020','quantity':100,'sellable':0}
        assert client.get(path+'/results/orders?offset=44').json()['items'][0]['row_index']==44
        assert client.get(path+'/results/orders?offset=100').json()['items']==[]
        assert client.get(path+'/results/orders?limit=101').status_code==422
        assert client.get(path+'/results/orders?offset=-1').status_code==422
        assert client.get(path+'/results/holdings').status_code==422
        assert client.get(path+'/results/holdings?day=1990-01-01').status_code==422
        with engine.begin() as conn:conn.execute(text('UPDATE backtest_jobs SET result=:value WHERE id=:id'),{'value':'{}','id':job['id']})
        assert client.get(path+'/results/curve').status_code==422
