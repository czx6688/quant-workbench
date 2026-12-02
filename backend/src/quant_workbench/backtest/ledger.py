from decimal import Decimal, ROUND_HALF_UP

from quant_workbench.data.market_history import CorporateAction
from .models import BacktestConfig, Fees


def round_cents(value: Decimal) -> int:
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def calculate_fees(notional: int, side: str, config: BacktestConfig) -> Fees:
    if notional <= 0 or side not in ('buy', 'sell'):
        raise ValueError('Invalid fee input')
    if config.fee_rate is not None:
        return Fees(round_cents(notional * config.fee_rate), 0, 0)
    return Fees(max(config.minimum_commission_cents, round_cents(notional * config.commission_rate)),
                round_cents(notional * config.sell_tax_rate) if side == 'sell' else 0,
                round_cents(notional * config.transfer_rate))


class Ledger:
    def __init__(self, initial_cash_cents: int):
        if initial_cash_cents <= 0:
            raise ValueError('Initial cash must be positive')
        self.cash = initial_cash_cents
        self.positions: dict[str, int] = {}
        self.bought_today: dict[str, int] = {}
        self.receivables = {}
        self.receivables_cents = 0
        self.session = -1

    def advance(self, session: int):
        if session <= self.session:
            raise ValueError('Sessions must move forward')
        self.session = session
        self.bought_today = {}

    def sellable(self, symbol: str) -> int:
        return self.positions.get(symbol, 0) - self.bought_today.get(symbol, 0)

    def settle_receivables(self, day) -> None:
        for pay_date in tuple(self.receivables):
            if pay_date <= day:
                amount = self.receivables.pop(pay_date)
                self.receivables_cents -= amount
                self.cash += amount

    def apply_corporate_action(self, action: CorporateAction) -> tuple[int, int]:
        old_quantity = self.positions[action.symbol]
        quantity, remainder = divmod(old_quantity * action.share_numerator, action.share_denominator)
        if remainder:
            raise ValueError(f'{action.symbol} {action.ex_date} 公司行动会产生零碎股份，缺少零碎股处理规则')
        self.positions[action.symbol] = quantity
        dividend = old_quantity * action.cash_per_share_cents
        if action.pay_date and action.pay_date > action.ex_date:
            self.receivables[action.pay_date] = self.receivables.get(action.pay_date, 0) + dividend
            self.receivables_cents += dividend
        else:
            self.cash += dividend
        return quantity - old_quantity, dividend

    def execute(self, symbol: str, side: str, quantity: int, price: int, fees: Fees) -> str | None:
        if self.session < 0 or side not in ('buy', 'sell') or quantity <= 0 or price <= 0 or min(fees.commission, fees.sell_tax, fees.transfer) < 0:
            raise ValueError('Invalid ledger operation')
        notional = quantity * price
        if side == 'buy':
            if self.cash < notional + fees.total:
                return 'INSUFFICIENT_CASH'
            self.cash -= notional + fees.total
            self.positions[symbol] = self.positions.get(symbol, 0) + quantity
            self.bought_today[symbol] = self.bought_today.get(symbol, 0) + quantity
        else:
            if quantity > self.positions.get(symbol, 0):
                return 'INSUFFICIENT_POSITION'
            if quantity > self.sellable(symbol):
                return 'T_PLUS_ONE'
            if self.cash + notional < fees.total:
                return 'INSUFFICIENT_CASH_FOR_FEES'
            self.cash += notional - fees.total
            self.positions[symbol] -= quantity
            if self.positions[symbol] == 0:
                del self.positions[symbol]
        return None

    def market_value(self, prices: dict[str, int]) -> int:
        return sum(quantity * prices[symbol] for symbol, quantity in self.positions.items())
