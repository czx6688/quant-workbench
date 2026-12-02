"""Workbench half of check-rdagent.ps1. No Docker access in the API process."""
import sys
import time
from pathlib import Path
from alembic import command
from alembic.config import Config
import sqlalchemy as sa
from quant_workbench.config import Settings, ROOT
from quant_workbench.mining.queue import ResearchQueue
from quant_workbench.mining.store import enqueue, factors, jobs


def main(tmp,routed=False):
    settings=Settings(_env_file=None,rd_spool=tmp/"proposal",rd_compute_spool=tmp/"compute",
                      database_url="sqlite:///"+(tmp/"test.db").as_posix())
    cfg=Config(str(ROOT/"backend/alembic.ini"))
    cfg.attributes["database_url"]=settings.database_url
    command.upgrade(cfg,"head")
    engine=sa.create_engine(settings.database_url)
    queue=ResearchQueue(engine,settings,rd=True)
    extra={}
    fixture=None
    with engine.begin() as c:
        if routed:
            import runpy
            from threading import Thread
            from http.server import ThreadingHTTPServer
            from quant_workbench.infrastructure.provider_registry import Profile, store_profile, routes, route_for
            handler=runpy.run_path(str(ROOT/"scripts/rd-model-fixture.py"))["Handler"]
            fixture=ThreadingHTTPServer(("127.0.0.1",0),handler)
            Thread(target=fixture.serve_forever,daemon=True).start()
            provider=store_profile(c,Profile(name="Agent fixture",protocol="openai",
                base=f"http://127.0.0.1:{fixture.server_port}/v1",models=["instance-fixture"]))
            c.execute(routes.insert().values(task="agent:rdagent",provider=provider,model="instance-fixture"))
            extra=dict(agent_id="rdagent",framework="rdagent",binding=route_for(c,"agent:rdagent"))
        key=enqueue(c,dict(mode="rdagent",goal="Test reversal using synthetic bars",dataset="synthetic-v1",
                           horizon=2,count=1,min_coverage=.5,**extra))
    queue.start()
    try:
        for _ in range(720):
            with engine.connect() as c:
                row=c.execute(sa.select(jobs).where(jobs.c.id==key)).mappings().one()
                if row.state=="succeeded":
                    item=c.execute(sa.select(factors).where(factors.c.job_id==key)).mappings().one()
                    assert item.state=="pending" and item.report["metrics"]["ic"] is not None
                    assert item.report["context"]["source"]=="SYNTHETIC DATA"
                    if routed:
                        assert row.trace['model_calls']==2
                    print("PASS RD-Agent proposal > isolated model fixture > offline Qlib container > pending factor")
                    return
                if row.state=="failed":
                    raise RuntimeError(row.error)
            time.sleep(.5)
        raise TimeoutError("RD test timed out")
    finally:
        queue.stop()
        engine.dispose()
        if fixture:
            fixture.shutdown()
            fixture.server_close()


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(),'--routed' in sys.argv)
