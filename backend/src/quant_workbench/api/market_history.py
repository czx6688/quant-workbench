from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from quant_workbench.api.backtests import guarded, require_local_write
from quant_workbench.data.market_history import MarketHistory, MarketHistoryView, UniverseKey, session_as_of
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository

router = APIRouter(prefix='/api/v1/market-history', tags=['historical market metadata'])
VERSION_PATTERN = r'^[0-9a-f]{64}$'
MAX_UPLOAD_BYTES = 32 * 1024 * 1024


@router.get('')
def list_versions(request: Request, snapshot: str = Query(pattern=VERSION_PATTERN),
                  limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return guarded(lambda: {'items': MarketHistoryRepository(request.app.state.engine).list(snapshot, offset, limit),
                            'offset': offset, 'limit': limit})


@router.post('', dependencies=[Depends(require_local_write)])
async def import_version(request: Request):
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, detail={'message': '历史资料 JSON 单次不能超过 32 MiB'})
        body.extend(chunk)

    def read():
        try:
            history = MarketHistory.model_validate_json(body.decode('utf-8-sig'))
        except UnicodeDecodeError:
            raise ValueError('请将历史资料保存为 UTF-8 JSON') from None
        except ValidationError as error:
            issues = error.errors(include_url=False, include_context=False, include_input=False)[:5]
            raise ValueError('；'.join(f'{".".join(map(str, issue["loc"]))} {issue["msg"]}'.strip()
                                      for issue in issues)) from None
        return MarketHistoryRepository(request.app.state.engine).save(history)

    return await run_in_threadpool(lambda: guarded(read))


@router.get('/{identity}')
def version(request: Request, identity: str = Path(pattern=VERSION_PATTERN)):
    return guarded(lambda: MarketHistoryRepository(request.app.state.engine).describe(identity))


@router.get('/{identity}/members')
def members(request: Request, universe: UniverseKey, day: date, session: Literal['open', 'close'],
            identity: str = Path(pattern=VERSION_PATTERN)):
    def read():
        engine = request.app.state.engine
        repository = MarketHistoryRepository(engine)
        history, _ = repository.get(identity)
        dataset, _ = DatasetRepository(engine).get(history.snapshot)
        if day not in dataset.calendar:
            raise ValueError('所选日期不在快照交易日历中')
        view = MarketHistoryView(history)
        as_of = session_as_of(day, session)
        return {'id': identity, 'universe': universe, 'day': day, 'as_of': as_of,
                'members': view.members(universe, day, as_of)}
    return guarded(read)
