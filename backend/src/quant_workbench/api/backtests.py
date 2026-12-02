import secrets
from datetime import date
from uuid import UUID
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Query
from fastapi.responses import StreamingResponse
from typing import Literal
from pydantic import BaseModel, Field, field_validator
from starlette.concurrency import run_in_threadpool
from sqlalchemy.exc import SQLAlchemyError

from quant_workbench.api.auth import rejects_origin, require_local_origin
from quant_workbench.infrastructure.datasets import SnapshotCorruptError
from quant_workbench.jobs.service import JobRepository, RunRequest, UNIVERSES, digest
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository
from quant_workbench.data.contracts import Dataset
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.csv_table import decode_csv
from quant_workbench.data.index_benchmark import parse_index_csv
from quant_workbench.backtest.report import report_metrics
from quant_workbench.backtest.report_export import daily_csv
from quant_workbench.infrastructure.batches import BatchRepository
from quant_workbench.infrastructure.results import read_daily, read_page
from quant_workbench.infrastructure.security_names import import_security_names, security_names

router = APIRouter(prefix='/api/v1', tags=['backtests'])


def require_local_write(request: Request, x_workbench_token: str = Header(default='')):
    require_local_origin(request)
    if not secrets.compare_digest(x_workbench_token, request.app.state.local_token):
        raise HTTPException(403, detail={'message': '本地会话已失效，请刷新页面'})


def guarded(action):
    try:
        return action()
    except KeyError:
        raise HTTPException(404, detail={'message': '未找到任务或数据快照'})
    except (ValueError, SnapshotCorruptError) as error:
        raise HTTPException(422, detail={'message': str(error) if isinstance(error, ValueError) else '数据完整性校验失败'})
    except SQLAlchemyError:
        raise HTTPException(503, detail={'message': '数据库未就绪，请重启一键启动器以升级迁移'})


def public_job(job, compact=False):
    if job.get('result') is not None and job['result'].get('storage') == 'chunked-v1':
        job = job | {'result': {k:v for k,v in job['result'].items() if k != 'pages'}}
    elif compact and job.get('result') is not None:
        value = job['result']
        last = value['curve'][-1]
        summary = {'final_equity_cents':last['equity_cents'],'benchmark_nav':last.get('benchmark_nav'),
                   'excess_return':last.get('excess_return'),'curve_count':len(value['curve']),
                   'order_count':len(value['orders']),'filled':sum(o['status']=='filled' for o in value['orders']),
                   'rejected':sum(o['status']=='rejected' for o in value['orders'])}
        job = job | {'result':{k:v for k,v in value.items() if k not in ('curve','orders')} | {'summary':summary,'curve':[],'orders':[]}}
    manifest = job['manifest']
    visible = {key: value for key, value in manifest.items() if key not in ('runtime', 'data')}
    if index := manifest['request'].get('benchmark_index'):
        visible['request'] = manifest['request'] | {'benchmark_index': {key: index[key] for key in ('code', 'name')}}
    return {key: value for key, value in job.items() if key not in ('manifest', 'request_key')} | {
        'manifest': visible,
        'source_hashes': {path: digest(source) for path, source in manifest['runtime']['sources'].items()},
    }


@router.get('/session')
def session(request: Request):
    if rejects_origin(request):
        raise HTTPException(403)
    from fastapi.responses import JSONResponse
    return JSONResponse({'token': request.app.state.local_token}, headers={'Cache-Control': 'no-store'})


@router.get('/backtests/options')
def options():
    return {'universes': UNIVERSES, 'real_universe_reason': '需要真实行情、历史证券状态及按时点的指数成分数据；当前没有接入',
            'min_date': '1990-01-01', 'max_date': date.today().isoformat()}


@router.get('/strategies')
def strategies(request: Request):
    return guarded(lambda: {'items': StrategyRepository(request.app.state.engine).list()})


@router.post('/strategies', dependencies=[Depends(require_local_write)])
def save_strategy(body: StrategyDraft, request: Request):
    return guarded(lambda: StrategyRepository(request.app.state.engine).save(body))


@router.post('/datasets/import', dependencies=[Depends(require_local_write)])
def import_dataset(body: Dataset, request: Request):
    repository = DatasetRepository(request.app.state.engine)
    return guarded(lambda: repository.describe(repository.save(body)))


