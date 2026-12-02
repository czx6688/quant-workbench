import csv
from io import StringIO
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import uuid4

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from quant_workbench.api.backtests import require_local_write
from quant_workbench.infrastructure.provider_registry import agents, route_for
from quant_workbench.mining.proposals import Proposal, validate
from quant_workbench.mining.queue import DATA
from quant_workbench.mining.store import datasets, enqueue, events, factors, jobs, record

router = APIRouter(prefix="/api/v1/mining",tags=["factor research"])
write = [Depends(require_local_write)]
Source = Literal["USER MARKET DATA","SYNTHETIC DATA","EXAMPLE DATA"]


class Research(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    goal: str = Field(min_length=1,max_length=2000)
    count: int = Field(default=1,ge=1,le=6)
    horizon: int = Field(default=5,ge=1,le=60)
    min_coverage: float = Field(default=.5,ge=0,le=1)
    dataset: str = Field(default="synthetic-v1",max_length=80)
    mode: Literal["template","model","rdagent","agent","manual"] = "template"
    proposal: Proposal | None = None
    agent_id: str | None = Field(default=None,max_length=40)


def get_one(c,table,key):
    row = c.execute(sa.select(table).where(table.c.id==key)).mappings().first()
    if not row:
        raise HTTPException(404,"记录不存在")
    return dict(row)


@router.get("/sources")
def sources(request:Request):
    with request.app.state.engine.connect() as c:
        return [{"id":"synthetic-v1","name":"可重复合成日线","source":"SYNTHETIC DATA"},*c.execute(sa.select(datasets)).mappings()]


def register(request,name,content,source):
    suffix = Path(name).suffix.lower()
    if suffix not in (".csv",".parquet") or not 0 < len(content) <= 16_000_000:
        raise HTTPException(422,"仅支持 16 MB 以内的 CSV / Parquet")
    if suffix==".parquet":
        if content[:4]!=b"PAR1" or content[-4:]!=b"PAR1":
            raise HTTPException(422,"Parquet 文件签名无效")
    else:
        try:
            header = next(csv.reader([content[:4096].split(b"\n",1)[0].decode("utf-8-sig").strip()]))
            if not {"date","symbol","close","volume"}.issubset(header) or b"\x00" in content:
                raise ValueError
        except (UnicodeError,ValueError,StopIteration,csv.Error):
            raise HTTPException(422,"CSV 表头须包含 date、symbol、close、volume") from None
    digest = sha256(content).hexdigest()
    DATA.mkdir(parents=True,exist_ok=True)
    target = DATA/(digest+suffix)
    tmp = DATA/uuid4().hex
    try:
        tmp.write_bytes(content)
        tmp.replace(target)
    finally:
        tmp.unlink(missing_ok=True)
    row = dict(id=str(uuid4()),name=name,source=source,sha256=digest,suffix=suffix)
    with request.app.state.engine.begin() as c:
        c.execute(datasets.insert().values(**row))
    return row


@router.post("/sources/upload",dependencies=write)
async def upload(request:Request,name:str,source:Source):
    if len(name)>128 or Path(name).name!=name or Path(name).suffix.lower() not in (".csv",".parquet"):
        raise HTTPException(422,"文件名或格式无效")
    data = bytearray()
    async for chunk in request.stream():
        if len(data)+len(chunk)>16_000_000:
            raise HTTPException(413,"文件过大")
        data.extend(chunk)
    return register(request,name,data,source)


@router.post("/sources/snapshot",dependencies=write)
def import_snapshot(request:Request,identity:str):
    from quant_workbench.infrastructure.datasets import DatasetRepository
    from quant_workbench.factors.research import iter_symbol_rows
    from quant_workbench.factors.momentum import observation_time
    from quant_workbench.api.backtests import guarded
    engine = request.app.state.engine
    dataset,_ = guarded(lambda:DatasetRepository(engine).get(identity))
    symbols = [instrument.symbol for instrument in dataset.instruments]
    if len(symbols)*len(dataset.calendar)>200000:
        raise HTTPException(422,"快照超过小批量研究上限，请导出子集")
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["date","symbol","close","volume","amount"])
    dates = set(dataset.calendar)
    included = set()
    for symbol,rows in iter_symbol_rows(engine,dataset,symbols,dates):
        for day,bar in rows.items():
            if bar.available_at>observation_time(day,"close"):
                continue
            amount = getattr(bar,"amount_cents",None)
            writer.writerow([day,symbol,bar.close_cents/100,bar.volume_shares,amount/100 if amount is not None else ""])
            included.add(day)
    if included!=dates:
        raise HTTPException(422,"部分交易日没有收盘时可见的行情，无法无损转换日历")
    return register(request,identity+".csv",buffer.getvalue().encode(),"SYNTHETIC DATA" if dataset.is_synthetic else "USER MARKET DATA")


@router.post("/sources/local",dependencies=write)
def local(request:Request,name:str,source:Source):
    base = request.app.state.settings.mining_data_dir
    if not base or not name or Path(name).name!=name or Path(name).suffix.lower() not in (".csv",".parquet"):
        raise HTTPException(422,"请选择配置的数据目录下的 CSV 或 Parquet")
    path = (base/name).resolve()
    if path.parent!=base.resolve() or not path.is_file() or path.stat().st_size>16_000_000:
        raise HTTPException(422,"文件不可用")
    return register(request,name,path.read_bytes(),source)


