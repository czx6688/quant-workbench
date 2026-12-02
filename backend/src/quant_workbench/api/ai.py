from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Column, MetaData, String, Table, Text, select

from quant_workbench.api.backtests import guarded, require_local_write
from quant_workbench.infrastructure.ai_provider import ProviderError

router = APIRouter(prefix='/api/v1/ai', tags=['AI research'])
requests = Table(
    'ai_requests', MetaData(), Column('id', String, primary_key=True),
    Column('created_at', String), Column('decided_at', String), Column('finished_at', String),
    Column('provider', String), Column('provider_revision', String), Column('model', String),
    Column('status', String), Column('message', Text), Column('message_hash', String),
)


class Prompt(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=6000)


def now():
    return datetime.now(timezone.utc).isoformat()


def provider_for(request: Request):
    try:
        from quant_workbench.infrastructure.provider_registry import resolve
        return resolve(request.app.state.engine,request.app.state.settings,'assistant')
    except ProviderError as error:
        raise HTTPException(503, detail={'message': str(error)}) from None


@router.get('/capability')
def capability(request: Request):
    try:
        provider = provider_for(request)
    except HTTPException as error:
        return {'enabled': False, 'reason': error.detail['message']}
    return {'enabled': True, 'provider': provider.endpoint, 'model': provider.model}


def as_public(row, *, pending_text=False):
    return {key: value for key, value in row.items()
            if key != 'provider_revision' and (key != 'message' or pending_text)}


@router.get('/audit')
def audit(request: Request):
    def read():
        with request.app.state.engine.connect() as connection:
            rows = connection.execute(select(requests).order_by(requests.c.created_at.desc(), requests.c.id.desc()).limit(50)).mappings()
            return {'items': [as_public(row) for row in rows]}
    return guarded(read)


@router.post('/requests', dependencies=[Depends(require_local_write)], status_code=201)
def prepare(body: Prompt, request: Request):
    provider = provider_for(request)
    row = {
        'id': str(uuid4()), 'created_at': now(), 'provider': provider.endpoint,
        'provider_revision': provider.revision, 'model': provider.model, 'status': 'pending',
        'message': body.message, 'message_hash': sha256(body.message.encode()).hexdigest(),
    }

    def save():
        with request.app.state.engine.begin() as connection:
            connection.execute(requests.insert().values(**row))
        return as_public(row, pending_text=True)
    return guarded(save)


def change_pending(engine, identity, status, provider=None):
    condition = (requests.c.id == identity) & (requests.c.status == 'pending')
    if provider is not None:
        condition &= requests.c.provider_revision == provider.revision
    with engine.begin() as connection:
        row = connection.execute(
            requests.update().where(condition).values(status=status, decided_at=now()).returning(*requests.c)
        ).mappings().one_or_none()
        if row is None:
            raise HTTPException(409, detail={'message': '该请求已处理，或模型设置已调整，请重新准备请求'})
        connection.execute(requests.update().where(requests.c.id == identity).values(message=None))
        return row


@router.post('/requests/{identity}/cancel', dependencies=[Depends(require_local_write)])
def cancel(identity: UUID, request: Request):
    return guarded(lambda: as_public(change_pending(request.app.state.engine, str(identity), 'cancelled')))


@router.post('/requests/{identity}/approve', dependencies=[Depends(require_local_write)])
def approve(identity: UUID, request: Request):
    provider = provider_for(request)
    engine = request.app.state.engine
    approved = guarded(lambda: change_pending(engine, str(identity), 'sending', provider))

    def finish(status):
        with engine.begin() as connection:
            connection.execute(requests.update().where(requests.c.id == str(identity)).values(status=status, finished_at=now()))

    try:
        answer = provider.generate(approved['message'])
    except ProviderError as error:
        guarded(lambda: finish('failed'))
        raise HTTPException(502, detail={'message': str(error)}) from None
    guarded(lambda: finish('succeeded'))
    return {'id': str(identity), 'answer': answer}