@router.post('/datasets/import-csv', dependencies=[Depends(require_local_write)])
async def import_csv(request: Request):
    decoded = await csv_body(request)
    filename = unquote(request.headers.get('x-file-name', ''))[:250]
    repository = DatasetRepository(request.app.state.engine)
    return await run_in_threadpool(lambda: guarded(lambda: repository.describe(repository.save(parse_csv(decoded, filename)))))


async def csv_body(request):
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(413, detail={'message': 'CSV 文件不能超过 10 MB'})
    try:
        return decode_csv(content)
    except ValueError as error:
        raise HTTPException(422, detail={'message': str(error)}) from None


@router.post('/datasets/security-names', dependencies=[Depends(require_local_write)])
async def upload_security_names(request: Request):
    content = await csv_body(request)
    return await run_in_threadpool(lambda: guarded(lambda: import_security_names(request.app.state.engine, content)))


@router.post('/backtests/index-benchmark', dependencies=[Depends(require_local_write)])
async def upload_index_benchmark(request: Request):
    content = await csv_body(request)
    filename = unquote(request.headers.get('x-file-name', ''))[:250]
    return await run_in_threadpool(lambda: guarded(lambda: parse_index_csv(content, filename)))


@router.post('/datasets/batch-files', dependencies=[Depends(require_local_write)])
async def batch_file(request: Request):
    decoded = await csv_body(request)
    filename = unquote(request.headers.get('x-file-name',''))[:250]
    return await run_in_threadpool(lambda: guarded(lambda: BatchRepository(request.app.state.engine).upload_file(
        parse_csv(decoded, filename, allow_one_day=True),
    )))


class BatchFiles(BaseModel):
    files: list[str] = Field(min_length=1,max_length=6000)

    @field_validator('files')
    @classmethod
    def hashes(cls,values):
        import re
        if any(not re.fullmatch('[0-9a-f]{64}',v) for v in values):
            raise ValueError('文件标识格式错误')
        return values


@router.post('/datasets/batch-finish', dependencies=[Depends(require_local_write)])
def batch_finish(body: BatchFiles, request: Request):
    return guarded(lambda: DatasetRepository(request.app.state.engine).describe(BatchRepository(request.app.state.engine).finalize(body.files)))


class Submission(BaseModel):
    request_key: UUID
    parameters: RunRequest


class Replay(BaseModel):
    request_key: UUID


@router.post('/backtests', status_code=202, dependencies=[Depends(require_local_write)])
def submit(body: Submission, request: Request):
    if not body.parameters.strategy_id:
        raise HTTPException(422, detail={'message': '请先在策略研究保存策略，再选择已保存版本'})
    if body.parameters.timeout_seconds is not None or body.parameters.config.lot_size != 100:
        raise HTTPException(422, detail={'message': '网页回测固定一手 100 股，不设置任务超时'})
    return guarded(lambda: public_job(JobRepository(request.app.state.engine).submit(body.parameters, str(body.request_key))))


@router.get('/backtests')
def list_jobs(request: Request):
    return guarded(lambda: {'items': JobRepository(request.app.state.engine).list()})


@router.get('/backtests/{identity}')
def detail(identity: UUID, request: Request, view: Literal['full','summary']='full'):
    return guarded(lambda: public_job(JobRepository(request.app.state.engine).get(str(identity)),compact=view=='summary'))


@router.get('/backtests/{identity}/results/daily.csv')
def export_daily_result(identity: UUID, request: Request):
    def read():
        engine = request.app.state.engine
        job = JobRepository(engine).get(str(identity))
        if job['result'] is None:
            raise HTTPException(409, detail={'message': '回测结果尚未生成'})
        names = security_names(engine, job['manifest'])
        receivables = bool(job['manifest']['request'].get('market_history_id'))
        short_id = str(identity)[:8]
        filename = quote(f'回测-{short_id}-每日权益与证券.csv')
        return StreamingResponse(daily_csv(engine, job['result'], names, receivables=receivables), media_type='text/csv',
                                 headers={'Content-Disposition': f'attachment; filename="backtest-{short_id}-daily.csv"; '
                                                                   f"filename*=UTF-8''{filename}"})
    return guarded(read)


