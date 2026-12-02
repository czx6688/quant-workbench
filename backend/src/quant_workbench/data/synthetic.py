from datetime import datetime, time, timedelta, timezone
from hashlib import sha256

from .contracts import DailyBar, Dataset, Instrument, SyntheticSpec


def generate(spec: SyntheticSpec) -> Dataset:
    """Integer arithmetic + SHA256 avoid platform-dependent PRNG/float results."""
    days = []
    day = spec.start
    while len(days) < spec.sessions:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    instruments = tuple(Instrument(symbol=f"SYN{i + 1:04d}", name=f"模拟股票 {i + 1:02d}") for i in range(spec.instruments))
    previous = {item.symbol: 1000 + index * 500 for index, item in enumerate(instruments)}
    bars = []
    for day_index, day in enumerate(days):
        for item in instruments:
            digest = sha256(f"v1:{spec.seed}:{item.symbol}:{day.isoformat()}".encode()).digest()
            old = previous[item.symbol]
            suspended = day_index > 0 and digest[0] % 37 == 0
            opening = old if suspended else max(100, old + (digest[1] % 41 - 20))
            closing = old if suspended else max(100, opening + (digest[2] % 61 - 30))
            bars.append(DailyBar(
                symbol=item.symbol, trade_date=day,
                available_at=datetime.combine(day, time(16), timezone(timedelta(hours=8))),
                open_cents=opening, close_cents=closing,
                high_cents=max(opening, closing) + (0 if suspended else digest[3] % 20),
                low_cents=min(opening, closing) - (0 if suspended else digest[4] % 20),
                volume_shares=0 if suspended else (100 + int.from_bytes(digest[5:7], "big")) * 100,
                suspended=suspended,
            ))
            previous[item.symbol] = closing
    return Dataset(spec=spec, instruments=instruments, calendar=tuple(days), bars=tuple(bars))
