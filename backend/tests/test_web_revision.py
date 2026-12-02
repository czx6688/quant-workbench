from decimal import Decimal
from uuid import uuid4

import pytest

from quant_workbench.backtest.engine import run
from quant_workbench.backtest.ledger import calculate_fees
from quant_workbench.jobs.service import JobRepository
from quant_workbench.strategies.repository import StrategyDraft, StrategyRepository
from test_backtest import Scripted, fixture_data, free_config
from test_jobs import setup


def test_unified_fee_both_sides():
    config = free_config(fee_rate=Decimal('.001'))
    assert calculate_fees(123456, 'buy', config).total == 123
    assert calculate_fees(123456, 'sell', config).total == 123


@pytest.mark.parametrize('mode', ['open', 'both'])
def test_open_visible_history_and_both_decisions(mode):
    strategy = Scripted([{'SYN0001': Decimal('.5')}] * 10)
    result = run(fixture_data(), strategy, free_config(decision_time=mode, benchmark='cash'))
    for context in strategy.contexts:
        assert all(b.available_at <= context.as_of for rows in context.history.values() for b in rows)
        if context.as_of.hour == 9:
            assert all(b.trade_date < context.as_of.date() for rows in context.history.values() for b in rows)
    assert {c.as_of.hour for c in strategy.contexts} == ({9,16} if mode == 'both' else {9})
    assert all(p.benchmark_nav == 1 for p in result.curve)
    assert result.curve[-1].excess_return == pytest.approx(result.curve[-1].equity_cents/100000-1)


def test_benchmark_and_single_cap():
    strategy = Scripted([{'SYN0001': Decimal('.9')}] * 2)
    result = run(fixture_data(), strategy, free_config(position_limit=Decimal('.5')))
    assert result.curve[-1].benchmark_nav == pytest.approx(1.3)
    assert result.orders[0].quantity == 50


def test_saved_version_frozen_in_manifest(setup):
    engine, _, request = setup
    repo = StrategyRepository(engine)
    original = repo.save(StrategyDraft(name='用户策略', template='momentum', lookback=3, top=1))
    job = JobRepository(engine).submit(request.model_copy(update={'strategy_id':original['id']}),str(uuid4()))
    changed = repo.save(StrategyDraft(name='修改后的策略', parent=original['id'], target_weight=Decimal('.5')))
    assert changed['version'] == 2
    assert job['manifest']['strategy_definition']['name'] == '用户策略'
    assert repo.get(original['id'])['lookback'] == 3
    assert request.timeout_seconds is None