@router.post("/jobs",dependencies=write,status_code=201)
def create(body:Research,request:Request):
    spec = body.model_dump(exclude={"proposal"})
    if body.mode=="manual":
        if not body.proposal or body.count!=1:
            raise HTTPException(422,"人工模式需要一个完整表达式")
        try:
            spec["proposals"]=[validate(body.proposal.model_dump())]
        except (ValueError,TypeError):
            raise HTTPException(422,"表达式校验未通过") from None
    elif body.proposal:
        raise HTTPException(422,"仅人工模式接受指定表达式")
    with request.app.state.engine.begin() as c:
        if body.mode in ("rdagent","agent"):
            identity=body.agent_id or "rdagent"
            framework="rdagent" if identity=="rdagent" else c.scalar(sa.select(agents.c.framework).where(agents.c.id==identity))
            if not framework:
                raise HTTPException(422,"Agent 未注册")
            binding=route_for(c,"agent:"+identity)
            if identity!="rdagent" and not binding:
                raise HTTPException(422,"请为 Agent 绑定独立模型")
            spec.update(agent_id=identity,framework=framework,binding=binding)
        elif body.agent_id:
            raise HTTPException(422,"当前模式不接受 Agent 选择")
        elif body.mode=="model":
            spec["binding"]=route_for(c,"mining")
        if spec["dataset"]!="synthetic-v1":
            get_one(c,datasets,spec["dataset"])
        return {"id":enqueue(c,spec)}


@router.get("/jobs")
def list_jobs(request:Request):
    with request.app.state.engine.connect() as c:
        cols = [jobs.c[k] for k in ("id","spec","state","stage","created","error","attempt")]
        return c.execute(sa.select(*cols).order_by(jobs.c.created.desc()).limit(100)).mappings().all()


def experiment(c,key):
    history = c.execute(sa.select(events).where(events.c.job_id==key).order_by(events.c.id)).mappings().all()
    return get_one(c,jobs,key) | {"history":history}


@router.get("/jobs/{key}")
def job(key:str,request:Request):
    with request.app.state.engine.connect() as c:
        return experiment(c,key)


@router.post("/jobs/{key}/{action}",dependencies=write)
def control(key:str,action:Literal["cancel","pause","resume","retry"],request:Request):
    allowed,target = {"cancel":(["queued","running","paused"],"cancelled"),"pause":(["queued","running"],"paused"),
                      "resume":(["paused"],"queued"),"retry":(["failed","cancelled"],"queued")}[action]
    with request.app.state.engine.begin() as c:
        if not c.execute(jobs.update().where(jobs.c.id==key,jobs.c.state.in_(allowed)).values(state=target,stage=target,error=None)).rowcount:
            raise HTTPException(409,"任务状态已变化")
        record(c,key,action)
    return {"state":target}


@router.get("/library/options")
def reviewed_versions(request:Request):
    with request.app.state.engine.connect() as c:
        return c.execute(sa.select(factors.c.id,factors.c.version,factors.c.proposal).where(
            factors.c.state=="approved").order_by(factors.c.created.desc())).mappings().all()


@router.get("/factors")
def list_factors(request:Request):
    with request.app.state.engine.connect() as c:
        rows = c.execute(sa.select(factors).where(factors.c.state!="deleted").order_by(factors.c.created.desc())).mappings()
        return [dict(row) | {"report":{"context":row.report["context"],"metrics":{k:v for k,v in row.report["metrics"].items() if k!="daily"}}} for row in rows]


@router.get("/factors/{key}")
def factor(key:str,request:Request):
    with request.app.state.engine.connect() as c:
        item = get_one(c,factors,key)
        if item["state"]=="deleted":
            raise HTTPException(404,"已删除")
        run=experiment(c,item["job_id"])
        proposal=item["proposal"]
        return item | {"experiment":run,"research_output":{
            "hypothesis":proposal.get("hypothesis") or run["trace"].get("hypothesis") or proposal["reason"],
            "expression":proposal["expression"],"financial_logic":proposal["reason"],
            "result":{"job_state":run["state"],"review_state":item["state"],"context":item["report"]["context"]},
            "metrics":item["report"]["metrics"],
            "suggestions":proposal.get("suggestions",[]),"record_id":run["id"]}}


@router.post("/factors/{key}/revise",dependencies=write)
def revise(key:str,body:Proposal,request:Request,copy:bool=False):
    try:
        proposal = validate(body.model_dump())
    except (TypeError,ValueError):
        raise HTTPException(422,"表达式校验未通过") from None
    with request.app.state.engine.begin() as c:
        old = get_one(c,factors,key)
        if old["state"]=="deleted":
            raise HTTPException(409,"已删除")
        spec = get_one(c,jobs,old["job_id"])["spec"] | {"mode":"manual","count":1,"proposals":[proposal],"parent":key,
                                                        "family":None if copy else old["family"]}
        return {"id":enqueue(c,spec)}


@router.post("/factors/{key}/{action}",dependencies=write)
def review(key:str,action:Literal["approve","reject","disable","delete"],request:Request):
    allowed,target = {"approve":(["pending"],"approved"),"reject":(["pending"],"rejected"),
                      "disable":(["approved"],"disabled"),"delete":(["disabled","rejected","invalid","pending"],"deleted")}[action]
    with request.app.state.engine.begin() as c:
        if not c.execute(factors.update().where(factors.c.id==key,factors.c.state.in_(allowed)).values(state=target)).rowcount:
            raise HTTPException(409,"该版本不能执行此操作")
        record(c,get_one(c,factors,key)["job_id"],action,{"factor_id":key})
    return {"state":target}
