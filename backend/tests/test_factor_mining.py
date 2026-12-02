from pathlib import Path
from types import SimpleNamespace
import json
import threading
import time

from alembic import command
import pytest
import sqlalchemy as sa

from quant_workbench.config import Settings
from quant_workbench.main import create_app
from quant_workbench.mining.proposals import propose
from quant_workbench.mining.queue import ResearchQueue,save_json
from quant_workbench.mining.store import jobs,enqueue
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository
from test_foundation import migration_config
from workbench_client import AuthenticatedClient


@pytest.fixture
def env(tmp_path):
    settings=Settings(_env_file=None,database_url="sqlite:///"+(tmp_path/"mine.db").as_posix(),
                      rd_spool=tmp_path/"spool",jobs_enabled=False)
    command.upgrade(migration_config(settings.database_url),"head")
    engine=sa.create_engine(settings.database_url)
    yield engine,settings
    engine.dispose()


def test_template_prioritizes_the_first_research_direction():
    directions = [
        ("先检验短期反转，以动量为对照", "reversal"),
        ("先检验趋势延续，以反转为对照", "momentum"),
    ]
    for goal, operator in directions:
        candidates, _ = propose(None, {"mode": "template", "goal": goal, "count": 1})
        assert candidates[0]["expression"]["op"] == operator


def test_auth_and_illegal_inputs(env,tmp_path,monkeypatch):
    monkeypatch.setattr('quant_workbench.api.mining.DATA',tmp_path/'uploads')
    _,settings=env
    with AuthenticatedClient(create_app(settings),base_url="http://127.0.0.1") as client:
        base="/api/v1/mining"
        body={"mode":"manual","goal":"test","proposal":{"name":"test","reason":"fixture","category":"test",
              "expression":{"op":"Ref($close,-1)","window":1}}}
        assert client.post(base+"/jobs",json=body).status_code==403
        headers={"Origin":"http://127.0.0.1:5173","X-Workbench-Token":client.get("/api/v1/session").json()["token"]}
        assert client.post(base+"/jobs",json=body,headers=headers).status_code==422
        for name in ("payload.pkl","payload.csv","payload.parquet","../payload.csv"):
            assert client.post(base+"/sources/upload",headers=headers,params={"name":name,"source":"EXAMPLE DATA"},
                               content=b"\x80\x05opaque").status_code==422
        csv_data=b"date,symbol,close,volume\n2024-01-02,TEST,20,100\n"
        source=client.post(base+"/sources/upload",params={"name":"fixture.csv","source":"SYNTHETIC DATA"},
                           headers=headers,content=csv_data)
        assert source.status_code==200 and source.json()["suffix"]==".csv"
        identity=client.post(base+"/jobs",json={"goal":"test"},headers=headers).json()["id"]
        for action,state in [("pause","paused"),("resume","queued"),("cancel","cancelled"),("retry","queued")]:
            assert client.post(base+"/jobs/"+identity+"/"+action,headers=headers).json()["state"]==state
        assert len(client.get(base+"/jobs/"+identity).json()["history"])==5


def test_model_batch_quarantines_invalid_proposal(env,monkeypatch):
    engine,settings=env
    settings.ai_model="fixture"
    settings.ai_endpoint="http://127.0.0.1:12345/v1/chat/completions"
    valid=dict(name="verified",reason="test",category="test",expression={"op":"mean","window":2})
    forbidden=dict(valid,name="bad",expression={"op":"Ref($close,-2)","window":1})
    monkeypatch.setattr("quant_workbench.mining.proposals.ModelProvider.generate",
                        lambda self,prompt:json.dumps([forbidden,valid]))
    spec=dict(goal="test",mode="model",dataset="synthetic-v1",count=2,horizon=1,min_coverage=.8)
    with engine.begin() as c:
        key=enqueue(c,spec)
        c.execute(jobs.update().where(jobs.c.id==key).values(state="running",attempt=1))
    queue=ResearchQueue(engine,settings)
    def fixture_compute(identity,payload,**kwargs):
        assert len(payload["expressions"])==1
        return {k:{"context":{},"metrics":{"ic":.1,"coverage":.7,"samples":9}} for k in payload["expressions"]}
    monkeypatch.setattr(queue,"compute",fixture_compute)
    queue.run(SimpleNamespace(id=key,spec=spec,attempt=0))
    from quant_workbench.mining.store import factors
    with engine.connect() as c:
        trace=c.scalar(sa.select(jobs.c.trace).where(jobs.c.id==key))
        assert trace["rejected"][0]["proposal"]==forbidden
        assert c.execute(sa.select(factors.c.state).where(factors.c.job_id==key)).scalars().all()==["invalid"]


