"""Daily-equity metrics; explicit 252-session convention and zero risk-free rate."""
import math
import statistics


class TradingMetrics:
    """Accumulate fills without retaining order history, including for chunked results."""

    def __init__(self, initial_equity):
        self.previous_equity = initial_equity
        self.daily_value = 0
        self.turnover = 0.0
        self.open_trades = {}
        self.closed = 0
        self.wins = 0

    def fill(self, symbol, side, quantity, price, fees):
        value = quantity * price
        self.daily_value += value
        shares, cash_flow = self.open_trades.get(symbol, (0, 0))
        if side == 'buy':
            shares += quantity
            cash_flow -= value + fees
        else:
            shares -= quantity
            cash_flow += value - fees
        if shares:
            self.open_trades[symbol] = shares, cash_flow
        else:
            del self.open_trades[symbol]
            self.closed += 1
            self.wins += cash_flow > 0

    def close_day(self, equity):
        self.turnover += self.daily_value / (2 * self.previous_equity)
        self.previous_equity = equity
        self.daily_value = 0

    def corporate_action(self, symbol, share_delta, dividend):
        shares, cash_flow = self.open_trades[symbol]
        self.open_trades[symbol] = shares + share_delta, cash_flow + dividend

    def summary(self):
        return {'turnover': self.turnover, 'closed_trades': self.closed, 'winning_trades': self.wins,
                'trade_win_rate': self.wins / self.closed if self.closed else None}


def summarize(curve, initial_cash):
    values = [initial_cash] + [p.equity_cents for p in curve]
    returns = [b/a-1 for a,b in zip(values,values[1:])]
    peak = initial_cash
    drawdown = 0.0
    for value in values:
        peak = max(peak,value)
        drawdown = max(drawdown,1-value/peak)
    std = statistics.stdev(returns) if len(returns)>1 else 0
    annual_log = math.log(values[-1]/initial_cash)*252/len(returns) if values[-1]>0 else None
    return {'total_return':values[-1]/initial_cash-1,
            'annual_return': math.expm1(annual_log) if annual_log is not None and annual_log<700 else (-1 if annual_log is None else None),
            'max_drawdown':drawdown,'annual_volatility':std*math.sqrt(252),
            'sharpe':statistics.mean(returns)/std*math.sqrt(252) if std else None,
            'positive_day_ratio':sum(r>0 for r in returns)/len(returns)}
