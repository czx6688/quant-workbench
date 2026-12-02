"""Point-in-time membership and corporate actions for a single frozen data snapshot."""
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from .contracts import Contract

SHANGHAI = timezone(timedelta(hours=8))
Symbol = Annotated[str, Field(pattern=r'^(?:SYN[0-9]{4}|(?:SH|SZ|BJ)\.[0-9]{6})$')]
UniverseKey = Annotated[str, Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,39}$')]


def session_as_of(day: date, session: Literal['open', 'close']) -> datetime:
    return datetime.combine(day, time(9, 25) if session == 'open' else time(16), SHANGHAI)


class MembershipChange(Contract):
    effective_date: date
    available_at: AwareDatetime
    members: tuple[Symbol, ...] = Field(max_length=6000)

    @model_validator(mode='after')
    def validate_members(self):
        if len(set(self.members)) != len(self.members):
            raise ValueError('成分名单包含重复证券')
        return self


class HistoricalUniverse(Contract):
    key: UniverseKey
    name: str = Field(min_length=1, max_length=100)
    changes: tuple[MembershipChange, ...] = Field(min_length=1, max_length=10000)


class CorporateAction(Contract):
    symbol: Symbol
    ex_date: date
    available_at: AwareDatetime
    share_numerator: int = Field(default=1, ge=1, le=10000)
    share_denominator: int = Field(default=1, ge=1, le=10000)
    cash_per_share_cents: int = Field(default=0, ge=0, le=1000000)
    pay_date: date | None = None

    @model_validator(mode='after')
    def validate_dates(self):
        if self.available_at > session_as_of(self.ex_date, 'open'):
            raise ValueError('公司行动须在除权日开盘决策前已知')
        if self.pay_date and self.pay_date < self.ex_date:
            raise ValueError('派息到账日期不得早于除权日')
        if not self.cash_per_share_cents and self.pay_date:
            raise ValueError('无现金派息时不得设置到账日期')
        if self.share_numerator == self.share_denominator and not self.cash_per_share_cents:
            raise ValueError('公司行动须改变股份比例或含现金派息')
        return self

    def reference_price(self, previous_close: int) -> Decimal:
        value = Decimal(previous_close - self.cash_per_share_cents) * self.share_denominator / self.share_numerator
        if value <= 0:
            raise ValueError(f'{self.symbol} {self.ex_date} 公司行动超过参考前收，无法计算除权价')
        return value


class MarketHistory(Contract):
    snapshot: str = Field(pattern=r'^[0-9a-f]{64}$')
    name: str = Field(min_length=1, max_length=100)
    source: str = Field(min_length=1, max_length=200)
    coverage_start: date
    coverage_end: date
    universes: tuple[HistoricalUniverse, ...] = Field(default=(), max_length=100)
    actions: tuple[CorporateAction, ...] = Field(default=(), max_length=100000)

    @model_validator(mode='after')
    def validate_history(self):
        if not self.name.strip() or not self.source.strip():
            raise ValueError('请填写版本名称和资料来源')
        if self.coverage_start > self.coverage_end:
            raise ValueError('覆盖起日不得晚于止日')
        if not self.universes and not self.actions:
            raise ValueError('至少导入一个历史股票池或一项公司行动')
        if len({universe.key for universe in self.universes}) != len(self.universes):
            raise ValueError('股票池标识重复')
        if len({(action.symbol, action.ex_date) for action in self.actions}) != len(self.actions):
            raise ValueError('同一证券在同一除权日只能有一条公司行动，请合并其派息与股数变化')
        for universe in self.universes:
            if not universe.name.strip():
                raise ValueError('请填写历史股票池名称')
            first = min(universe.changes, key=lambda change: change.effective_date)
            if first.effective_date != self.coverage_start or first.available_at > session_as_of(self.coverage_start, 'open'):
                raise ValueError(f'{universe.key} 缺少覆盖起日开盘前已知的完整初始成分')
            dates = {change.effective_date for change in universe.changes}
            if len(dates) != len(universe.changes) or max(dates) > self.coverage_end:
                raise ValueError(f'{universe.key} 的成分生效日期重复或超出覆盖范围')
        if any(not self.coverage_start <= action.ex_date <= self.coverage_end for action in self.actions):
            raise ValueError('公司行动超出覆盖范围')
        if sum(len(change.members) for universe in self.universes for change in universe.changes) > 2000000:
            raise ValueError('历史股票池成分记录超过 200 万条')
        return self

    def verify_snapshot(self, dataset) -> None:
        calendar = set(dataset.calendar)
        symbols = {instrument.symbol for instrument in dataset.instruments}
        for endpoint in (self.coverage_start, self.coverage_end):
            if endpoint not in calendar:
                raise ValueError('覆盖起止日期须属于快照交易日历')
        for universe in self.universes:
            for change in universe.changes:
                if change.effective_date not in calendar:
                    raise ValueError(f'{universe.key} 的成分生效日期不在快照交易日历中')
                if not set(change.members) <= symbols:
                    raise ValueError(f'{universe.key} 的成分包含快照中缺少的证券')
        for action in self.actions:
            if action.symbol not in symbols or action.ex_date not in calendar:
                raise ValueError('公司行动的证券或除权日不在快照中')


