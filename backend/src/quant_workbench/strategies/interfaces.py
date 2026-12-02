from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Mapping, Protocol

from quant_workbench.data.contracts import DailyBar
from quant_workbench.data.market_history import PriceAdjustments


@dataclass(frozen=True)
class StrategyContext:
    as_of: datetime
    symbols: tuple[str, ...]
    history: Mapping[str, tuple[DailyBar, ...]]
    cash_cents: int
    positions: Mapping[str, int]
    equity_cents: int
    factor_window: tuple[date, ...] = ()
    factor_adjustments: Mapping[str, PriceAdjustments] | None = None
    market_history_attached: bool = False


class Strategy(Protocol):
    name: str
    version: str

    def target_weights(self, context: StrategyContext) -> Mapping[str, Decimal]: ...
