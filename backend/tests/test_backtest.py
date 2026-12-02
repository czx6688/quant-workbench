from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from quant_workbench.backtest.engine import run
from quant_workbench.backtest.ledger import Ledger, calculate_fees
from quant_workbench.backtest.metrics import TradingMetrics
from quant_workbench.backtest.models import BacktestConfig, Fees
from quant_workbench.data.contracts import DailyBar, Dataset, Instrument, SyntheticSpec
from quant_workbench.data.synthetic import generate
from quant_workbench.strategies.builtin import EqualWeight, Momentum


def fixture_data(prices=((1000, 1000), (1100, 1200), (1300, 1300)), suspended_day=None, zero_day=None):
    start = date(2024, 1, 2)
    calendar = tuple(start + timedelta(days=i) for i in range(len(prices)))
    bars = tuple(DailyBar(symbol='SYN0001', trade_date=day,
                         available_at=datetime(day.year, day.month, day.day, 16, tzinfo=timezone(timedelta(hours=8))),
                         open_cents=opening, close_cents=close, high_cents=max(opening, close), low_cents=min(opening, close),
                         volume_shares=0 if index in (suspended_day, zero_day) else 100000,
                         suspended=index == suspended_day)
                 for index, (day, (opening, close)) in enumerate(zip(calendar, prices)))
    return Dataset(spec=SyntheticSpec(start=start, sessions=len(prices), instruments=1),
                   instruments=(Instrument(symbol='SYN0001', name='模拟'),), calendar=calendar, bars=bars)


def free_config(**updates):
    return BacktestConfig(**(dict(initial_cash_cents=100000, lot_size=10, commission_rate=0,
                                 minimum_commission_cents=0, sell_tax_rate=0, transfer_rate=0,
                                 slippage_bps=0, synthetic_limit_ratio=Decimal('.5')) | updates))


class Scripted:
    name = 'test-only'
    version = '1'

    def __init__(self, targets):
        self.targets = targets
        self.contexts = []

    def target_weights(self, context):
        self.contexts.append(context)
        return self.targets[len(self.contexts) - 1]


def test_hand_calculated_cash_equity_and_signal_delay():
    strategy = Scripted([{'SYN0001': Decimal('.5')}, {}])
    result = run(fixture_data(), strategy, free_config())
    assert [point.equity_cents for point in result.curve] == [100000, 105000, 110000]
    assert [point.cash_cents for point in result.curve] == [100000, 45000, 110000]
    assert [(o.side, o.quantity, o.price_cents) for o in result.orders] == [('buy', 50, 1100), ('sell', 50, 1300)]
    assert result.orders[0].signal_date == date(2024, 1, 2)
    assert result.orders[0].trade_date == date(2024, 1, 3)
    assert result.curve[1].sellable == (('SYN0001', 0),)
    assert result.metrics['turnover'] == pytest.approx(55000 / 200000 + 65000 / 210000)
    assert result.metrics['closed_trades'] == result.metrics['winning_trades'] == 1
    assert result.metrics['trade_win_rate'] == 1
    assert len(strategy.contexts) == 2  # No unused terminal signal, no forced liquidation.
    assert all(bar.available_at <= context.as_of for context in strategy.contexts for bars in context.history.values() for bar in bars)
    assert len(strategy.contexts[0].history['SYN0001']) == 1
    with pytest.raises(TypeError):
        strategy.contexts[0].history['SYN0001'] = ()


def test_t_plus_one_and_rejections_do_not_mutate_ledger():
    ledger = Ledger(100000)
    ledger.advance(0)
    fees = Fees(500, 0, 10)
    assert ledger.execute('SYN0001', 'buy', 50, 1000, fees) is None
    assert ledger.cash == 49490
    assert ledger.execute('SYN0001', 'sell', 50, 1000, fees) == 'T_PLUS_ONE'
    assert ledger.cash == 49490 and ledger.positions['SYN0001'] == 50
    ledger.advance(1)
    assert ledger.sellable('SYN0001') == 50
    assert ledger.execute('SYN0001', 'sell', 60, 1000, fees) == 'INSUFFICIENT_POSITION'
    assert ledger.execute('SYN0001', 'buy', 50, 1000, fees) == 'INSUFFICIENT_CASH'
    assert ledger.execute('SYN0001', 'sell', 50, 1000, Fees(500, 25, 10)) is None
    assert ledger.cash == 98955 and ledger.positions == {}


def test_win_rate_counts_flat_to_flat_after_fees():
    stats = TradingMetrics(100000)
    stats.fill('A', 'buy', 2, 100, 1)
    stats.fill('A', 'sell', 1, 103, 1)
    assert stats.summary()['trade_win_rate'] is None
    stats.fill('A', 'sell', 1, 100, 1)  # Flat after fees is a closed, non-winning trade.
    stats.fill('A', 'buy', 1, 100, 0)
    stats.fill('B', 'buy', 1, 100, 0)  # Still open at the end.
    stats.fill('A', 'sell', 1, 105, 1)
    assert stats.summary()['closed_trades'] == 2
    assert stats.summary()['winning_trades'] == 1
    assert stats.summary()['trade_win_rate'] == .5


