"""Versioned top-K strategy over the same scores as research."""
from decimal import Decimal, ROUND_DOWN

from quant_workbench.code_runner.interpreter import OperationBudget
from quant_workbench.factors.scoring import Component, calculate, compile_programs, score_cross_section, visible_tail


class FactorCombination:
    factor_observations = True

    def __init__(self, definition, factor_programs, financial):
        self.components = tuple(Component.model_validate(item) for item in definition['factors'])
        self.programs = compile_programs(factor_programs)
        if self.programs.keys() != {item.version_id for item in self.components if item.version_id}:
            raise ValueError('运行清单缺少已选定的 Python 因子版本')
        if financial is None and any(item.requires_financial for item in self.components):
            raise ValueError('该策略依赖财务或估值数据，请选择与行情快照匹配的财务版本')
        self.financial = financial
        self.missing = definition['missing']
        self.target = Decimal(definition['target_weight'])
        self.top = definition['top']
        self.history_limit = max(1, *(item.history_size for item in self.components))

    def target_weights(self, context):
        budget = OperationBudget(3_000_000) if self.programs else None
        measurements = [{} for _ in self.components]
        for symbol in context.symbols:
            visible = visible_tail({bar.trade_date: bar for bar in context.history[symbol]},
                                   context.factor_window, context.as_of)
            adjustments = context.factor_adjustments.get(symbol) if context.factor_adjustments else None
            for component, column in zip(self.components, measurements):
                value = calculate(component, symbol, visible, self.programs, budget, context.as_of,
                                  context.as_of.date(), adjustments, self.financial, context.market_history_attached)
                if value is not None:
                    column[symbol] = value
        _, _, scores = score_cross_section(self.components, measurements, self.missing)
        selected = sorted(scores, key=lambda symbol: (-scores[symbol], symbol))[:self.top]
        if not selected:
            return {}
        weight = (self.target / len(selected)).quantize(Decimal('.00000001'), rounding=ROUND_DOWN)
        return dict.fromkeys(selected, weight)