@router.get('/backtests/{identity}/results/{section}')
def result_page(identity: UUID, section: Literal['curve','orders','holdings','daily'], request: Request,
                offset: int=Query(0,ge=0), limit: int=Query(20,ge=1,le=100), day: date | None=None):
    def read():
        job = JobRepository(request.app.state.engine).get(str(identity))
        result = job['result']
        if result is None:
            return {'items':[],'total':0,'offset':offset,'limit':limit,'result_hash':None}
        if section == 'daily':
            engine = request.app.state.engine
            items, total = read_daily(engine, result, offset, limit)
            symbols = {symbol for row in items for symbol in row['held_symbols'] + row['filled_symbols']}
            names = security_names(engine, job['manifest']) if symbols else {}
            return {'items': items, 'total': total, 'offset': offset, 'limit': limit,
                    'names': {s: names[s] for s in symbols if s in names}, 'result_hash': job['result_hash']}
        if result.get('storage') == 'chunked-v1':
            items,total = read_page(request.app.state.engine,result,section,offset,limit,day)
        elif section=='holdings':
            if day is None:
                raise ValueError('查看持仓需要指定交易日')
            point=next((p for p in result['curve'] if p['trade_date']==str(day)),None)
            if point is None:
                raise ValueError('该交易日不在回测结果内')
            sellable=dict(point['sellable'])
            rows=[{'symbol':s,'quantity':q,'sellable':sellable.get(s,0)} for s,q in point['positions']]
            items=rows[offset:offset+limit];total=len(rows)
        elif section=='curve':
            rows=result['curve'];total=len(rows)
            items=[{k:v for k,v in p.items() if k not in ('positions','sellable')} | {'position_count':len(p['positions'])} for p in rows[offset:offset+limit]]
        else:
            rows=result['orders'];total=len(rows)
            items=[v | {'row_index':offset+i} for i,v in enumerate(rows[offset:offset+limit])]
        return {'items':items,'total':total,'offset':offset,'limit':limit,'result_hash':job['result_hash']}
    return guarded(read)


@router.get('/backtests/{identity}/report')
def backtest_report(identity: UUID, request: Request):
    def read():
        engine = request.app.state.engine
        job = JobRepository(engine).get(str(identity))
        result = job['result']
        if result is None:
            return None
        if result.get('storage') == 'chunked-v1':
            curve, _ = read_page(engine, result, 'curve', 0, result['summary']['curve_count'])
        else:
            curve = result['curve']
        parameters = job['manifest']['request']
        benchmark = result['config'].get('benchmark', parameters.get('config', {}).get('benchmark'))
        if index := parameters.get('benchmark_index'):
            name = f"{index['name']}（{index['code']}）"
        elif benchmark == 'cash':
            name = '现金（零收益）'
        elif benchmark == 'synthetic_equal_weight':
            name = '首日开盘成分等权买入持有' if parameters['universe'] == 'historical' else '所选股票集合等权买入持有'
        elif benchmark:
            label = security_names(engine, job['manifest']).get(benchmark)
            name = f'{label}（{benchmark}）买入持有' if label else f'{benchmark} 买入持有'
        else:
            name = '原记录未标注'
        return {'metrics': report_metrics(curve, result), 'benchmark_name': name,
                'benchmark_nav': curve[-1].get('benchmark_nav'), 'excess_return': curve[-1].get('excess_return')}
    return guarded(read)


@router.get('/backtests/{identity}/manifest')
def manifest(identity: UUID, request: Request):
    return guarded(lambda: JobRepository(request.app.state.engine).get(str(identity))['manifest'])


@router.get('/backtests/{identity}/nav')
def nav_series(identity: UUID, request: Request):
    def read():
        engine = request.app.state.engine
        result = JobRepository(engine).get(str(identity))['result']
        if result is None:
            return {'points': []}
        if result.get('storage') == 'chunked-v1':
            curve, _ = read_page(engine, result, 'curve', 0, result['summary']['curve_count'])
        else:
            curve = result['curve']
        initial = result['config']['initial_cash_cents']
        return {'points': [{'day': p['trade_date'], 'strategy': p['equity_cents'] / initial,
                            'benchmark': p.get('benchmark_nav')} for p in curve]}
    return guarded(read)


@router.post('/backtests/{identity}/cancel', dependencies=[Depends(require_local_write)])
def cancel(identity: UUID, request: Request):
    return guarded(lambda: public_job(JobRepository(request.app.state.engine).cancel(str(identity))))


@router.post('/backtests/{identity}/replay', status_code=202, dependencies=[Depends(require_local_write)])
def replay(identity: UUID, body: Replay, request: Request):
    return guarded(lambda: public_job(JobRepository(request.app.state.engine).replay(str(identity), str(body.request_key))))
