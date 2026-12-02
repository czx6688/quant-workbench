"""Evaluate a reviewed portable expression over the event engine's visible bars."""
from statistics import mean, stdev


def raw_value(expr, bars):
    if expr.op in ("volume_change","amount_change"):
        field = expr.op.split("_")[0]
    else:
        field = expr.field
    if field=="volume":
        values = [b.volume_shares for b in bars]
    elif field=="amount":
        raw = [getattr(b,"amount_cents",None) for b in bars]
        if any(x is None for x in raw):
            return None
        values = [x/100 for x in raw]
    else:
        values = [b.close_cents/100 for b in bars]
    if expr.op=="alpha158_ma":
        return mean(values)/values[-1]
    if expr.op=="volatility":
        returns = [b/a-1 for a,b in zip(values,values[1:])]
        return stdev(returns) if len(returns)>1 else None
    rolling = {"mean":mean,"rolling_sum":sum,"rolling_max":max,"rolling_min":min}
    if expr.op in rolling:
        return rolling[expr.op](values)
    if not values[0]:
        return None
    change = values[-1]/values[0]-1
    return -change if expr.op=="reversal" else change
