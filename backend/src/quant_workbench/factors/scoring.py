"""Shared scoring for factor research and saved strategies."""
from datetime import date
from itertools import groupby
from math import isfinite
from statistics import mean, stdev
from quant_workbench.mining.expression import Expression
from quant_workbench.mining.native import raw_value
from typing import Annotated, Literal

from pydantic import Field, model_validator

from quant_workbench.code_runner.interpreter import Program
from quant_workbench.data.contracts import Contract
from quant_workbench.factors.catalog import CATALOG, financial_value, market_value

Identity = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
MissingPolicy = Literal['exclude', 'neutral']
MAX_COMPONENTS = 16


class Component(Contract):
    kind: str = Field(min_length=1, max_length=50)
    lookback: int = Field(default=1, ge=1, le=503)
    direction: Literal['high', 'low'] = 'high'
    weight: float = Field(default=1, gt=0, le=1000000, allow_inf_nan=False)
    version_id: Identity | None = None
    mining_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$",exclude_if=lambda v:v is None)
    expression: Expression | None = Field(default=None,exclude_if=lambda v:v is None)

    @model_validator(mode='before')
    @classmethod
    def set_default_lookback(cls, values):
        if isinstance(values, dict) and 'lookback' not in values and isinstance(values.get('kind'), str):
            definition = CATALOG.get(values['kind'])
            if definition and definition.default_lookback is not None:
                return values | {'lookback': definition.default_lookback}
        return values

    @model_validator(mode='after')
    def validate_kind(self):
        if (self.kind == 'python') != (self.version_id is not None):
            raise ValueError('Python 因子必须选择已保存版本，内置因子无需版本标识')
        if self.kind == 'mining':
            if not self.expression or not self.mining_id or self.lookback!=self.expression.window:
                raise ValueError('研究因子必须绑定固定版本和回看期')
            return self
        if self.expression is not None or self.mining_id is not None:
            raise ValueError('只有研究因子可包含挖掘表达式')
        if self.kind == 'python':
            return self
        definition = CATALOG.get(self.kind)
        if definition is None:
            raise ValueError(f'未知内置因子：{self.kind}')
        if not definition.min_lookback <= self.lookback <= definition.max_lookback:
            raise ValueError(f'{definition.name} 的回看期须为 {definition.min_lookback} 至 {definition.max_lookback} 日')
        return self

    @property
    def requires_financial(self):
        return self.kind not in ('python','mining') and CATALOG[self.kind].requires_financial

    @property
    def history_size(self):
        if self.expression:
            return self.expression.warmup()+1
        if self.requires_financial:
            return 0
        prior = self.kind == 'python' or CATALOG[self.kind].prior_bar
        return self.lookback + int(prior)


def program_definitions(repository, components):
    definitions = {}
    for identity in sorted({entry.version_id for entry in components if entry.version_id}):
        draft = repository.get(identity)
        definitions[identity] = {'code': draft['code'], 'parameters': draft['parameters']}
    return definitions


def compile_programs(definitions):
    return {identity: (Program(draft['code'], 'factor'), draft['parameters'])
            for identity, draft in definitions.items()}


def average_ranks(values):
    ranks = {}
    position = 1
    for _, members in groupby(sorted(values, key=values.__getitem__), key=values.__getitem__):
        tied = list(members)
        rank = position + (len(tied) - 1) / 2
        ranks.update(dict.fromkeys(tied, rank))
        position += len(tied)
    return ranks


def directed_ranks(values, direction):
    ranks = average_ranks(values)
    if len(ranks) <= 1:
        return dict.fromkeys(ranks, 0.0)
    sign = 1 if direction == 'high' else -1
    return {symbol: sign * (2 * (rank - 1) / (len(ranks) - 1) - 1) for symbol, rank in ranks.items()}


def score_cross_section(components, measurements, missing):
    for component,column in zip(components,measurements):
        if not component.expression or not column:
            continue
        if component.expression.transform=="rank":
            column.update({k:r/len(column) for k,r in average_ranks(column).items()})
        elif component.expression.transform=="zscore":
            sigma = stdev(column.values()) if len(column)>1 else 0
            if sigma:
                center = mean(column.values())
                column.update({k:(v-center)/sigma for k,v in column.items()})
            else:
                column.clear()
    ranks = [directed_ranks(values, component.direction) for component, values in zip(components, measurements)]
    total = sum(component.weight for component in components)
    weights = [component.weight / total for component in components]
    scores = {}
    for symbol in sorted(set().union(*ranks)):
        if missing == 'exclude' and any(symbol not in column for column in ranks):
            continue
        scores[symbol] = sum(weight * column.get(symbol, 0) for weight, column in zip(weights, ranks))
    return weights, ranks, scores


def visible_tail(rows, history_days, as_of):
    visible = []
    for day in reversed(history_days):
        bar = rows.get(day)
        if bar is None or bar.available_at > as_of:
            break
        visible.append(bar)
    return tuple(reversed(visible))


def calculate(component, symbol: str, bars, programs, budget, as_of, day: date,
              adjustments=None, financial=None, history_attached=False):
    if component.requires_financial:
        value = financial_value(CATALOG[component.kind], financial, symbol, as_of)
    elif not bars:
        return None
    elif component.kind in ('previous_close', 'price_change', 'opening_gap', 'amplitude'):
        value = market_value(component, bars[-2:], day, adjustments, financial, as_of, history_attached)
    elif len(bars) < component.history_size:
        return None
    elif component.expression:
        value = raw_value(component.expression,bars[-component.history_size:])
    elif component.kind == 'python':
        program, parameters = programs[component.version_id]
        closes = tuple(adjustments.rounded_close(bar, day) if adjustments else bar.close_cents
                       for bar in bars[-component.history_size:])
        value = program.execute(closes, parameters, budget=budget)
    else:
        value = market_value(component, bars[-component.history_size:], day, adjustments, financial, as_of, history_attached)
    if value is None:
        return None
    try:
        number = float(value)
    except OverflowError:
        raise ValueError('因子结果超出数值范围') from None
    if not isfinite(number):
        raise ValueError('因子结果必须是有限数值')
    return number