def test_fee_rounding_minimum_and_sell_only_tax():
    config = BacktestConfig()
    buy = calculate_fees(100000, 'buy', config)
    sell = calculate_fees(100000, 'sell', config)
    assert buy == Fees(500, 0, 1)
    assert sell == Fees(500, 50, 1)
    assert calculate_fees(100050, 'sell', free_config(sell_tax_rate=Decimal('.01'))).sell_tax == 1001


@pytest.mark.parametrize('kwargs,reason', [({'suspended_day':1}, 'SUSPENDED'), ({'zero_day':1}, 'ZERO_VOLUME')])
def test_nontradable_order_expires(kwargs, reason):
    result = run(fixture_data(**kwargs), Scripted([{'SYN0001': '.5'}, {}]), free_config())
    assert len(result.orders) == 1
    assert result.orders[0].reason == reason
    assert result.orders[0].fees.total == 0
    assert result.metrics['turnover'] == 0
    assert result.metrics['trade_win_rate'] is None
    assert all(point.cash_cents == 100000 for point in result.curve)


def test_synthetic_limit_and_adverse_slippage():
    limited = run(fixture_data(), Scripted([{'SYN0001': '.5'}, {}]), free_config(synthetic_limit_ratio='.1'))
    assert limited.orders[0].reason == 'LIMIT_UP'
    slipped = run(fixture_data(), Scripted([{'SYN0001': '.5'}, {}]), free_config(slippage_bps=10))
    assert [o.price_cents for o in slipped.orders] == [1102, 1298]
    assert slipped.curve[-1].equity_cents == 109800


@pytest.mark.parametrize('target', [{'UNKNOWN':'.1'}, {'SYN0001':'-0.1'}, {'SYN0001':'NaN'}, {'SYN0001':'1.1'}])
def test_invalid_strategy_targets_rejected(target):
    with pytest.raises(ValueError):
        run(fixture_data(), Scripted([target]), free_config())


def test_cash_and_post_fill_position_limits():
    cash = Ledger(1000)
    cash.advance(0)
    assert cash.execute('SYN0001', 'buy', 1, 1000, Fees(1, 0, 0)) == 'INSUFFICIENT_CASH'
    result = run(fixture_data(), Scripted([{'SYN0001': '.5'}, {}]), free_config(max_position_weight='.5'))
    assert result.orders[0].reason == 'POSITION_LIMIT'  # Overnight gap would exceed cap.
    short = run(fixture_data(), Scripted([{'SYN0001': '1'}, {}]), free_config())
    assert short.orders[0].reason == 'INSUFFICIENT_CASH'


def test_sell_limit_down_and_slippage_band():
    data = fixture_data(((1000, 1000), (1000, 1000), (900, 900)))
    result = run(data, Scripted([{'SYN0001': '.5'}, {}]), free_config(synthetic_limit_ratio='.1'))
    assert result.orders[0].status == 'filled'
    assert result.orders[1].reason == 'LIMIT_DOWN'
    assert result.curve[-1].positions == (('SYN0001', 50),)
    outside = run(fixture_data(((1000, 1000), (1099, 1099))), Scripted([{'SYN0001':'.5'}]),
                  free_config(synthetic_limit_ratio='.1', slippage_bps=100))
    assert outside.orders[0].reason == 'SLIPPAGE_OUTSIDE_BAND'


def test_rotation_sells_before_buying_and_accounting_fees():
    raw = generate(SyntheticSpec(sessions=3, instruments=2)).model_dump(mode='json')
    for bar in raw['bars']:
        for field in ('open_cents', 'close_cents', 'high_cents', 'low_cents'):
            bar[field] = 1000
        bar['suspended'] = False
        bar['volume_shares'] = 100000
    result = run(Dataset.model_validate(raw), Scripted([{'SYN0002': '.8'}, {'SYN0001':'.8'}]),
                 free_config(minimum_commission_cents=100))
    assert [(o.symbol, o.side) for o in result.orders] == [('SYN0002','buy'), ('SYN0002','sell'), ('SYN0001','buy')]
    assert all(o.status == 'filled' for o in result.orders)
    assert result.curve[-1].equity_cents == 100000 - sum(o.fees.total for o in result.orders)


def test_builtins_deterministic_weekly_and_momentum_warmup():
    data = generate(SyntheticSpec(sessions=20, instruments=3))
    config = BacktestConfig(frequency='weekly')
    first = run(data, EqualWeight(), config)
    assert first == run(data, EqualWeight(), config)
    assert any(order.status == 'filled' for order in first.orders)
    assert all(point.cash_cents >= 0 and point.equity_cents == point.cash_cents + point.market_value_cents for point in first.curve)
    allowed_signals = {day for index, day in enumerate(data.calendar[:-1]) if index == 0 or day.isocalendar()[:2] != data.calendar[index-1].isocalendar()[:2]}
    assert {order.signal_date for order in first.orders} <= allowed_signals
    momentum = run(data, Momentum(lookback=5, top=2), BacktestConfig())
    assert momentum.orders[0].trade_date >= data.calendar[6]
