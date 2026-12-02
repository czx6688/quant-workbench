import logging
from typing import Annotated
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from quant_workbench.api.backtests import csv_body, require_local_write
from quant_workbench.data.contracts import Contract
from quant_workbench.data.financial_data import parse_financial_csv
from quant_workbench.infrastructure.datasets import DatasetRepository, SnapshotCorruptError
from quant_workbench.infrastructure.financial_data import FinancialRepository

router = APIRouter(prefix="/api/v1/datasets", tags=["synthetic datasets"])
logger = logging.getLogger(__name__)


def repository(request: Request) -> DatasetRepository:
    return DatasetRepository(request.app.state.engine)


def guarded(operation):
    try:
        return operation()
    except KeyError:
        raise HTTPException(404, detail={"code": "DATASET_NOT_FOUND", "message": "未找到数据快照。"})
    except SnapshotCorruptError:
        logger.error("Dataset integrity verification failed")
        raise HTTPException(409, detail={"code": "DATASET_CORRUPT", "message": "快照校验失败，已停止读取。"})
    except ValueError as error:
        raise HTTPException(422, detail={"code": "DATASET_INVALID", "message": str(error)}) from None
    except SQLAlchemyError:
        raise HTTPException(503, detail={"code": "DATABASE_NOT_READY", "message": "数据库未就绪，请检查迁移。"})


@router.get("")
def list_datasets(request: Request, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return guarded(lambda: {"items": repository(request).list(limit, offset), "limit": limit, "offset": offset})


@router.get("/{identity}")
def dataset_detail(request: Request, identity: str = Path(pattern=r"^[0-9a-f]{64}$")):
    return guarded(lambda: repository(request).describe(identity))


@router.get("/{identity}/bars")
def dataset_bars(request: Request, identity: str = Path(pattern=r"^[0-9a-f]{64}$"),
                 limit: int = Query(20, ge=1, le=200), offset: int = Query(0, ge=0)):
    def read():
        dataset, _ = repository(request).get(identity)
        if dataset.schema_version == 'local-batch-v1':
            from quant_workbench.infrastructure.batches import BatchRepository
            return {'is_synthetic':False,'total':dataset.value['rows'],'limit':limit,'offset':offset,
                    'items':BatchRepository(request.app.state.engine).preview(dataset.value,offset,limit)}
        return {"is_synthetic": dataset.is_synthetic, "total": len(dataset.bars), "limit": limit, "offset": offset,
                "items": [bar.model_dump(mode="json") for bar in dataset.bars[offset:offset + limit]]}
    return guarded(read)


@router.get('/{identity}/financial')
def list_financial(request: Request, identity: str = Path(pattern=r'^[0-9a-f]{64}$'),
                   limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    def read():
        items = FinancialRepository(request.app.state.engine).list(identity, offset, limit)
        return {'items': items, 'offset': offset, 'limit': limit}
    return guarded(read)


@router.post('/{identity}/financial/import-csv', dependencies=[Depends(require_local_write)])
async def import_financial_csv(request: Request, identity: str = Path(pattern=r'^[0-9a-f]{64}$')):
    text = await csv_body(request)
    source = unquote(request.headers.get('x-data-source', '')).strip() or '本地 CSV'

    def save():
        return FinancialRepository(request.app.state.engine).save(identity, source, parse_financial_csv(text))
    return await run_in_threadpool(lambda: guarded(save))


class FinancialMerge(Contract):
    versions: tuple[Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')], ...] = Field(min_length=2, max_length=10)
    source: str = Field(default='合并财务资料', max_length=100)


@router.post('/{identity}/financial/merge', dependencies=[Depends(require_local_write)])
def merge_financial(body: FinancialMerge, request: Request, identity: str = Path(pattern=r'^[0-9a-f]{64}$')):
    repository = FinancialRepository(request.app.state.engine)
    return guarded(lambda: repository.merge(identity, body.versions, body.source.strip() or '合并财务资料'))
