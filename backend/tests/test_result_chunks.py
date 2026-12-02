from datetime import date
from uuid import uuid4

import pytest
from workbench_client import AuthenticatedClient as TestClient
from sqlalchemy import event, text

from quant_workbench.backtest.models import BacktestConfig, BacktestResult, EquityPoint, Fees, OrderResult
from quant_workbench.config import Settings
from quant_workbench.infrastructure.results import ResultWriter, read_page
from quant_workbench.jobs.service import JobRepository, encode, digest
from quant_workbench.main import create_app
from test_jobs import setup


def test_chunk_boundaries_api_publication_and_corruption(setup):
    engine,url,request=setup
    repo=JobRepository(engine);job=repo.submit(request,str(uuid4()))
    writer=ResultWriter(engine)
    day=date(2024,1,2)
    for i in range(1005):
        writer.order(OrderResult(day,day,f'SYN{i:04d}','buy',100,'filled',None,1000,Fees(0,0,0)))
    positions=tuple((f'SYN{i:04d}',100) for i in range(2105))
    writer.point(EquityPoint(day,100,210500000,210500100,positions,positions,1,0))
    result=writer.finish(BacktestResult('test','1',BacktestConfig(),(),()))
    assert len(result['pages']['holdings'][str(day)])==3
    rows,total=read_page(engine,result,'orders',995,20)
    assert total==1005 and len(rows)==10
    assert [r['row_index'] for r in rows]==list(range(995,1005))
    statements=[]
    def record(conn,cursor,statement,parameters,context,many):
        if 'result_chunks' in statement:statements.append(statement)
    event.listen(engine,'before_cursor_execute',record)
    try:
        rows,total=read_page(engine,result,'holdings',2000,20,day)
        assert total==2105 and rows[0]['symbol']=='SYN2000'
        assert len(statements)==1  # One addressed chunk, not a scan of every result row.
    finally:event.remove(engine,'before_cursor_execute',record)
    with TestClient(create_app(Settings(database_url=url,jobs_enabled=False,_env_file=None)),base_url='http://localhost') as client:
        path='/api/v1/backtests/'+job['id']
        assert client.get(path+'/results/orders').json()['total']==0  # Unpublished partial chunks stay invisible.
        payload=encode(result)
        repo.transition(job['id'],('queued',),status='succeeded',result=payload,result_hash=digest(payload))
        brief=client.get(path+'?view=summary').json()['result']
        assert brief['summary']['filled']==1005 and 'pages' not in brief and brief['curve']==[]
        response=client.get(path+'/results/holdings?day=2024-01-02&offset=2000&limit=20')
        assert response.status_code==200 and response.json()['items'][0]['symbol']=='SYN2000'
        assert client.get(path+'/results/holdings').status_code==422
        assert client.get(path+'/results/orders?offset=99999').json()['items']==[]
        damaged=result['pages']['holdings'][str(day)][0]['id']
        with engine.begin() as conn:
            conn.execute(text('UPDATE result_chunks SET payload=:payload WHERE id=:id'),{'payload':'[]','id':damaged})
        assert client.get(path+'/results/holdings?day=2024-01-02').status_code==422
        assert client.get(path+'/results/holdings?day=2024-01-02&offset=2000').status_code==200
        with pytest.raises(ValueError,match='完整性'):
            ResultWriter(engine).store([{'symbol':s,'quantity':q,'sellable':q} for s,q in positions[:1000]])
