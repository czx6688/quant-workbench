"""Compare long-window engine paths in fresh processes using deterministic, varying prices."""
import argparse
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace

from fastapi.encoders import jsonable_encoder
from quant_workbench.backtest.engine import run
from quant_workbench.backtest.models import BacktestConfig
from quant_workbench.data.contracts import ResearchBar
from quant_workbench.strategies.repository import SavedStrategy


class GeneratedDays:
    is_synthetic = True
    history_limit = 504

    def __init__(self, count):
        self.instruments = tuple(SimpleNamespace(symbol=f'SYN{i:04}') for i in range(count))
        days = []
        day = date(2020, 1, 2)
        while len(days) < self.history_limit + 40:
            if day.weekday() < 5:
                days.append(day)
            day += timedelta(days=1)
        self.days = days
        self.calendar = days[self.history_limit:]
        self.indices = {day: index for index, day in enumerate(days)}

    def bars(self, day):
        index = self.indices[day]
        as_of = datetime.combine(day, time(16), timezone(timedelta(hours=8)))
        for i, instrument in enumerate(self.instruments):
            price = 1000 + abs((index + i) % 74 - 37) + i % 19
            yield ResearchBar(symbol=instrument.symbol, trade_date=day, available_at=as_of,
                              open_cents=price, high_cents=price, low_cents=price,
                              close_cents=price, volume_shares=1000000)

    def warmup(self, before):
        for day in self.days:
            if day >= before:
                break
            yield from self.bars(day)

    def session(self, day):
        return {bar.symbol: bar for bar in self.bars(day)}


def peak_mib():
    if sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes
        class Counters(ctypes.Structure):
            _fields_ = [('cb', wintypes.DWORD), ('faults', wintypes.DWORD),
                        ('peak', ctypes.c_size_t), ('rest', ctypes.c_size_t * 7)]
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        kernel = ctypes.WinDLL('kernel32')
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        query = ctypes.WinDLL('psapi', use_last_error=True).GetProcessMemoryInfo
        query.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
        if not query(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.peak / 1024**2
    import resource
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024**2 if sys.platform == 'darwin' else 1024)


def measure(count, mode):
    data = GeneratedDays(count)
    strategy = SavedStrategy(dict(template='momentum', name='window-check', version=1, id='fixture',
                                  lookback=503, top=10, target_weight='.70'))
    if mode == 'reference':
        strategy = SimpleNamespace(name=strategy.name, version=strategy.version, target_weights=strategy.target_weights)
    start = perf_counter()
    result = run(data, strategy, BacktestConfig(decision_time='both', initial_cash_cents=1000000000))
    payload = json.dumps(jsonable_encoder(asdict(result)), sort_keys=True, allow_nan=False).encode()
    filled = [order for order in result.orders if order.status == 'filled']
    assert {order.side for order in filled} == {'buy', 'sell'}
    return dict(symbols=count, mode=mode, orders=len(result.orders), filled=len(filled),
                seconds=round(perf_counter()-start, 2), peak_mib=round(peak_mib(), 2),
                sha256=sha256(payload).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=('reference', 'rolling'))
    parser.add_argument('--symbols', type=int, default=500)
    args = parser.parse_args()
    if args.mode:
        print(json.dumps(measure(args.symbols, args.mode)))
    else:
        reports = []
        for count, mode in [(500, 'reference'), (500, 'rolling'), (5000, 'rolling')]:
            command = [sys.executable, str(Path(__file__).resolve()), '--symbols', str(count), '--mode', mode]
            report = json.loads(subprocess.check_output(command))
            reports.append(report)
            print(json.dumps(report), flush=True)
        assert reports[0]['sha256'] == reports[1]['sha256'], 'Backtest results differ'
