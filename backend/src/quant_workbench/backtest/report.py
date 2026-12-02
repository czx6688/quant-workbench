"""Presentation metrics for both current and previously saved results."""
from datetime import date
from math import sqrt
from statistics import mean

from .metrics import summarize
from types import SimpleNamespace


def report_metrics(curve, result):
    config = result['config']
    initial = config['initial_cash_cents']
    points = [SimpleNamespace(equity_cents=row['equity_cents']) for row in curve]
    base = summarize(points, initial)
    daily = []
    cycle_returns = {}
    peak = previous = initial
    underwater = longest = 0
    for row in curve:
        equity = row['equity_cents']
        day = date.fromisoformat(row['trade_date'])
        cycle = day.isocalendar()[:2] if config.get('frequency') == 'weekly' else day
        cycle_start, _ = cycle_returns.get(cycle, (previous, previous))
        cycle_returns[cycle] = (cycle_start, equity)
        daily.append(equity / previous - 1)
        previous = equity
        if equity >= peak:
            peak = equity
            underwater = 0
        else:
            underwater += 1
            longest = max(longest, underwater)

    cycles = [end / start - 1 for start, end in cycle_returns.values()]
    wins = [value for value in cycles if value > 0]
    losses = [value for value in cycles if value < 0]
    downside = sqrt(mean(min(value, 0) ** 2 for value in daily))
    drawdown = base['max_drawdown']
    annual = base['annual_return']
    turnover = result.get('metrics', {}).get('turnover')
    return {
        **base, 'final_equity_cents': previous,
        'sortino': mean(daily) / downside * sqrt(252) if downside else None,
        'calmar': annual / drawdown if drawdown and annual is not None else None,
        'average_daily_turnover': turnover / len(daily) if turnover is not None else None,
        'trading_periods': len(cycles), 'winning_periods': len(wins), 'losing_periods': len(losses),
        'period_win_rate': len(wins) / len(cycles),
        'profit_loss_ratio': mean(wins) / -mean(losses) if wins and losses else None,
        'average_period_return': mean(cycles), 'max_period_gain': max(wins, default=None),
        'max_period_loss': min(losses, default=None), 'max_drawdown_days': longest,
    }
