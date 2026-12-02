"""Local scale check using fabricated CSV contents only; no market-data downloads."""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import time
import tempfile

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from quant_workbench.data.csv_import import parse_csv
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.datasets import DatasetRepository


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--files',type=int,default=5000)
    parser.add_argument('--sessions',type=int,default=20)
    parser.add_argument('--backtest',action='store_true')
    args=parser.parse_args()
    if not 1<=args.files<=6000 or not 2<=args.sessions<=5000:raise ValueError('Invalid scale check size')
    root=Path(__file__).resolve().parents[1]
    scratch = root / 'var'
    scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='qw-bulk-', dir=scratch) as folder:
        path = Path(folder) / 'bulk-check.db'
        url = 'sqlite:///' + path.as_posix()
        config = Config(str(root / 'backend' / 'alembic.ini'))
        config.attributes['database_url'] = url
        command.upgrade(config, 'head')
        engine = create_engine(url)
        try:
            run_check(args, engine, path)
        finally:
            engine.dispose()


def run_check(args, engine, path):
    repo=BatchRepository(engine);ids=[];days=[];day=date(2000,1,3) if args.sessions>1700 else date(2020,1,2)
    while len(days)<args.sessions:
        if day.weekday()<5:days.append(day)
        day+=timedelta(days=1)
    started=time.perf_counter()
    for i in range(args.files):
        symbol=f'SH.{600000+i}'
        text='date,symbol,open,high,low,close,volume\n'+''.join(f'{d},{symbol},10,10,10,10,100000\n' for d in days)
        ids.append(repo.upload(parse_csv(text))['id'])
        if (i+1)%250==0:print(f'uploaded {i+1}/{args.files}',flush=True)
    identity=repo.finalize(ids)
    info=DatasetRepository(engine).describe(identity)
    assert info['quality']['rows']==args.files*args.sessions
    assert info['spec']['instruments']==args.files
    assert len(info['coverage'])==args.files
    result={'files':args.files,'rows':info['quality']['rows'],'seconds':round(time.perf_counter()-started,2),
            'start':info['start'],'end':info['end'],'database_mb':round(path.stat().st_size/1024**2,2),'snapshot':identity}
    if args.backtest:
        from quant_workbench.data.day_source import BatchDaySource
        from quant_workbench.backtest.engine import run
        from quant_workbench.backtest.models import BacktestConfig
        from quant_workbench.strategies.builtin import EqualWeight
        from quant_workbench.infrastructure.results import ResultWriter, read_page, encode
        print('Preparing daily backtest cache...',flush=True)
        batch,_=DatasetRepository(engine).get(identity)
        phase=time.perf_counter()
        with tempfile.TemporaryDirectory(prefix='qw-stream-check-') as cache:
            with BatchDaySource(repo,batch.value,days[0],days[-1],set(batch.value['symbols']),1,Path(cache)/'daily.db',
                progress=lambda n,total:print(f'prepared {n}/{total}',flush=True) if n%500==0 else None) as source:
                result['preparation_seconds']=round(time.perf_counter()-phase,2)
                result['temporary_cache_mb']=round((Path(cache)/'daily.db').stat().st_size/1024**2,2)
                phase=time.perf_counter()
                sink=ResultWriter(engine)
                output=sink.finish(run(source,EqualWeight(),BacktestConfig(initial_cash_cents=1000000000,fee_rate=0,slippage_bps=0),result_sink=sink,
                    progress=lambda n,total:print(f'backtested {n}/{total}',flush=True) if n%100==0 else None))
                assert output['summary']['curve_count']==args.sessions
                assert output['summary']['filled']==args.files and output['summary']['rejected']==0
                assert output['summary']['final_equity_cents']==1000000000
                phase_read=time.perf_counter()
                page_size=min(20,args.files)
                holdings,total=read_page(engine,output,'holdings',args.files-page_size,page_size,days[-1])
                page_ms=round((time.perf_counter()-phase_read)*1000,2)
                assert total==args.files and len(holdings)==page_size
                result.update(backtest_seconds=round(time.perf_counter()-phase,2),streamed_rows=source.prepared_rows,
                              max_daily_rows=source.max_daily_rows,history_bars_per_symbol=source.history_limit,
                              orders=output['summary']['order_count'],equity_cents=output['summary']['final_equity_cents'],
                              result_index_kb=round(len(encode(output).encode('utf-8'))/1024,2),
                              holdings_page_ms=page_ms,
                              holdings_rows=sum(sum(p['count'] for p in refs) for refs in output['pages']['holdings'].values()))
    result['database_mb']=round(path.stat().st_size/1024**2,2)
    if __import__('os').name=='nt':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_=[('cb',wintypes.DWORD),('PageFaultCount',wintypes.DWORD)]+[(name,ctypes.c_size_t) for name in
                ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]
        counters=Counters();counters.cb=ctypes.sizeof(counters)
        kernel=ctypes.WinDLL('kernel32');kernel.GetCurrentProcess.restype=wintypes.HANDLE
        query=ctypes.WinDLL('psapi').GetProcessMemoryInfo
        query.argtypes=[wintypes.HANDLE,ctypes.POINTER(Counters),wintypes.DWORD]
        if query(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb):
            result['peak_working_set_mb']=round(counters.PeakWorkingSetSize/1024**2,2)
    print(json.dumps(result),flush=True)


if __name__=='__main__':main()
