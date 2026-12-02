"""Rolling indicators evaluated on the same visible, adjusted price window as scoring."""
from math import log1p, sqrt
from statistics import correlation, linear_regression, mean, pstdev

RANGE_SIGNALS = {
    'range_position', 'distance_from_low', 'days_since_high', 'days_since_low',
    'average_true_range', 'normalized_true_range',
}
DISTRIBUTION_SIGNALS = {
    'reversal', 'ema_close', 'ema_distance', 'trend_slope', 'trend_r_squared', 'max_drawdown',
    'downside_deviation', 'upside_deviation', 'close_zscore', 'bollinger_width',
}
LIQUIDITY_SIGNALS = {
    'average_turnover', 'relative_turnover', 'average_amount', 'amount_ratio', 'volume_zscore', 'volume_cv',
    'amihud_illiquidity', 'price_volume_correlation', 'signed_volume_ratio',
}


def range_signal(kind, window, price):
    highs = [float(price(bar, 'high_cents')) for bar in window]
    lows = [float(price(bar, 'low_cents')) for bar in window]
    close = float(price(window[-1], 'close_cents'))
    if kind in ('average_true_range', 'normalized_true_range'):
        ranges = [
            max(high, previous) - min(low, previous)
            for high, low, previous in zip(highs[1:], lows[1:],
                                           (float(price(bar, 'close_cents')) for bar in window[:-1]))
        ]
        average = mean(ranges)
        return average / (close if kind == 'normalized_true_range' else 100)
    high, low = max(highs), min(lows)
    if kind == 'days_since_high':
        return highs[::-1].index(high)
    if kind == 'days_since_low':
        return lows[::-1].index(low)
    if kind == 'distance_from_low':
        return close / low - 1
    return (close - low) / (high - low) if high > low else None


def distribution_signal(kind, prices):
    closes = tuple(map(float, prices))
    if kind == 'reversal':
        return 1 - closes[-1] / closes[0]
    if kind in ('ema_close', 'ema_distance'):
        alpha = 2 / (len(closes) + 1)
        average = closes[0]
        for value in closes[1:]:
            average += alpha * (value - average)
        return average / 100 if kind == 'ema_close' else closes[-1] / average - 1
    if kind == 'trend_slope':
        return linear_regression(range(len(closes)), closes).slope / closes[0]
    if kind == 'trend_r_squared':
        return correlation(range(len(closes)), closes) ** 2 if len(set(closes)) > 1 else None
    if kind == 'max_drawdown':
        peak = closes[0]
        drawdown = 0
        for value in closes:
            peak = max(peak, value)
            drawdown = min(drawdown, value / peak - 1)
        return drawdown
    if kind in ('upside_deviation', 'downside_deviation'):
        direction = 1 if kind == 'upside_deviation' else -1
        return sqrt(mean(max(0, direction * (last / first - 1)) ** 2
                         for first, last in zip(closes, closes[1:])))
    average, deviation = mean(closes), pstdev(closes)
    if kind == 'bollinger_width':
        return 4 * deviation / average
    return (closes[-1] - average) / deviation if deviation else None


def liquidity_signal(kind, window, price, day_metric):
    if kind in ('average_turnover', 'relative_turnover', 'average_amount', 'amount_ratio'):
        metric = 'turnover_rate' if kind in ('average_turnover', 'relative_turnover') else 'amount'
        values = [day_metric(bar, metric) for bar in window]
        if any(value is None for value in values):
            return None
        if kind in ('average_turnover', 'average_amount'):
            return mean(values) / (100 if metric == 'turnover_rate' else 1)
        average = mean(values[:-1])
        return values[-1] / average if average else None
    volumes = [bar.volume_shares for bar in window]
    if kind in ('volume_zscore', 'volume_cv'):
        average, deviation = mean(volumes), pstdev(volumes)
        if kind == 'volume_cv':
            return deviation / average if average else None
        return (volumes[-1] - average) / deviation if deviation else None
    closes = [float(price(bar, 'close_cents')) for bar in window]
    if kind == 'price_volume_correlation':
        if len(set(closes)) < 2 or len(set(volumes)) < 2:
            return None
        return correlation(closes, list(map(log1p, volumes)))
    returns = [last / first - 1 for first, last in zip(closes, closes[1:])]
    if kind == 'amihud_illiquidity':
        amounts = [day_metric(bar, 'amount') for bar in window[1:]]
        if not all(amount is not None and amount > 0 for amount in amounts):
            return None
        return mean(abs(value) * 1_000_000 / float(amount) for value, amount in zip(returns, amounts))
    count = sum(volumes[1:])
    if not count:
        return None
    return sum(((value > 0) - (value < 0)) * volume for value, volume in zip(returns, volumes[1:])) / count
