import time
from uuid import uuid4

import pytest
from alembic import command
from workbench_client import AuthenticatedClient as TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from quant_workbench.config import Settings
from quant_workbench.data.contracts import SyntheticSpec
from quant_workbench.data.synthetic import generate
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.jobs.service import JobRepository, RunRequest
from quant_workbench.jobs.worker import JobManager
from quant_workbench.main import create_app
from test_foundation import migration_config


def sleeping_worker(manifest, pipe):
    time.sleep(20)


@pytest.fixture
def setup(tmp_path):
    url = f"sqlite:///{(tmp_path / 'jobs.db').as_posix()}"
    command.upgrade(migration_config(url), 'head')
    engine = create_engine(url)
    data = generate(SyntheticSpec(sessions=15, instruments=3))
    identity = DatasetRepository(engine).save(data)
    request = RunRequest(snapshot=identity, start=data.calendar[3], end=data.calendar[10],
                         universe='synthetic_custom', symbols=('SYN0002',), config={'slippage_bps':12})
    yield engine, url, request
    engine.dispose()


def wait(repository, identity):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        job = repository.get(identity)
        if job['status'] not in ('queued', 'running'):
            return job
        time.sleep(.05)
    raise AssertionError('Task did not finish')


def test_persisted_worker_range_universe_and_replay(setup):
    engine, _, request = setup
    repo = JobRepository(engine)
    key = str(uuid4())
    job = repo.submit(request, key)
    assert repo.submit(request, key)['id'] == job['id']
    manager = JobManager(engine)
    manager.start()
    try:
        finished = wait(repo, job['id'])
        assert finished['status'] == 'succeeded', finished['error']
        assert finished['result']['curve'][0]['trade_date'] == str(request.start)
        assert finished['result']['curve'][-1]['trade_date'] == str(request.end)
        assert finished['result']['config']['slippage_bps'] == 12
        assert all(order['symbol'] == 'SYN0002' and order['trade_date'] > str(request.start) for order in finished['result']['orders'])
        replay = repo.replay(job['id'], str(uuid4()))
        reproduced = wait(repo, replay['id'])
        assert reproduced['result_hash'] == finished['result_hash']
        assert reproduced['manifest_hash'] == finished['manifest_hash']
    finally:
        manager.stop()
    # A fresh repository still sees completed results, independent of manager memory.
    assert JobRepository(engine).get(job['id'])['status'] == 'succeeded'


def test_cancel_timeout_and_restart_recovery(setup):
    engine, _, request = setup
    repo = JobRepository(engine)
    cancelled = repo.submit(request, str(uuid4()))
    assert repo.cancel(cancelled['id'])['status'] == 'cancelled'
    interrupted = repo.submit(request, str(uuid4()))
    repo.transition(interrupted['id'], ('queued',), status='running')
    slow = repo.submit(request.model_copy(update={'timeout_seconds':1}), str(uuid4()))
    manager = JobManager(engine, target=sleeping_worker)
    manager.start()
    try:
        assert wait(repo, interrupted['id'])['status'] == 'interrupted'
        assert wait(repo, slow['id'])['status'] == 'timed_out'
        running = repo.submit(request, str(uuid4()))
        deadline = time.monotonic()+5
        while repo.get(running['id'])['status'] != 'running' and time.monotonic()<deadline:
            time.sleep(.05)
        assert repo.cancel(running['id'])['status'] == 'cancelled'
        assert wait(repo, running['id'])['result'] is None
        with pytest.raises(RuntimeError):
            JobManager(engine).start()
    finally:
        manager.stop()


def test_invalid_ranges_universes_and_integrity(setup):
    engine, _, request = setup
    repo = JobRepository(engine)
    with pytest.raises(ValidationError):
        RunRequest.model_validate(request.model_dump() | {'universe':'csi500'})
    with pytest.raises(ValueError):
        repo.submit(request.model_copy(update={'symbols':('UNKNOWN',)}),str(uuid4()))
    with pytest.raises(ValueError):
        repo.submit(RunRequest.model_validate(request.model_dump() | {'start':'2020-01-01'}),str(uuid4()))
    job = repo.submit(request,str(uuid4()))
    with engine.begin() as connection:
        connection.execute(text("UPDATE backtest_jobs SET manifest='{}' WHERE id=:id"), {'id':job['id']})
    with pytest.raises(ValueError):
        repo.get(job['id'])


def test_web_submission_permissions_and_frozen_config(setup):
    engine, url, request = setup
    from quant_workbench.strategies.repository import StrategyRepository, StrategyDraft
    saved = StrategyRepository(engine).save(StrategyDraft(name='我的策略'))
    request = request.model_copy(update={'strategy_id': saved['id']})
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with TestClient(app,base_url='http://localhost') as client:
        body={'request_key':str(uuid4()),'parameters':request.model_dump(mode='json')}
        assert client.post('/api/v1/backtests',json=body).status_code == 403
        token=client.get('/api/v1/session').json()['token']
        assert client.get('/api/v1/session',headers={'origin':'http://evil.example'}).status_code == 403
        headers={'origin':'http://localhost:5173','X-Workbench-Token':token}
        response=client.post('/api/v1/backtests',json=body,headers=headers)
        assert response.status_code == 202, response.text
        job=response.json()
        assert job['manifest']['request']['config']['slippage_bps'] == 12
        assert 'runtime' not in job['manifest']
        assert client.post('/api/v1/backtests',json=body,headers=headers).json()['id'] == job['id']
        body['parameters']['universe']='all_a'
        assert client.post('/api/v1/backtests',json=body,headers=headers).status_code == 422
        assert client.post(f"/api/v1/backtests/{job['id']}/cancel",json={},headers=headers).json()['status']=='cancelled'
