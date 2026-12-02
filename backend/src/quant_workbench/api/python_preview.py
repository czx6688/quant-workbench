from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, StrictFloat, StrictInt, ValidationError
from starlette.concurrency import run_in_threadpool

from quant_workbench.api.backtests import require_local_write
from quant_workbench.code_runner.interpreter import MAX_SOURCE, RunnerError
from quant_workbench.code_runner.preview import PreviewUnavailable, run_preview
from quant_workbench.code_runner.worker import MAX_INPUT_BYTES
from quant_workbench.data.contracts import Contract

router = APIRouter(prefix='/api/v1/python', tags=['python research'])
Prices = list[StrictInt | StrictFloat]


class PreviewRequest(Contract):
    kind: Literal['factor', 'strategy']
    code: str = Field(min_length=1, max_length=MAX_SOURCE)
    closes: Prices | dict[str, Prices]
    parameters: dict = Field(default_factory=dict)


@router.post('/preview', dependencies=[Depends(require_local_write)])
async def preview(request: Request):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_INPUT_BYTES:
            raise HTTPException(413, detail={'message': 'Python 预览输入最多 256 KiB'})
        data.extend(chunk)
    try:
        body = PreviewRequest.model_validate_json(data)
        return await run_in_threadpool(run_preview, body.model_dump())
    except ValidationError:
        raise HTTPException(422, detail={'message': '请检查 Python 代码、收盘价和 JSON 参数格式'}) from None
    except RunnerError as error:
        raise HTTPException(422, detail={'message': str(error)}) from None
    except PreviewUnavailable as error:
        raise HTTPException(503, detail={'message': str(error)}) from None
