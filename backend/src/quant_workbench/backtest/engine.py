from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from types import MappingProxyType
from collections import deque
from dataclasses import replace

from quant_workbench.data.contracts import Dataset
from quant_workbench.data.market_history import MarketHistoryView, PriceAdjustments, session_as_of
from quant_workbench.strategies.interfaces import Strategy, StrategyContext
from .ledger import Ledger, calculate_fees, round_cents
from .models import BacktestConfig, BacktestResult, EquityPoint, Fees, OrderResult
from .metrics import TradingMetrics, summarize
from quant_workbench.data.price_limits import price_band

ZERO_FEES = Fees(0, 0, 0)


def run(dataset: Dataset, strategy: Strategy, config: BacktestConfig, *, start=None, end=None, universe=None,
        progress=None, result_sink=None, market_history: MarketHistoryView | None = None,
        historical_universe: str | None = None, index_prices=None) -> BacktestResult:
    """The strategy receives copied, visible history without the dataset/provider."""
    symbols = tuple(sorted(universe if universe is not None else (item.symbol for item in dataset.instruments)))
    if not symbols or len(set(symbols)) != len(symbols) or not set(symbols) <= {item.symbol for item in dataset.instruments}:
        raise ValueError('Invalid universe')
    calendar = tuple(day for day in dataset.calendar if (start is None or day >= start) and (end is None or day <= end))
    if len(calendar) < 2:
        raise ValueError('At least two trading sessions are required')
    if market_history:
        market_history.check_range(calendar[0], calendar[-1])
    if historical_universe and (not market_history or historical_universe not in market_history.membership):
        raise ValueError('按历史成分回测缺少对应股票池')
    streamed = hasattr(dataset, 'session')
    if streamed:
        read_day = dataset.session
        warmup = dataset.warmup(calendar[0])
    else:
        by_day = {day: {} for day in dataset.calendar}
        for bar in dataset.bars:
            by_day[bar.trade_date][bar.symbol] = bar
        read_day = by_day.__getitem__
        warmup = (bar for bar in dataset.bars if bar.trade_date < calendar[0])
    ledger = Ledger(config.initial_cash_cents)
    trading = TradingMetrics(config.initial_cash_cents)
    default_members = set(symbols)

    def session_members(day, as_of):
        if historical_universe:
            return default_members.intersection(market_history.members(historical_universe, day, as_of))
        return default_members

    if config.benchmark == 'synthetic_equal_weight':
        if historical_universe:
            benchmark_symbols = market_history.members(historical_universe, calendar[0], session_as_of(calendar[0], 'open'))
        else:
            benchmark_symbols = symbols
    elif config.benchmark in ('cash', 'index'):
        benchmark_symbols = ()
    elif config.benchmark in {item.symbol for item in dataset.instruments}:
        benchmark_symbols = (config.benchmark,)
    else:
        raise ValueError('所选基准缺少对应行情数据')
    benchmark_units = dict.fromkeys(benchmark_symbols, Decimal(1))
    benchmark_cash = dict.fromkeys(benchmark_symbols, 0)
    benchmark_base = {}
    benchmark_last = {}
    index_base = None
    if config.benchmark == 'index':
        if not index_prices or any(day not in index_prices for day in calendar):
            raise ValueError('指数行情未覆盖回测交易日')
        index_base = index_prices[calendar[0]][0]
    adjustments = {symbol: PriceAdjustments() for symbol in default_members & market_history.actions_by_symbol.keys()} if market_history else {}

    # Earlier snapshot data is used only for warm-up; no pre-start trading.
    close_lookback = getattr(strategy, 'close_lookback', None) if streamed or adjustments else None
    history_limit = dataset.history_limit if streamed else getattr(strategy, 'history_limit', None)
    factor_observations = getattr(strategy, 'factor_observations', False)
    if factor_observations:
        observation_calendar = getattr(dataset, 'observation_calendar', dataset.calendar)
        indices = {day: index for index, day in enumerate(observation_calendar)}

    def observed_bar(bar):
        return bar.close_cents if close_lookback and bar.symbol not in adjustments else bar

    def adjusted_bar(bar, target_day):
        adjustment = adjustments.get(bar.symbol)
        if adjustment is None:
            return bar
        scale = adjustment.scale(bar.trade_date, target_day)
        if scale == 1:
            return bar
        prices = {key: max(1, round_cents(getattr(bar, key) * scale))
                  for key in ('open_cents', 'high_cents', 'low_cents', 'close_cents')}
        return bar.model_copy(update=prices)

    def adjusted_close(value, target_day):
        if isinstance(value, int):
            return value
        return value.close_cents * adjustments[value.symbol].scale(value.trade_date, target_day)

    histories = {symbol: deque(maxlen=history_limit) if history_limit else [] for symbol in symbols}
    previous_close = {}
    for bar in warmup:
        if bar.symbol in histories:
            if not market_history or bar.trade_date >= market_history.history.coverage_start:
                if bar.symbol in adjustments:
                    action = market_history.actions_by_date.get(bar.trade_date, {}).get(bar.symbol)
                    if action and bar.symbol in previous_close:
                        adjustments[bar.symbol].append(action, previous_close[bar.symbol])
                histories[bar.symbol].append(observed_bar(bar))
            previous_close[bar.symbol] = bar.close_cents
    pending = []
    orders = []
    record_order = result_sink.order if result_sink else orders.append
    curve = []
    previous_week = None
    position_limit = config.position_limit if config.position_limit is not None else config.max_total_weight

    def targets(day, session, as_of, prices, members):
        equity = ledger.cash + ledger.receivables_cents + ledger.market_value(prices)
        # The presence of an opening day's bar is only known by the execution step.
        visible_symbols = tuple(s for s in symbols if s in members and s in prices
                                and (session == 'open' or s in daily))
        raw_weights = {}
        if visible_symbols and close_lookback:
            pairs = []
            for symbol in visible_symbols:
                window = histories[symbol]
                if len(window) <= close_lookback:
                    break
                pairs.append((symbol, adjusted_close(window[-1-close_lookback], day), adjusted_close(window[-1], day)))
            raw_weights = strategy.weights_from_closes(pairs) if len(pairs) == len(visible_symbols) else {}
        elif visible_symbols:
            if factor_observations:
                stop = indices[day] + int(session == 'close')
                factor_context = {
                    'factor_window': observation_calendar[max(0, stop - history_limit):stop],
                    'factor_adjustments': MappingProxyType(adjustments),
                    'market_history_attached': market_history is not None,
                }
                history = {s: tuple(histories[s]) for s in visible_symbols}
            else:
                factor_context = {}
                history = {s: tuple(adjusted_bar(b, day) for b in histories[s] if b.available_at <= as_of)
                           for s in visible_symbols}
            context = StrategyContext(as_of, visible_symbols,
                                      MappingProxyType(history), ledger.cash, MappingProxyType(dict(ledger.positions)),
                                      equity, **factor_context)
            raw_weights = strategy.target_weights(context)
        weights = {s: Decimal(str(w)) for s, w in raw_weights.items()}
        if any(s not in visible_symbols or not w.is_finite() or w < 0 or w > config.max_position_weight for s, w in weights.items()):
            raise ValueError('Invalid strategy target weight')
        total = sum(weights.values(), Decimal(0))
        if config.position_limit is not None and total > position_limit:
            weights = {s: w * position_limit / total for s, w in weights.items()}
        elif total > position_limit:
            raise ValueError('Total target weight exceeds limit')
        result = []
        exiting = tuple(s for s in ledger.positions if s not in members and s in prices)
        for symbol in (*visible_symbols, *exiting):
            target = int(Decimal(equity) * weights.get(symbol, Decimal(0)) / prices[symbol] / config.lot_size) * config.lot_size
            delta = target - ledger.positions.get(symbol, 0)
            if delta:
                result.append((day, symbol, 'buy' if delta > 0 else 'sell', abs(delta), session))
        return sorted(result, key=lambda order: (order[2] != 'sell', order[1]))

    for index, day in enumerate(calendar):
        ledger.advance(index)
        ledger.settle_receivables(day)
        opening_as_of = session_as_of(day, 'open')
        open_members = session_members(day, opening_as_of)
        all_daily = read_day(day)
        daily = {symbol: all_daily[symbol] for symbol in symbols if symbol in all_daily}
        missing_positions = set(ledger.positions)-set(daily)
        if missing_positions:
            raise ValueError(f'{day} 持仓证券缺少行情：{", ".join(sorted(missing_positions)[:5])}；不能将缺失记录当作停牌或自动清仓，请补齐数据')
        actions_today = market_history.actions_by_date.get(day, {}) if market_history else {}
        for symbol, action in actions_today.items():
            if symbol in previous_close:
                previous = previous_close[symbol]
                if symbol in adjustments:
                    adjustments[symbol].append(action, previous)
                previous_close[symbol] = round_cents(action.reference_price(previous))
            if symbol in ledger.positions:
                trading.corporate_action(symbol, *ledger.apply_corporate_action(action))
            if symbol in benchmark_base:
                benchmark_cash[symbol] += benchmark_units[symbol] * action.cash_per_share_cents
                benchmark_units[symbol] = benchmark_units[symbol] * action.share_numerator / action.share_denominator
        if not dataset.is_synthetic:
            for symbol in ledger.positions:
                reference = getattr(daily[symbol],'pre_close_cents',None)
                if symbol not in actions_today and reference is not None and reference != previous_close.get(symbol):
                    raise ValueError(f'{symbol} {day} 参考前收盘价发生调整，持仓缺少对应公司行动记录，已停止回测')
        opening = previous_close | {symbol: bar.open_cents for symbol, bar in daily.items()}
        week = day.isocalendar()[:2]
        should_signal = config.frequency == 'daily' or week != previous_week
        if should_signal and config.decision_time in ('open', 'both') and previous_close:
            # Pre-open decisions use only prior visible closes. A new target replaces
            # unexecuted close orders, avoiding duplicate orders at the same opening.
            pending = targets(day, 'open', opening_as_of, previous_close, open_members)
        # Pending quantities were fixed at the preceding signal close, not with tomorrow's prices.
        opening_value = ledger.market_value(opening)
        for signal_date, symbol, side, quantity, signal_session in pending:
            if signal_session == 'close' and symbol in actions_today:
                record_order(OrderResult(signal_date, day, symbol, side, quantity, 'rejected', 'CORPORATE_ACTION', None, ZERO_FEES, signal_session))
                continue
            if side == 'buy' and symbol not in open_members:
                record_order(OrderResult(signal_date, day, symbol, side, quantity, 'rejected', 'OUTSIDE_HISTORICAL_UNIVERSE', None, ZERO_FEES, signal_session))
                continue
            if symbol not in daily:
                record_order(OrderResult(signal_date,day,symbol,side,quantity,'rejected','MISSING_DATA',None,ZERO_FEES,signal_session))
                continue
            bar = daily[symbol]
            reason = None
            if dataset.is_synthetic:
                lower = round_cents(Decimal(previous_close[symbol]) * (1 - config.synthetic_limit_ratio))
                upper = round_cents(Decimal(previous_close[symbol]) * (1 + config.synthetic_limit_ratio))
            else:
                if bar.limit_up_cents is not None and bar.limit_down_cents is not None:
                    up, down = bar.limit_up_cents, bar.limit_down_cents  # Legacy explicit bands remain reproducible.
                else:
                    reference = getattr(bar,'pre_close_cents',None) or previous_close.get(symbol)
                    up, down = price_band(symbol,day,reference,is_st=bool(getattr(bar,'is_st',False)),
                        listing_session=getattr(bar,'listing_session',None),no_limit=getattr(bar,'no_limit',False))
                if up is None:
                    raise ValueError(f'{symbol} {day} 没有前收盘价，至少需要一条预热行情')
                lower = down or 0
                upper = up or float('inf')
            multiplier = Decimal(1) + Decimal(config.slippage_bps) / 10000 * (1 if side == 'buy' else -1)
            price = int((bar.open_cents * multiplier).to_integral_value(rounding=ROUND_CEILING if side == 'buy' else ROUND_FLOOR))
            if bar.suspended:
                reason = 'SUSPENDED'
            elif bar.volume_shares == 0:
                reason = 'ZERO_VOLUME'
            elif not lower <= bar.open_cents <= upper:
                reason = 'OUTSIDE_SYNTHETIC_BAND' if dataset.is_synthetic else 'OUTSIDE_PRICE_BAND'
            elif side == 'buy' and bar.open_cents >= upper:
                reason = 'LIMIT_UP'
            elif side == 'sell' and bar.open_cents <= lower:
                reason = 'LIMIT_DOWN'
            elif price <= 0 or not lower <= price <= upper:
                reason = 'SLIPPAGE_OUTSIDE_BAND'
            fees = calculate_fees(price * quantity, side, config) if reason is None else ZERO_FEES
            if reason is None and side == 'buy' and ledger.cash < price * quantity + fees.total:
                reason = 'INSUFFICIENT_CASH'
            if reason is None and side == 'buy':
                equity = ledger.cash + ledger.receivables_cents + opening_value
                resulting_value = (ledger.positions.get(symbol, 0) + quantity) * opening[symbol]
                resulting_total = opening_value + quantity * opening[symbol]
                post_equity = equity - fees.total - quantity * (price - opening[symbol])
                if resulting_value > Decimal(post_equity) * config.max_position_weight or resulting_total > Decimal(post_equity) * position_limit:
                    reason = 'POSITION_LIMIT'
            if reason is None:
                reason = ledger.execute(symbol, side, quantity, price, fees)
                if reason is None:
                    opening_value += quantity * opening[symbol] * (1 if side == 'buy' else -1)
                    trading.fill(symbol, side, quantity, price, fees.total)
            record_order(OrderResult(signal_date, day, symbol, side, quantity,
                                      'rejected' if reason else 'filled', reason,
                                      None if reason else price, ZERO_FEES if reason else fees, signal_session))
        pending = []  # Day orders expire; no implicit retries or partial fills.
        close_prices = previous_close | {symbol: bar.close_cents for symbol, bar in daily.items()}
        market_value = ledger.market_value(close_prices)
        equity = ledger.cash + market_value + ledger.receivables_cents
        trading.close_day(equity)
        for s in benchmark_symbols:
            if s in all_daily:
                benchmark_base.setdefault(s, all_daily[s].open_cents)
                benchmark_last[s] = all_daily[s].close_cents
        if index_base is not None:
            benchmark_nav = index_prices[day][1] / index_base
        else:
            benchmark_nav = sum(((benchmark_last[s] * benchmark_units[s] + benchmark_cash[s]) / benchmark_base[s]
                                 if s in benchmark_base else Decimal(1)) for s in benchmark_symbols) / len(benchmark_symbols) if benchmark_symbols else Decimal(1)
        point = EquityPoint(day, ledger.cash, market_value, equity, tuple(sorted(ledger.positions.items())),
                                 tuple((symbol, ledger.sellable(symbol)) for symbol in sorted(ledger.positions)),
                                 float(benchmark_nav), float(Decimal(equity) / config.initial_cash_cents - benchmark_nav),
                                 ledger.receivables_cents)
        if result_sink:
            result_sink.point(point)
            curve.append(replace(point, positions=(), sellable=()))
        else:
            curve.append(point)
        as_of = session_as_of(day, 'close')
        for symbol in symbols:
            if symbol in daily and daily[symbol].available_at <= as_of:
                histories[symbol].append(observed_bar(daily[symbol]))
        if should_signal and index < len(calendar) - 1 and config.decision_time in ('close', 'both'):
            pending = targets(day, 'close', as_of, close_prices, session_members(day, as_of))
        previous_week = week
        previous_close = close_prices
        if progress:
            progress(index + 1, len(calendar))
    return BacktestResult(strategy.name, strategy.version, config, tuple(orders), tuple(curve), is_synthetic=dataset.is_synthetic,
                          metrics=summarize(curve, config.initial_cash_cents) | trading.summary())
