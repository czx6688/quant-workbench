"""JSON request file -> JSON report file, using an isolated fixed Qlib install."""
import hashlib
import json
import sys
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import qlib
from qlib.data import D

from data import read_input, write_provider
from evaluate import evaluate

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/"backend"/"src"))
from quant_workbench.mining.expression import COMMIT, Expression


def compute(spec, scratch):
    installed = json.loads(distribution("pyqlib").read_text("direct_url.json") or "{}")
    if installed.get("vcs_info", {}).get("commit_id") != COMMIT:
        raise ValueError("Qlib 版本与锁定提交不一致")
    provider = spec.get("provider_uri")
    frequency = spec.get("frequency", "day")
    if provider:
        root = Path(provider).resolve(strict=True)
        symbols = spec["symbols"]
        if not symbols:
            raise ValueError("provider_uri 需要显式股票池")
        names = {s:s for s in symbols}
    else:
        source = spec.get("file")
        if source and hashlib.sha256(Path(source).read_bytes()).hexdigest() != spec["sha256"]:
            raise ValueError("行情文件内容已变更")
        root = scratch/"provider"
        names = write_provider(read_input(source),root)
    qlib.init(provider_uri=str(root),region="cn",kernels=1,expression_cache=None,dataset_cache=None,
              joblib_backend="threading",exp_manager={"class":"MLflowExpManager","module_path":"qlib.workflow.expm",
              "kwargs":{"uri":(scratch/"runs").as_uri(),"default_exp_name":"research"}})
    horizon = spec["horizon"]
    if type(horizon) is not int or not 1 <= horizon <= 60:
        raise ValueError("标签周期超出范围")
    formulas = {name:Expression(**expr) for name,expr in spec["expressions"].items()}
    columns = list(dict.fromkeys(["$close"]+[expr.compile() for expr in formulas.values()]))
    if any(e.field=="amount" or e.op=="amount_change" for e in formulas.values()):
        columns = list(dict.fromkeys(columns+["$amount"]))
    calendar = D.calendar(start_time=spec.get("start"),end_time=spec.get("end"),freq=frequency)
    if not 0 < len(calendar)*len(names) <= 200000:
        raise ValueError("请求的证券日历面板超出范围")
    frame = D.features(list(names),columns,start_time=spec.get("start"),end_time=spec.get("end"),freq=frequency)
    if frame.empty or len(frame)>200000:
        raise ValueError("数据为空或超出面板限制")
    # Include absent instrument-days explicitly before shifting the forward label.
    import pandas as pd
    frame = frame.reindex(pd.MultiIndex.from_product([names,calendar],names=["instrument","datetime"]))
    close = frame["$close"]
    labels = (close.groupby(level="instrument").shift(-horizon)/close-1).replace([np.inf,-np.inf],np.nan)
    scores = {}
    for name, expr in formulas.items():
        values = frame[expr.compile()].replace([np.inf,-np.inf],np.nan).where(close.notna())
        # Qlib rolling operators allow partial windows. Require full visible price history.
        required = expr.warmup()+1
        available = close.notna()
        if expr.field=="amount" or expr.op=="amount_change":
            available = available & frame["$amount"].notna()
        mask = available.groupby(level="instrument").transform(lambda a:a.rolling(required).sum()==required)
        values = values.where(mask)
        grouped = values.groupby(level="datetime")
        if expr.transform == "rank":
            values = grouped.rank(pct=True)
        elif expr.transform == "zscore":
            values = (values-grouped.transform("mean"))/grouped.transform("std").replace(0,np.nan)
        scores[name] = values
    context = dict(start=str(calendar[0]),end=str(calendar[-1]),symbols=list(names.values()),frequency=frequency,
                   horizon=horizon,target="close[t+h]/close[t]-1",cost="gross; zero fees",source=spec["source"],
                   dataset=spec["dataset"],data_hash=spec.get("sha256"),engine="Qlib",commit=COMMIT,version="qw-factor-v1")
    result = {key:dict(expression=expr.compile(),context=context,
                     metrics=evaluate(scores[key],labels,{k:v for k,v in scores.items() if k!=key}))
            for key,expr in formulas.items()}
    if spec.get("include_values"):
        if len(frame)*len(scores)>20000:
            raise ValueError("因子值导出上限为 20000 个证券日数值")
        for key,column in scores.items():
            result[key]["values"] = [{"date":str(day),"symbol":names[code],"value":float(v) if np.isfinite(v) else None}
                                      for (code,day),v in column.items()]
    return result


if __name__ == "__main__":
    import os
    from threading import Timer
    # Also bound an orphaned computation if its controlling process disappears.
    watchdog = Timer(175,lambda:os._exit(124))
    watchdog.daemon = True
    watchdog.start()
    work = Path(sys.argv[1]).resolve()
    with TemporaryDirectory(dir=work) as temp:
        result = compute(json.loads((work/"input.json").read_text(encoding="utf8")),Path(temp))
    (work/"result.json").write_text(json.dumps(result,allow_nan=False),encoding="utf8")
    watchdog.cancel()
