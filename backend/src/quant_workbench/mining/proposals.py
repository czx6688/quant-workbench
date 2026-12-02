import json
import re
from dataclasses import asdict

from pydantic import BaseModel, ConfigDict, Field

from quant_workbench.infrastructure.ai_provider import ModelProvider
from .expression import OPS, FIELDS, TRANSFORMS, Expression


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1,max_length=80)
    reason: str = Field(min_length=1,max_length=2000)
    category: str = Field(min_length=1,max_length=60)
    expression: dict
    hypothesis: str | None = Field(default=None, min_length=1, max_length=2000)
    suggestions: list[str] = Field(default_factory=list,max_length=8)


def validate(raw):
    p = Proposal.model_validate(raw)
    expr = Expression(**p.expression)
    return p.model_dump() | {"expression":asdict(expr)}


def propose(settings, spec, provider=None):
    if spec["mode"] == "model":
        prompt = ("研究目标：" + spec["goal"] + "\n生成 "+str(spec["count"])+" 个不同的假设，只输出 JSON 数组。"
                  "每项必须包含 name, reason, category, expression，可选 hypothesis 描述可检验的假设，suggestions 字符串数组列出优化建议。expression 是对象，op 仅限 "
                  +", ".join(OPS)+"，window 是 1–252 整数，transform 仅限 "+", ".join(TRANSFORMS)
                  +"，field 仅限 "+", ".join(FIELDS)+"，非滚动算子默认使用 close。不要输出代码。")
        provider = provider or ModelProvider(settings)
        raw = provider.generate(prompt)
        try:
            candidates = json.loads(raw)
        except ValueError:
            candidates = []
        return candidates, {"prompt":prompt,"response":raw,"model":provider.model}
    templates = [("reversal","短期反转","短期价格下跌后可能出现均值回归。"),("volume_change","成交量变化","成交量扩张可能反映关注度变化。"),
                 ("momentum","价格动量","近期趋势可能延续。"),("volatility","收益波动","波动变化可能反映风险重新定价。"),
                 ("mean","移动均价","价格水平可用于检查截面规模偏差。"),("amount_change","成交额变化","资金参与度的变化可能领先价格调整。")]
    direction = re.search(r"反转|反弹|均值回归|动量|趋势", spec["goal"])
    if direction and direction.group() in ("动量", "趋势"):
        templates = templates[2:]+templates[:2]
    rows = [dict(name=name,reason=reason,category="价量",expression={"op":op,"window":5}) for op,name,reason in templates[:spec["count"]]]
    return rows, {"generator":"本地规则模板 v1","goal":spec["goal"]}
