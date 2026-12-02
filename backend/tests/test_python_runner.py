from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from quant_workbench.api.python_preview import router
from quant_workbench.code_runner import preview
from quant_workbench.code_runner.interpreter import OperationBudget, Program, RunnerError


MOMENTUM = """def factor(closes, params):
    if len(closes) <= params['lookback']:
        return None
    start = closes[-1 - params['lookback']]
    return closes[-1] / start - 1
"""
STRATEGY = """def strategy(closes, params):
    available = [symbol for symbol in closes if len(closes[symbol]) > params['lookback']]
    return {symbol: params['target_weight'] / len(available) for symbol in available}
"""


def test_preview_interpreter_checks_prices_results_and_shared_budget():
    factor = Program(MOMENTUM, 'factor')
    assert factor.execute([100, 125], {'lookback': 1}) == .25
    assert factor.execute([100], {'lookback': 1}) is None
    with pytest.raises(RunnerError, match='大于零'):
        factor.execute([0, 100], {'lookback': 1})
    budget = OperationBudget(100)
    assert factor.execute([100, 125], {'lookback': 1}, budget=budget) == .25
    assert budget.steps < 100
    budget.steps = 0
    with pytest.raises(RunnerError, match='操作预算'):
        factor.execute([100, 125], {'lookback': 1}, budget=budget)
    assert Program(STRATEGY, 'strategy').execute(
        {'SYN0001': [8, 9], 'SYN0002': [7]}, {'lookback': 1, 'target_weight': .5},
    ) == {'SYN0001': .5}
    with pytest.raises(RunnerError, match='股票池'):
        Program("def strategy(closes, params):\n    return {'other': .8}", 'strategy').execute({}, {})


@pytest.mark.parametrize('statement', [
    'import os',
    'return closes.__class__',
    'return open("file")',
    'return [0] * 10000000',
    'return range(6001)',
    'return 2 ** 10000000',
])
def test_unsupported_side_effects_and_resource_growth_are_rejected(statement):
    with pytest.raises(RunnerError):
        Program(f'def factor(closes, params):\n    {statement}\n    return None', 'factor').execute([1], {})


def test_per_call_budget_bounds_nested_comprehensions():
    code = "def factor(closes, params):\n    return sum([sum([1 for i in range(6000)]) for j in range(6000)])"
    with pytest.raises(RunnerError, match='操作预算'):
        Program(code, 'factor').execute([1], {})


@pytest.mark.skipif(sys.platform not in ('win32', 'linux'), reason='preview quotas require Windows or Linux')
def test_real_preview_worker_respects_local_session_and_body_limit():
    app = FastAPI()
    app.state.local_token = 'test-only'
    app.include_router(router)
    client = TestClient(app, base_url='http://127.0.0.1')
    payload = {'kind': 'factor', 'code': MOMENTUM, 'closes': [100, 125], 'parameters': {'lookback': 1}}
    headers = {'Origin': 'http://127.0.0.1:5173', 'X-Workbench-Token': 'test-only'}
    assert client.post('/api/v1/python/preview', json=payload).status_code == 403
    response = client.post('/api/v1/python/preview', json=payload, headers=headers)
    assert response.status_code == 200
    assert response.json() == {'runner': 'python_subset_v1', 'value': .25}
    invalid = client.post('/api/v1/python/preview', json=payload | {'closes': [True]}, headers=headers)
    assert invalid.status_code == 422
    assert client.post('/api/v1/python/preview', content=b'x' * (preview.MAX_INPUT_BYTES + 1),
                       headers=headers).status_code == 413


def test_preview_timeout_recovers_capacity(monkeypatch):
    payload = {'kind': 'factor', 'code': MOMENTUM, 'closes': [100, 125], 'parameters': {'lookback': 1}}
    launched = []

    def timeout(args, **kwargs):
        launched.append(args)
        assert Path(args[-1]).is_absolute()
        assert kwargs['timeout'] == preview.WALL_TIMEOUT_SECONDS
        assert set(kwargs['env']) <= {'SystemRoot'}
        raise subprocess.TimeoutExpired(args, kwargs['timeout'])

    monkeypatch.setattr(preview.subprocess, 'run', timeout)
    for _ in range(3):
        with pytest.raises(RunnerError, match='超时'):
            preview.run_preview(payload)
    assert len(launched) == 3
