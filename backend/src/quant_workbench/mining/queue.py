import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.exc import SQLAlchemyError

from quant_workbench.config import ROOT
from quant_workbench.jobs.lock import CoordinatorLock
from .agent_adapters import ADAPTERS
from quant_workbench.infrastructure.provider_registry import ConfiguredProvider, resolve
from .proposals import propose, validate
from .store import datasets, factors, jobs, now, record

DATA = ROOT/"var"/"mining"/"inputs"
ADAPTER = ROOT/"integrations"/"qlib_adapter"/"worker.py"


def save_json(path, obj):
    temp = path.with_suffix(".tmp-"+uuid4().hex)
    temp.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf8")
    temp.replace(path)


def evaluate_factors(queue, identity, payload, *, container):
    """Only the worker can supply dataset metadata and choose the execution environment."""
    return queue.compute(identity, payload, container=container)


RESEARCH_TOOLS = {"evaluate_factors": evaluate_factors}


class ResearchQueue:
    def __init__(self,engine,settings,rd=False):
        self.rd = rd
        self.engine = engine
        self.settings = settings
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.loop,name="factor-mining",daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(35)

    def loop(self):
        lane = jobs.c.spec["mode"].as_string().in_(("rdagent","agent"))
        if not self.rd:
            lane = ~lane
        lock = CoordinatorLock(f"mining:{self.rd}:"+self.settings.database_url)
        try:
            recovered = False
            while not self.stop_event.is_set():
                try:
                    with self.engine.begin() as c:
                        if not recovered:
                            c.execute(jobs.update().where(lane,jobs.c.state=="running").values(state="failed",error="服务中断，可重试"))
                            recovered = True
                        row = c.execute(sa.select(jobs).where(lane,jobs.c.state=="queued").order_by(jobs.c.created).limit(1)).mappings().first()
                        if row and not c.execute(jobs.update().where(jobs.c.id==row.id,jobs.c.state=="queued")
                                                 .values(state="running",stage="生成假设",attempt=row.attempt+1)).rowcount:
                            row = None
                        if row:
                            record(c,row.id,'start',{'attempt':row.attempt+1})
                    if row:
                        self.run(row)
                        continue
                except SQLAlchemyError:
                    pass  # Migrations may run after startup.
                self.stop_event.wait(.4)
        finally:
            lock.close()

    def active(self,identity,**values):
        if self.stop_event.is_set():
            raise InterruptedError
        with self.engine.begin() as c:
            cond = (jobs.c.id==identity) & (jobs.c.state=="running")
            if values:
                ok = c.execute(jobs.update().where(cond).values(**values)).rowcount
                if ok:
                    record(c,identity,values.get('stage','running'),values.get('trace'))
            else:
                ok = c.scalar(sa.select(jobs.c.id).where(cond))
            if not ok:
                raise InterruptedError

    def run(self,row):
        try:
            spec = row.spec
            if "proposals" in spec:
                raw, trace = spec["proposals"], {"origin":spec.get("parent"),"goal":spec["goal"]}
            elif spec["mode"] in ("rdagent","agent"):
                model = None
                if spec.get("binding"):
                    model=resolve(self.engine,self.settings,"agent:"+spec["agent_id"],spec["binding"],frozen=True)
                    model.check_active = lambda: self.active(row.id)
                adapter=ADAPTERS[spec.get("framework","rdagent")]
                raw, trace = adapter.submit(self,row,model,save_json)
            elif spec["mode"]=="model":
                model=resolve(self.engine,self.settings,"mining",spec.get("binding"),frozen=True)
                if isinstance(model, ConfiguredProvider):
                    model.check_active = lambda: self.active(row.id)
                raw,trace=propose(self.settings,spec,model)
            else:
                raw, trace = propose(self.settings,spec)
            self.active(row.id,trace=trace,stage="结构校验")
            if not isinstance(raw,list) or len(raw)>spec["count"] or not raw:
                raise ValueError("候选数量无效")
            accepted, rejected, seen = {}, [], set()
            for item in raw:
                try:
                    candidate = validate(item)
                    expression = json.dumps(candidate["expression"],sort_keys=True)
                    if expression in seen:
                        raise ValueError("批次内公式重复")
                    seen.add(expression)
                    accepted[str(uuid4())] = candidate
                except (TypeError,ValueError) as exc:
                    rejected.append({"proposal":item,"reason":str(exc)[:500]})
            trace = dict(trace,accepted=accepted,rejected=rejected)
            self.active(row.id,trace=trace,stage="Qlib 计算与评价")
            if not accepted:
                raise ValueError("没有通过结构校验的表达式")
            payload = dict(horizon=spec["horizon"],dataset=spec["dataset"],expressions={k:v["expression"] for k,v in accepted.items()})
            if spec["dataset"]=="synthetic-v1":
                payload["source"]="SYNTHETIC DATA"
            else:
                with self.engine.connect() as c:
                    src = c.execute(sa.select(datasets).where(datasets.c.id==spec["dataset"])).mappings().one()
                payload.update(file=str(DATA/(src.sha256+src.suffix)),source=src.source,sha256=src.sha256)
            tool_name = "evaluate_factors"
            with self.engine.begin() as c:
                record(c, row.id, "tool_call", {"name": tool_name, "candidates": list(accepted)})
            reports = RESEARCH_TOOLS[tool_name](self, row.id, payload, container=spec["mode"] in ("rdagent", "agent"))
            with self.engine.begin() as c:
                if not c.execute(jobs.update().where(jobs.c.id==row.id,jobs.c.state=="running")
                                 .values(state="succeeded",stage="计算完成")).rowcount:
                    return
                record(c,row.id,'computed',{'candidate_ids':list(accepted)})
                for fid,p in accepted.items():
                    family = spec.get("family") or fid
                    version = 1+(c.scalar(sa.select(sa.func.max(factors.c.version)).where(factors.c.family==family)) or 0)
                    report = reports[fid]
                    m = report["metrics"]
                    report["origin"] = {"method":spec["mode"],"dataset":spec["dataset"],"min_coverage":spec["min_coverage"]}
                    valid = m["ic"] is not None and m["samples"]>0 and m["coverage"]>=spec["min_coverage"]
                    c.execute(factors.insert().values(id=fid,family=family,version=version,job_id=row.id,
                              state="pending" if valid else "invalid",created=now(),proposal=p,report=report))
        except InterruptedError:
            pass
        except Exception as exc:
            with self.engine.begin() as c:
                record(c,row.id,"error",{"attempt":row.attempt+1,"message":str(exc)[:800]})
                c.execute(jobs.update().where(jobs.c.id==row.id,jobs.c.state=="running")
                          .values(state="failed",stage="失败",error=str(exc)[:800]))

    def isolated_compute(self,identity,payload):
        spool = self.settings.rd_compute_spool
        if not spool:
            raise ValueError("尚未配置独立计算队列 QW_RD_COMPUTE_SPOOL")
        task = Path(spool)/uuid4().hex
        out = task/"output"
        out.mkdir(parents=True)
        out.chmod(0o777)
        if payload.get("file"):
            path = Path(payload["file"])
            source = task/("market"+path.suffix)
            shutil.copyfile(path,source)
            payload = dict(payload,file="/market"+path.suffix)
        save_json(out/"input.json",payload)
        save_json(task/"ready.json",{"job":identity})
        end = time.monotonic()+210
        try:
            while time.monotonic()<end:
                self.active(identity)
                if (task/"failed").exists():
                    raise ValueError("隔离计算失败，请检查宿主调度器及任务日志")
                if (task/"done").exists():
                    result = out/"result.json"
                    if result.is_symlink() or result.stat().st_size>32_000_000:
                        raise ValueError("计算结果大小或类型无效")
                    return json.loads(result.read_text(encoding="utf8"))
                self.stop_event.wait(.4)
            raise TimeoutError("独立计算队列超时")
        finally:
            save_json(task/"closed.json",{})

    def compute(self,identity,payload,*,container=False):
        if container:
            return self.isolated_compute(identity,payload)
        python = self.settings.qlib_python
        if not python.is_file():
            raise ValueError("独立 Qlib 环境尚未安装")
        with tempfile.TemporaryDirectory(prefix="qw-mining-") as tmp:
            work = Path(tmp)
            cmd = [str(python),"-E","-s",str(ADAPTER),tmp]
            save_json(work/"input.json",payload)
            env = {k:os.environ[k] for k in ("SystemRoot","WINDIR","PATH","LANG") if k in os.environ}
            env.update(HOME=tmp,USERPROFILE=tmp,TEMP=tmp,TMP=tmp,PYTHONUTF8="1",OPENBLAS_NUM_THREADS="1")
            with (work/"engine.log").open("wb") as log:
                proc = subprocess.Popen(cmd,cwd=tmp,env=env,
                                        stdout=log,stderr=log,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                deadline = time.monotonic()+180
                try:
                    while proc.poll() is None:
                        self.active(identity)
                        if time.monotonic()>deadline:
                            raise TimeoutError("Qlib 超时")
                        self.stop_event.wait(.3)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
            if proc.returncode:
                lines = (work/"engine.log").read_bytes().decode("utf8","replace").splitlines()
                raise ValueError("Qlib 计算失败："+(lines[-1][:300] if lines else "无诊断信息"))
            return json.loads((work/"result.json").read_text(encoding="utf8"))
