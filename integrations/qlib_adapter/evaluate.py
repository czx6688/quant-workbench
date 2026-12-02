import numpy as np
import pandas as pd
from qlib.contrib.eva.alpha import calc_ic


def scalar(x):
    return float(x) if pd.notna(x) and np.isfinite(x) else None


def correlation(a, b):
    valid = pd.concat([a,b], axis=1).dropna()
    if len(valid) < 2 or valid.nunique().min() < 2:
        return None
    return scalar(valid.iloc[:,0].corr(valid.iloc[:,1]))


def evaluate(scores, labels, peers):
    daily_ic, daily_rank_ic = calc_ic(scores,labels)
    daily = []
    groups = [[], [], []]
    spreads, turns, previous = [], [], None
    pairwise = {name: [] for name in peers}
    for day, s in scores.groupby(level="datetime"):
        s = s.droplevel("datetime")
        y = labels.xs(day, level="datetime").reindex(s.index)
        pairs = pd.concat([s,y], axis=1).dropna()
        ic = scalar(daily_ic.loc[day])
        ric = scalar(daily_rank_ic.loc[day])
        ranked = s.dropna().sort_index().sort_values(kind="stable")
        if len(ranked) >= 3:
            returns = []
            for bucket, ids in enumerate(np.array_split(ranked.index.to_numpy(),3)):
                ret = scalar(y.loc[ids].mean()) if y.loc[ids].notna().all() else None
                returns.append(ret)
                if ret is not None:
                    groups[bucket].append(ret)
            if returns[0] is not None and returns[-1] is not None:
                spreads.append(returns[-1]-returns[0])
            top = set(ids)
            if previous is not None:
                turns.append(1-len(previous & top)/max(len(top),len(previous)))
            previous = top
        for key, peer in peers.items():
            c = correlation(s,peer.xs(day,level="datetime"))
            if c is not None:
                pairwise[key].append(c)
        daily.append(dict(date=str(day.date()),ic=ic,rank_ic=ric,samples=len(pairs)))
    mean = lambda vals: scalar(np.mean(vals)) if vals else None
    ics = [row["ic"] for row in daily if row["ic"] is not None]
    std = scalar(np.std(ics,ddof=1)) if len(ics)>1 else None
    return dict(daily=daily,ic=mean(ics),rank_ic=mean([r["rank_ic"] for r in daily if r["rank_ic"] is not None]),
                ic_mean=mean(ics),ic_std=std,icir=scalar(np.mean(ics)/std) if std else None,
                coverage=float(scores.notna().mean()),samples=sum(r["samples"] for r in daily),
                group_returns=[mean(g) for g in groups],long_short=mean(spreads),turnover=mean(turns),
                correlations={k:mean(v) for k,v in pairwise.items()})
