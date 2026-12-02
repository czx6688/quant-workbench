"""Point-in-time cross section, scores, and separately calculated research labels."""
from datetime import date
from statistics import correlation
from typing import Annotated, Literal

from pydantic import Field, model_validator

from quant_workbench.code_runner.interpreter import OperationBudget
from quant_workbench.data.contracts import Contract
from quant_workbench.data.market_history import PriceAdjustments, UniverseKey
from quant_workbench.factors.momentum import close_return, observation_position, observation_time
from quant_workbench.factors.repository import FactorRepository
from quant_workbench.factors.scoring import (
    MAX_COMPONENTS, Component, Identity, MissingPolicy, average_ranks, calculate, compile_programs, directed_ranks, program_definitions,
    score_cross_section, visible_tail,
)
from quant_workbench.infrastructure.batches import BatchRepository, BatchSnapshot
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository

Symbol = Annotated[str, Field(min_length=1, max_length=20)]


class ResearchRequest(Contract):
    snapshot: Identity
    day: date
    session: Literal['open', 'close']
    symbols: tuple[Symbol, ...] | None = Field(default=None, min_length=1, max_length=6000)
    factors: tuple[Component, ...] = Field(min_length=1, max_length=MAX_COMPONENTS)
    missing: MissingPolicy = 'exclude'
    forward_horizon: int | None = Field(default=None, ge=1, le=252)
    market_history_id: Identity | None = None
    financial_version_id: Identity | None = None
    historical_universe: UniverseKey | None = None

    @model_validator(mode='after')
    def validate_universe(self):
        if self.historical_universe and (not self.market_history_id or self.symbols is not None):
            raise ValueError('按历史成分研究须选择历史资料版本，并清除自选证券')
        return self


def paired_correlation(left, right):
    if len(left) < 2 or len(set(left)) < 2 or len(set(right)) < 2:
        return None
    return max(-1.0, min(1.0, correlation(left, right)))


def evaluate(scores, labels, horizon, start_day, end_day):
    symbols = sorted(scores.keys() & labels.keys())
    paired_scores = {symbol: scores[symbol] for symbol in symbols}
    paired_labels = {symbol: labels[symbol] for symbol in symbols}
    ranked_scores = average_ranks(paired_scores)
    ranked_labels = average_ranks(paired_labels)
    return {'horizon': horizon, 'start_day': start_day, 'end_day': end_day, 'paired_count': len(symbols),
            'ic': paired_correlation(list(paired_scores.values()), list(paired_labels.values())),
            'rank_ic': paired_correlation([ranked_scores[symbol] for symbol in symbols],
                                          [ranked_labels[symbol] for symbol in symbols])}


def load_programs(engine, components, symbol_count):
    if not any(component.version_id for component in components):
        return {}
    if symbol_count > 100:
        raise ValueError('含 Python 因子的研究最多选择 100 只证券')
    return compile_programs(program_definitions(FactorRepository(engine), components))


def iter_symbol_rows(engine, dataset, symbols, dates):
    """Hydrate at most one batch shard and keep only relevant dates from it."""
    if not dates:
        yield from ((symbol, {}) for symbol in symbols)
        return
    selected = set(symbols)
    if isinstance(dataset, BatchSnapshot):
        repo = BatchRepository(engine)
        first, last = str(min(dates)), str(max(dates))
        visited = set()
        for entry in dataset.value['shards']:
            if entry['symbol'] in selected and entry['start'] <= last and entry['end'] >= first:
                shard = repo.read(entry['id'])
                if len(shard.instruments) != 1 or shard.instruments[0].symbol != entry['symbol']:
                    raise ValueError('数据分片与清单证券不一致')
                visited.add(entry['symbol'])
                yield entry['symbol'], {bar.trade_date: bar for bar in shard.bars if bar.trade_date in dates}
        yield from ((symbol, {}) for symbol in symbols if symbol not in visited)
    else:
        rows = {symbol: {} for symbol in symbols}
        for bar in dataset.bars:
            if bar.symbol in selected and bar.trade_date in dates:
                rows[bar.symbol][bar.trade_date] = bar
        yield from rows.items()


