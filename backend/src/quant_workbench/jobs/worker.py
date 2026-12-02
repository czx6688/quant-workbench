import multiprocessing
import threading
import time
import tempfile
from pathlib import Path
from contextlib import ExitStack
from dataclasses import asdict

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update, create_engine
from sqlalchemy.exc import SQLAlchemyError

from quant_workbench.backtest.engine import run
from quant_workbench.data.contracts import Dataset, parse_dataset
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.infrastructure.market_history import MarketHistoryRepository
from quant_workbench.strategies.builtin import EqualWeight, Momentum
from quant_workbench.strategies.repository import SavedStrategy
from .service import JobRepository, RunRequest, digest, encode, now, runtime, table


def calculate(manifest, pipe, database_url=None, cache_directory=None):
    resources = ExitStack()
    try:
        if manifest['runtime'] != runtime():
            raise ValueError('运行环境或代码变化')
        request = RunRequest.model_validate(manifest['request'])
        result_sink = None
        history = None
        financial = None
        streamed = manifest['data'].get('schema_version') == 'local-batch-v1'
        if streamed or request.market_history_id or request.financial_version_id:
            engine = create_engine(database_url)
            resources.callback(engine.dispose)
        if request.market_history_id:
            history = MarketHistoryRepository(engine).for_snapshot(request.market_history_id, request.snapshot)
        if request.financial_version_id:
            financial = FinancialRepository(engine).load(request.financial_version_id, request.snapshot)
        if manifest.get('strategy_definition'):
            strategy = SavedStrategy(manifest['strategy_definition'], factor_programs=manifest.get('factor_programs'),
                                     financial=financial)
        else:
            strategy = EqualWeight() if request.strategy == 'equal_weight' else Momentum(request.lookback, request.top)
        if streamed:
            from quant_workbench.infrastructure.batches import BatchRepository
            from quant_workbench.data.day_source import BatchDaySource
            from quant_workbench.infrastructure.results import ResultWriter
            result_sink = ResultWriter(engine)
            if cache_directory is None:
                cache_directory = resources.enter_context(tempfile.TemporaryDirectory(prefix='qw-stream-'))
            history_limit = getattr(strategy, 'history_limit', None) or (getattr(strategy, 'close_lookback', None) or 0) + 1
            source_symbols = set(manifest['symbols'])
            if request.config.benchmark not in ('cash','synthetic_equal_weight','index'):
                source_symbols.add(request.config.benchmark)
            data = resources.enter_context(BatchDaySource(BatchRepository(engine),manifest['data'],request.start,request.end,
                source_symbols,history_limit,Path(cache_directory)/'daily.db',
                progress=lambda completed,total:pipe.send(('progress',int(completed/total*20))),
                use_snapshot_calendar=True))
            progress=lambda completed,total:pipe.send(('progress',20+int(completed/total*80)))
        else:
            data = parse_dataset(manifest['data'])
            progress=lambda completed,total:pipe.send(('progress',int(completed/total*100)))
        result = run(data, strategy, request.config, start=request.start, end=request.end, universe=manifest['symbols'],
                     progress=progress, result_sink=result_sink, market_history=history,
                     historical_universe=request.historical_universe,
                     index_prices=request.benchmark_index.prices if request.benchmark_index else None)
        pipe.send(('result', result_sink.finish(result) if result_sink else jsonable_encoder(asdict(result))))
    except ValueError as error:
        pipe.send(('error', '回测失败：' + str(error)[:500]))
    except Exception as error:
        pipe.send(('error', '回测失败：' + type(error).__name__ + '；请检查参数和版本兼容性'))
    finally:
        resources.close()
        pipe.close()


class JobManager:
    """One API process, one coordinator, one isolated calculation process at a time."""
    def __init__(self, engine, target=calculate):
        self.repository = JobRepository(engine)
        self.engine = engine
        self.target = target
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.loop, daemon=True)

    def start(self):
        from .lock import CoordinatorLock
        self.lock = CoordinatorLock(self.engine.url.render_as_string(hide_password=False))
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=10)
        if not self.thread.is_alive():
            self.lock.close()

    def loop(self):
        recovered = False
        while not self.stop_event.is_set():
            try:
                if not recovered:
                    with self.engine.begin() as conn:
                        conn.execute(update(table).where(table.c.status == 'running').values(status='interrupted', error='服务重启，任务已中断', updated_at=now()))
                    recovered = True
                with self.engine.connect() as conn:
                    identity = conn.execute(select(table.c.id).where(table.c.status == 'queued').order_by(table.c.created_at).limit(1)).scalar()
                if identity and self.repository.transition(identity, ('queued',), status='running'):
                    self.process(identity)
                else:
                    self.stop_event.wait(.25)
            except SQLAlchemyError:
                self.stop_event.wait(.5)  # Unmigrated DB stays unready; coordinator retries.

    def process(self, identity):
        process = None
        workspace = None
        receiver = sender = None
        try:
            job = self.repository.get(identity)
            context = multiprocessing.get_context('spawn')
            receiver, sender = context.Pipe(duplex=False)
            if self.target is calculate:
                workspace = tempfile.TemporaryDirectory(prefix='qw-stream-')
                args = (job['manifest'], sender, self.engine.url.render_as_string(hide_password=False), workspace.name)
            else:
                args = (job['manifest'], sender)
            process = context.Process(target=self.target, args=args, daemon=True)
            process.start()
            sender.close()
            timeout = job['manifest']['request'].get('timeout_seconds')
            python_timeout = job['manifest'].get('python_timeout_seconds')
            if python_timeout:
                timeout = min(timeout or python_timeout, python_timeout)
            deadline = time.monotonic() + timeout if timeout else float('inf')
            while True:
                if self.stop_event.is_set():
                    self.repository.transition(identity, ('running',), status='interrupted', error='服务停止')
                    break
                if self.repository.status(identity) != 'running':
                    break
                if time.monotonic() > deadline:
                    self.repository.transition(identity, ('running',), status='timed_out', error='运行超时')
                    break
                if receiver.poll(.1):
                    kind, value = receiver.recv()
                    if kind == 'progress':
                        self.repository.transition(identity, ('running',), progress=value)
                    elif kind == 'result':
                        payload = encode(value)
                        self.repository.transition(identity, ('running',), status='succeeded', progress=100,
                                                   result=payload, result_hash=digest(payload))
                        break
                    else:
                        self.repository.transition(identity, ('running',), status='failed', error=value)
                        break
                elif not process.is_alive():
                    raise RuntimeError('Worker exited without result')
        except Exception as error:
            self.repository.transition(identity, ('running',), status='failed', error='工作进程失败：' + type(error).__name__)
        finally:
            if process is not None and process.pid is not None:
                if process.is_alive():
                    process.terminate()
                process.join(timeout=5)
                process.close()
            if workspace is not None:
                workspace.cleanup()
            if receiver is not None:
                receiver.close()
            if sender is not None:
                sender.close()