def test_local_and_data_center_sources(env,tmp_path,monkeypatch):
    from quant_workbench.data.contracts import SyntheticSpec
    from quant_workbench.data.synthetic import generate
    from quant_workbench.infrastructure.datasets import DatasetRepository
    engine,settings=env
    settings.mining_data_dir=tmp_path
    monkeypatch.setattr('quant_workbench.api.mining.DATA',tmp_path/'imports')
    (tmp_path/'local.csv').write_text("date,symbol,close,volume\n2020-01-02,AAA,12,100\n")
    dataset=generate(SyntheticSpec(sessions=5,instruments=3))
    snapshot=DatasetRepository(engine).save(dataset)
    with AuthenticatedClient(create_app(settings),base_url="http://127.0.0.1") as client:
        headers={"Origin":"http://127.0.0.1:5173","X-Workbench-Token":client.get("/api/v1/session").json()["token"]}
        local=client.post("/api/v1/mining/sources/local",params={"name":"local.csv","source":"EXAMPLE DATA"},headers=headers)
        assert local.status_code==200 and local.json()["source"]=="EXAMPLE DATA"
        linked=client.post("/api/v1/mining/sources/snapshot",params={"identity":snapshot},headers=headers)
        assert linked.status_code==200 and linked.json()["source"]=="SYNTHETIC DATA"
        content=(tmp_path/'imports'/(linked.json()["sha256"]+'.csv')).read_text()
        assert len(content.splitlines())==1+len(dataset.bars)
        blocked=client.post("/api/v1/mining/sources/local",params={"name":"../local.csv","source":"EXAMPLE DATA"},headers=headers)
        assert blocked.status_code==422


def test_rd_queue_protocol_and_reviewed_strategy(env,monkeypatch):
    engine,settings=env
    queue=ResearchQueue(engine,settings,rd=True)
    proposal={"name":"rank","reason":"protocol fixture","category":"test","expression":{"op":"mean","window":3,"transform":"rank"}}
    spec={"mode":"rdagent","goal":"test","count":1,"horizon":2,"min_coverage":.5,"dataset":"synthetic-v1"}
    with engine.begin() as c:
        key=enqueue(c,spec)
        c.execute(jobs.update().where(jobs.c.id==key).values(state="running",attempt=1))
    def responder():
        path=settings.rd_spool/(key+"-1")
        for _ in range(100):
            if (path/"request.json").is_file():
                break
            time.sleep(.05)
        save_json(path/"proposals.json",{"items":[proposal],"trace":{"fixture":True}})
    thread=threading.Thread(target=responder)
    thread.start()
    def compute(identity,payload,*,container):
        assert container and identity==key
        return {k:{"context":{"source":"SYNTHETIC DATA"},"metrics":{"ic":.1,"rank_ic":.1,"coverage":.8,"samples":10}} for k in payload["expressions"]}
    monkeypatch.setattr(queue,"compute",compute)
    queue.run(SimpleNamespace(id=key,attempt=0,spec=spec))
    thread.join()
    with AuthenticatedClient(create_app(settings),base_url="http://127.0.0.1") as client:
        headers={"Origin":"http://127.0.0.1:5173","X-Workbench-Token":client.get("/api/v1/session").json()["token"]}
        item,=client.get("/api/v1/mining/factors").json()
        assert item["state"]=="pending"
        component=dict(kind="mining",mining_id=item["id"],expression=item["proposal"]["expression"],lookback=3)
        draft=StrategyDraft(name="fixture",template="factor_combo",factors=[component])
        repo=StrategyRepository(engine)
        with pytest.raises(ValueError,match="审核"):
            repo.save(draft)
        url="/api/v1/mining/factors/"+item["id"]
        assert client.post(url+"/approve",headers=headers).status_code==200
        saved=repo.save(draft)
        assert repo.get(saved["id"])["factors"][0]["mining_id"]==item["id"]
        for copy in (False,True):
            result=client.post(url+"/revise",params={"copy":copy},headers=headers,json=proposal)
            assert result.status_code==200
            next_spec=client.get("/api/v1/mining/jobs/"+result.json()["id"]).json()["spec"]
            assert (next_spec["family"] is None)==copy
        assert client.post(url+"/disable",headers=headers).status_code==200
        assert client.post(url+"/delete",headers=headers).status_code==200
        assert client.get(url).status_code==404
        assert (settings.rd_spool/(key+"-1")/"closed.json").is_file()