class MarketHistoryView:
    def __init__(self, history: MarketHistory):
        self.history = history
        self.membership = {}
        for universe in history.universes:
            changes = sorted(universe.changes, key=lambda change: change.effective_date)
            self.membership[universe.key] = (tuple(change.effective_date for change in changes), tuple(changes))
        self.actions_by_date = {}
        self.actions_by_symbol = {}
        for action in sorted(history.actions, key=lambda action: (action.ex_date, action.symbol)):
            self.actions_by_date.setdefault(action.ex_date, {})[action.symbol] = action
            self.actions_by_symbol.setdefault(action.symbol, []).append(action)

    def check_range(self, start: date, end: date) -> None:
        if not self.history.coverage_start <= start <= end <= self.history.coverage_end:
            raise ValueError('日期超出历史资料版本覆盖范围')

    def members(self, key: str, day: date, as_of: datetime) -> tuple[str, ...]:
        self.check_range(day, day)
        dates, changes = self.membership[key]
        stop = bisect_right(dates, day)
        for index in range(stop - 1, -1, -1):
            change = changes[index]
            if change.available_at <= as_of:
                return change.members
        raise ValueError('该时点缺少已公开的成分名单')

    def candidate_symbols(self, key: str, start: date, end: date) -> set[str]:
        self.check_range(start, end)
        dates, changes = self.membership[key]
        opening = session_as_of(start, 'open')
        closing = session_as_of(end, 'close')
        result = set(self.members(key, start, opening))
        for change in changes[:bisect_right(dates, end)]:
            if change.available_at <= closing and (change.effective_date > start or change.available_at > opening):
                result.update(change.members)
        return result


class PriceAdjustments:
    """Scale older raw prices to the basis of actions observed by the target session."""

    def __init__(self):
        self.dates: list[date] = []
        self.cumulative: list[Decimal] = [Decimal(1)]

    def append(self, action: CorporateAction, previous_close: int) -> None:
        if self.dates and action.ex_date <= self.dates[-1]:
            raise ValueError('公司行动须按除权日期顺序应用')
        factor = action.reference_price(previous_close) / previous_close
        self.dates.append(action.ex_date)
        self.cumulative.append(self.cumulative[-1] * factor)

    def scale(self, bar_day: date, target_day: date) -> Decimal:
        return self.cumulative[bisect_right(self.dates, target_day)] / self.cumulative[bisect_right(self.dates, bar_day)]

    @classmethod
    def from_bars(cls, actions, rows, through: date):
        """Build an adjustment window from raw rows, using only closes preceding each ex date."""
        result = cls()
        dates = sorted(rows)
        for action in actions:
            if action.ex_date > through:
                break
            index = bisect_left(dates, action.ex_date)
            if index:
                previous = rows[dates[index - 1]]
                if previous.available_at <= session_as_of(action.ex_date, 'open'):
                    result.append(action, previous.close_cents)
        return result

    def close(self, bar, target_day: date) -> Decimal:
        return bar.close_cents * self.scale(bar.trade_date, target_day)

    def rounded_close(self, bar, target_day: date) -> int:
        return max(1, int(self.close(bar, target_day).to_integral_value(rounding=ROUND_HALF_UP)))
