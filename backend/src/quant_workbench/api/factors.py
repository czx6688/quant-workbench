from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Path, Query, Request

from quant_workbench.api.backtests import guarded, require_local_write
from quant_workbench.factors.repository import FactorDraft, FactorRepository
from quant_workbench.factors.catalog import catalog_items
from quant_workbench.factors.momentum import preview
from quant_workbench.factors.research import ResearchRequest, research

router = APIRouter(prefix='/api/v1/factors', tags=['factor drafts'])


@router.get('')
def list_factors(request: Request):
    return guarded(lambda: {'items': FactorRepository(request.app.state.engine).list()})


@router.post('', dependencies=[Depends(require_local_write)])
def save_factor(body: FactorDraft, request: Request):
    return guarded(lambda: FactorRepository(request.app.state.engine).save(body))


@router.get('/catalog')
def factor_catalog():
    return {'items': catalog_items()}


@router.get('/{identity}')
def factor_detail(request: Request, identity: str = Path(pattern=r'^[0-9a-f]{64}$')):
    return guarded(lambda: FactorRepository(request.app.state.engine).get(identity))


@router.get('/builtin/momentum')
def momentum(request: Request, day: date, session: Literal['open', 'close'],
             snapshot: str = Query(pattern=r'^[0-9a-f]{64}$'), symbol: str = Query(min_length=1, max_length=20),
             lookback: int = Query(ge=1, le=503), market_history_id: str | None = Query(default=None, pattern=r'^[0-9a-f]{64}$')):
    return guarded(lambda: preview(request.app.state.engine, snapshot, symbol, day, session, lookback, market_history_id))


@router.post('/research', dependencies=[Depends(require_local_write)])
def factor_research(body: ResearchRequest, request: Request):
    return guarded(lambda: research(request.app.state.engine, body))
