from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import Field

from quant_workbench.data.contracts import Contract


class BacktestConfig(Contract):
    initial_cash_cents: int = Field(default=10000000, gt=0)
    frequency: Literal['daily', 'weekly'] = 'daily'
    decision_time: Literal['close', 'open', 'both'] = 'close'
    fee_rate: Decimal | None = Field(default=None, ge=0, le=Decimal('.1'))
    position_limit: Decimal | None = Field(default=None, gt=0, le=1)
    benchmark: str = 'synthetic_equal_weight'
    lot_size: int = Field(default=100, gt=0, le=10000)
    commission_rate: Decimal = Field(default=Decimal('0.0003'), ge=0, le=Decimal('0.1'))
    minimum_commission_cents: int = Field(default=500, ge=0)
    sell_tax_rate: Decimal = Field(default=Decimal('0.0005'), ge=0, le=Decimal('0.1'))
    transfer_rate: Decimal = Field(default=Decimal('0.00001'), ge=0, le=Decimal('0.1'))
    slippage_bps: int = Field(default=5, ge=0, le=1000)
    synthetic_limit_ratio: Decimal = Field(default=Decimal('0.1'), gt=0, lt=1)
    max_position_weight: Decimal = Field(default=Decimal('1'), gt=0, le=1)
    max_total_weight: Decimal = Field(default=Decimal('1'), gt=0, le=1)


@dataclass(frozen=True)
class Fees:
    commission: int
    sell_tax: int
    transfer: int

    @property
    def total(self):
        return self.commission + self.sell_tax + self.transfer


@dataclass(frozen=True)
class OrderResult:
    signal_date: date
    trade_date: date
    symbol: str
    side: str
    quantity: int
    status: str
    reason: str | None
    price_cents: int | None
    fees: Fees
    signal_session: str = 'close'


@dataclass(frozen=True)
class EquityPoint:
    trade_date: date
    cash_cents: int
    market_value_cents: int
    equity_cents: int
    positions: tuple[tuple[str, int], ...]
    sellable: tuple[tuple[str, int], ...]
    benchmark_nav: float | None = None
    excess_return: float | None = None
    receivables_cents: int = 0


@dataclass(frozen=True)
class BacktestResult:
    strategy: str
    strategy_version: str
    config: BacktestConfig
    orders: tuple[OrderResult, ...]
    curve: tuple[EquityPoint, ...]
    is_synthetic: bool = True
    engine_version: str = 'daily-v3'
    metrics: dict = field(default_factory=dict)
