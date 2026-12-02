"""Point-in-time close momentum, measured over the snapshot's session calendar."""
from decimal import Decimal

from quant_workbench.data.market_history import PriceAdjustments, session_as_of
from quant_workbench.infrastructure.batches import BatchRepository, BatchSnapshot
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository


observation_time = session_as_of


def observation_position(calendar, day, session):
    """Exclusive position of the last potentially visible session close."""
    try:
        position = calendar.index(day)
    except ValueError:
        raise ValueError('所选日期不在快照交易日历中') from None
    return position + (session == 'close')


def close_return(first_cents, last_cents):
    return Decimal(last_cents) / first_cents - 1


def preview(engine, snapshot, symbol, day, session, lookback, market_history_id=None):
    dataset, _ = DatasetRepository(engine).get(snapshot)
    stop = observation_position(dataset.calendar, day, session)
    if symbol not in {item.symbol for item in dataset.instruments}:
        raise ValueError('所选证券不在快照中')
    as_of = observation_time(day, session)
    days = dataset.calendar[max(0, stop - lookback - 1):stop]
    result = {'factor': 'close_momentum_v1', 'snapshot': snapshot, 'symbol': symbol,
              'as_of': as_of, 'lookback': lookback, 'value': None,
              'start_day': None, 'end_day': days[-1] if days else None, 'reason': None}
    history = None
    if market_history_id:
        history = MarketHistoryRepository(engine).for_snapshot(market_history_id, snapshot)
        history.check_range(day, day)
        days = tuple(d for d in days if d >= history.history.coverage_start)
        result.update(factor='adjusted_close_momentum_v1', market_history_id=market_history_id,
                      price_basis='point-in-time-adjusted', end_day=days[-1] if days else None)
    if len(days) <= lookback:
        return result | {'reason': '历史窗口不足'}
    if isinstance(dataset, BatchSnapshot):
        shard = next(row for row in dataset.value['shards'] if row['symbol'] == symbol)
        dataset = BatchRepository(engine).read(shard['id'])
    bars = {bar.trade_date: bar for bar in dataset.bars if bar.symbol == symbol
            and days[0] <= bar.trade_date <= days[-1] and bar.available_at <= as_of}
    result['start_day'] = days[0]
    if any(d not in bars for d in days):
        return result | {'reason': '窗口内缺少可见日线'}
    first, last = (bars[d] for d in (days[0], days[-1]))
    if history:
        adjusted = PriceAdjustments.from_bars(history.actions_by_symbol.get(symbol, ()), bars, day)
        value = close_return(adjusted.close(first, day), adjusted.close(last, day))
    else:
        value = close_return(first.close_cents, last.close_cents)
    return result | {'value': float(value)}
