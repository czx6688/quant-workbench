from typing import Literal
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from quant_workbench.api.backtests import require_local_write
from quant_workbench.infrastructure.ai_provider import ProviderError
from quant_workbench.infrastructure.provider_registry import (
    Profile, ConfiguredProvider, agents, profiles, routes, store_profile,
)
from quant_workbench.mining.agent_adapters import ADAPTERS

router=APIRouter(prefix="/api/v1/ai/services", tags=["AI services"])
write=[Depends(require_local_write)]


class Binding(BaseModel):
    provider:str
    model:str


class Agent(BaseModel):
    name:str=Field(min_length=1,max_length=80)
    framework:str


def state(request):
    with request.app.state.engine.connect() as c:
        configured=[dict(r.config,id=r.id,has_key=bool(r.secret or r.config["key_env"])) for r in c.execute(sa.select(profiles))]
        instances=[dict(row) for row in c.execute(sa.select(agents)).mappings()]
        return dict(providers=configured,routes=[dict(row) for row in c.execute(sa.select(routes)).mappings()],
                    agents=instances,frameworks=list(ADAPTERS))

@router.get("")
def current(request:Request):
    return state(request)


def save(request,body,key=None):
    try:
        with request.app.state.engine.begin() as c:
            c.exec_driver_sql("BEGIN IMMEDIATE")
            return {"id":store_profile(c,body,key)}
    except KeyError:
        raise HTTPException(404,"服务不存在") from None
    except (ValueError,ProviderError) as exc:
        raise HTTPException(422,str(exc)) from None


@router.post("/providers",dependencies=write)
def add(body:Profile,request:Request):
    return save(request,body)


@router.post("/providers/{key}",dependencies=write)
def update(key:str,body:Profile,request:Request):
    return save(request,body,key)


@router.post("/providers/{key}/delete",dependencies=write)
def delete(key:str,request:Request):
    with request.app.state.engine.begin() as c:
        c.execute(profiles.delete().where(profiles.c.id==key))
    return {"ok":True}


@router.post("/providers/{key}/{action}",dependencies=write)
def probe(key:str,action:Literal["test","models"],body:Binding,request:Request):
    try:
        with request.app.state.engine.connect() as c:
            row=c.execute(sa.select(profiles).where(profiles.c.id==key)).first()
            if not row:
                raise HTTPException(404,"服务不存在")
            if action == "test" and body.model not in row.config["models"]:
                raise HTTPException(422,"模型未配置")
            client=ConfiguredProvider(row,body.model)
        if action=="models":
            return {"models":client.call("models")}
        client.generate("Reply OK.")
        return {"ok":True}
    except ProviderError as exc:
        raise HTTPException(502,str(exc)) from None


@router.post("/routes/{task}",dependencies=write)
def bind(task:str,body:Binding,request:Request):
    with request.app.state.engine.begin() as c:
        c.exec_driver_sql("BEGIN IMMEDIATE")
        if task not in ("assistant","mining","agent:rdagent") and not (
            task.startswith("agent:") and c.scalar(sa.select(agents.c.id).where(agents.c.id==task[6:]))):
            raise HTTPException(422,"未知任务或 Agent")
        if body.provider:
            config=c.scalar(sa.select(profiles.c.config).where(profiles.c.id==body.provider))
            if not config or body.model not in config["models"]:
                raise HTTPException(422,"服务或模型不存在")
        c.execute(routes.delete().where(routes.c.task==task))
        if body.provider:
            c.execute(routes.insert().values(task=task,provider=body.provider,model=body.model))
    return {"ok":True}


@router.post("/agents",dependencies=write)
def register(body:Agent,request:Request):
    if body.framework not in ADAPTERS:
        raise HTTPException(422,"未知 Agent Adapter")
    identity=str(uuid4())
    with request.app.state.engine.begin() as c:
        c.execute(agents.insert().values(id=identity,**body.model_dump()))
    return {"id":identity}


@router.post("/agents/{key}/delete",dependencies=write)
def unregister(key:str,request:Request):
    if key=="rdagent":
        raise HTTPException(422,"内置适配器不能删除")
    with request.app.state.engine.begin() as c:
        c.execute(routes.delete().where(routes.c.task=="agent:"+key))
        c.execute(agents.delete().where(agents.c.id==key))
    return {"ok":True}