def research(engine, spec):
    dataset, _ = DatasetRepository(engine).get(spec.snapshot)
    calendar = dataset.calendar
    stop = observation_position(calendar, spec.day, spec.session)
    as_of = observation_time(spec.day, spec.session)
    available = {item.symbol for item in dataset.instruments}
    symbols = sorted(set(spec.symbols) if spec.symbols is not None else available)
    history = None
    if spec.market_history_id:
        history = MarketHistoryRepository(engine).for_snapshot(spec.market_history_id, spec.snapshot)
        history.check_range(spec.day, spec.day)
        if spec.historical_universe:
            if spec.historical_universe not in history.membership:
                raise ValueError('所选历史资料版本没有该股票池')
            symbols = sorted(history.members(spec.historical_universe, spec.day, as_of))
            if not symbols:
                raise ValueError('该时点的历史股票池成分为空')
    if not set(symbols) <= available:
        raise ValueError('所选证券不在快照中')
    if spec.symbols is not None and len(spec.symbols) != len(symbols):
        raise ValueError('同一证券只能选择一次')

    financial = None
    if spec.financial_version_id:
        financial = FinancialRepository(engine).load(spec.financial_version_id, spec.snapshot)
    programs = load_programs(engine, spec.factors, len(symbols))
    budget = OperationBudget(3_000_000) if programs else None
    horizon = spec.forward_horizon
    history_size = max(int(horizon is not None), *(component.history_size for component in spec.factors))
    history_days = calendar[max(0, stop - history_size):stop]
    if history:
        history_days = tuple(day for day in history_days if day >= history.history.coverage_start)
    start_day = history_days[-1] if history_days else None
    future_position = stop - 1 + horizon if stop and horizon else len(calendar)
    future_day = calendar[future_position] if future_position < len(calendar) else None
    if history and (not start_day or (future_day and future_day > history.history.coverage_end)):
        future_day = None
    future_as_of = observation_time(future_day, 'close') if future_day else None
    dates = set(history_days)
    if future_day:
        dates.update(calendar[stop:future_position + 1] if history else (future_day,))
    measurements = [{} for _ in spec.factors]
    labels = {}
    for symbol, rows in iter_symbol_rows(engine, dataset, symbols, dates):
        visible = visible_tail(rows, history_days, as_of)
        actions = history.actions_by_symbol.get(symbol) if history else None
        adjustments = PriceAdjustments.from_bars(actions, rows, future_day or spec.day) if actions else None
        for component, values in zip(spec.factors, measurements):
            value = calculate(component, symbol, visible, programs, budget, as_of, spec.day,
                              adjustments, financial, history is not None)
            if value is not None:
                values[symbol] = value

        future = rows.get(future_day)
        if visible and future is not None and future.available_at <= future_as_of:
            first = adjustments.close(visible[-1], future_day) if adjustments else visible[-1].close_cents
            labels[symbol] = float(close_return(first, future.close_cents))

    weights, normalizations, scores = score_cross_section(spec.factors, measurements, spec.missing)
    rows = [{'symbol': symbol, 'values': [column.get(symbol) for column in measurements],
             'normalized': [column.get(symbol) for column in normalizations],
             'score': scores.get(symbol), 'forward_return': labels.get(symbol)} for symbol in symbols]

    metadata = {'market_history_id': spec.market_history_id, 'historical_universe': spec.historical_universe,
                'price_basis': 'point-in-time-adjusted'} if history else {}
    if spec.financial_version_id:
        metadata['financial_version_id'] = spec.financial_version_id
    return metadata | {'snapshot': spec.snapshot, 'as_of': as_of, 'day': spec.day, 'session': spec.session,
            'missing': spec.missing, 'requested_count': len(symbols), 'scored_count': len(scores),
            'coverage': len(scores) / len(symbols),
            'components': [component.model_dump() | {'normalized_weight': weight, 'available_count': len(values),
                                                     'coverage': len(values) / len(symbols)}
                           for component, weight, values in zip(spec.factors, weights, measurements)],
            'rows': rows, 'evaluation': evaluate(scores, labels, horizon, start_day, future_day) if horizon else None}
