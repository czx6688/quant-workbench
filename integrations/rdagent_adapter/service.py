"""Linux proposal controller. Its spool transports JSON only."""
import json
import os
import re
import signal
from datetime import datetime, timezone
import time
from importlib.metadata import distribution
from pathlib import Path

COMMIT = "484776c211e4fbbeef03e0ec00d6bbee7362a4f4"


class RoutedModel:
    def __init__(self,task):
        self.task=task
        self.calls=0

    def build_messages_and_create_chat_completion(self,user_prompt,system_prompt="",**kwargs):
        index=self.calls
        self.calls+=1
        if index>=2:
            raise ValueError("model budget exceeded")
        tmp=self.task/f"model-{index}.part"
        tmp.write_text(json.dumps({"prompt":str(system_prompt)+"\n"+str(user_prompt)}),encoding="utf8")
        tmp.replace(self.task/f"model-{index}.json")
        reply=self.task/f"reply-{index}.json"
        while not reply.is_file():
            if (self.task/"closed.json").exists():
                raise TimeoutError("cancelled")
            time.sleep(.2)
        return json.loads(reply.read_text(encoding="utf8"))["text"]


class MarketScenario:
    def get_scenario_all_desc(self, **kwargs):
        return "Daily bar factor research using point-in-time close, volume and amount. Only past/current observations."


def research(request,task):
    from rdagent.core.proposal import Trace
    from rdagent.oai.llm_utils import APIBackend
    from rdagent.scenarios.qlib.proposal.factor_proposal import QlibFactorHypothesisGen

    if not isinstance(request["goal"],str) or not 1<=len(request["goal"])<=2000 or not 1<=request["count"]<=6:
        raise ValueError("invalid request")
    if request.get("protocol") != 2 and not all(os.environ.get(k, "").strip() for k in ("CHAT_MODEL", "OPENAI_API_BASE")):
        raise ValueError("configure an independent controller model or bind an Agent model")
    scenario = MarketScenario()
    from contextlib import nullcontext
    from unittest.mock import patch
    factory=APIBackend
    scope=nullcontext()
    if request.get("protocol")==2:
        remote=RoutedModel(task)
        factory=lambda:remote
        # Upstream gen() constructs its backend from this module-level factory.
        # The controller processes one task at a time; restore it before the next.
        scope=patch("rdagent.components.proposal.APIBackend",factory)
    with scope:
        hypothesis = QlibFactorHypothesisGen(scenario).gen(Trace(scenario),{"user_instruction":request["goal"]})
    prompt = ("Translate this hypothesis into up to "+str(request["count"])+" distinct factor candidates. "
              "Return JSON object with items array. Each entry needs name, reason, category, expression. "
              "expression has op from return,mean,volatility,volume_change,amount_change,momentum,reversal,"
              "rolling_sum,rolling_max,rolling_min; integer window 1..252, transform raw/rank/zscore, field close. "
              "Never output source code. Research hypothesis: "+str(hypothesis))
    response = factory().build_messages_and_create_chat_completion(prompt,json_mode=True)
    return {"items":json.loads(response)["items"],"trace":{"agent_commit":COMMIT,"goal":request["goal"],
            "hypothesis":str(hypothesis),"prompt":prompt,"response":response}}


def process(task):
    def log(stage):
        with (task/"controller.jsonl").open("a") as f:
            f.write(json.dumps({"at":datetime.now(timezone.utc).isoformat(),"stage":stage})+"\n")
    log("proposal started")
    end = time.monotonic()+150
    def deadline(*args):
        if (task/"closed.json").exists() or time.monotonic() >= end:
            raise TimeoutError("proposal cancelled or deadline reached")
    signal.signal(signal.SIGALRM,deadline)
    signal.setitimer(signal.ITIMER_REAL,1,1)
    try:
        request = task/("request-v2.json" if (task/"request-v2.json").is_file() else "request.json")
        if request.is_symlink() or request.stat().st_size>16384:
            raise ValueError("invalid request")
        result = json.dumps(research(json.loads(request.read_text()),task),ensure_ascii=False)
        key = os.environ.get("OPENAI_API_KEY")
        if key and key in result:
            raise ValueError("controller response contained a credential")
        if len(result.encode())>=65536:
            raise ValueError("oversized output")
        if not (task/"closed.json").exists():
            tmp = task/"proposal.part"
            tmp.write_text(result)
            tmp.replace(task/"proposals.json")
            log("proposal returned")
    except Exception as exc:
        log(type(exc).__name__)
        (task/"failed").write_text(type(exc).__name__)
    finally:
        signal.setitimer(signal.ITIMER_REAL,0)


def main():
    if os.geteuid()==0:
        raise RuntimeError("non-root controller required")
    install = json.loads(distribution("rdagent").read_text("direct_url.json") or "{}")
    if install.get("vcs_info",{}).get("commit_id")!=COMMIT:
        raise RuntimeError("unexpected RD-Agent version")
    import fcntl
    spool = Path("/queue")
    lock = (spool/".controller.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    while True:
        for task in sorted(spool.iterdir()):
            if (not re.fullmatch(r"[0-9a-f-]{36}-[1-9][0-9]*",task.name) or task.is_symlink()
                    or not any((task/k).is_file() for k in ("request.json","request-v2.json")) or any((task/k).exists() for k in ("closed.json","proposals.json","failed"))):
                continue
            process(task)
        time.sleep(.5)


if __name__=="__main__":
    main()
