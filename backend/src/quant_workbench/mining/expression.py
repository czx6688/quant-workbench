"""Portable, finite factor vocabulary. All emitted Qlib text originates here."""
from dataclasses import dataclass

COMMIT = "54355232463878d2eebb91fe0ee5fa7fa1f5976c"
FIELDS = ("close", "volume", "amount")
OPS = ("return", "mean", "volatility", "volume_change", "amount_change", "momentum", "reversal", "rolling_sum", "rolling_max", "rolling_min", "alpha158_ma")
TRANSFORMS = ("raw", "rank", "zscore")


@dataclass(frozen=True)
class Expression:
    op: str
    window: int
    transform: str = "raw"
    field: str = "close"

    def __post_init__(self):
        if self.op not in OPS or self.field not in FIELDS or self.transform not in TRANSFORMS:
            raise ValueError("未知因子算子、字段或截面变换")
        if type(self.window) is not int or not 1 <= self.window <= 252:
            raise ValueError("回看期必须为 1–252 的整数")
        if self.op not in ("mean", "rolling_sum", "rolling_min", "rolling_max") and self.field != "close":
            raise ValueError("该算子使用固定输入字段")

    def compile(self):
        w = self.window
        if self.op=="alpha158_ma":
            from qlib.contrib.data.loader import Alpha158DL
            fields,_ = Alpha158DL.get_feature_config({"rolling":{"windows":[w],"include":["MA"]}})
            return fields[0]
        field = "$" + self.field
        source = {"volume_change": "$volume", "amount_change": "$amount"}.get(self.op, "$close")
        change = f"({source}/Ref({source},{w})-1)"
        if self.op == "reversal":
            return f"(-1*{change})"
        if self.op == "volatility":
            return f"Std(($close/Ref($close,1)-1),{w})"
        rolling = {"mean": "Mean", "rolling_sum": "Sum", "rolling_max": "Max", "rolling_min": "Min"}
        if self.op in rolling:
            return f"{rolling[self.op]}({field},{w})"
        return change

    def warmup(self):
        return self.window - 1 if self.op in ("mean","rolling_sum","rolling_max","rolling_min","alpha158_ma") else self.window
