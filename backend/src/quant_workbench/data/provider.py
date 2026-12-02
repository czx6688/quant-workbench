from datetime import datetime
from typing import Protocol

from .contracts import DailyBar, Dataset, Instrument


class MarketDataProvider(Protocol):
    def capabilities(self) -> tuple[str, ...]: ...
    def test_connection(self) -> bool: ...
    def instruments(self) -> tuple[Instrument, ...]: ...
    def history(self, symbol: str, as_of: datetime) -> tuple[DailyBar, ...]: ...


class SyntheticProvider:
    """Snapshot-bound adapter, never makes network requests."""
    def __init__(self, dataset: Dataset):
        self._dataset = dataset

    def capabilities(self) -> tuple[str, ...]:
        return ("synthetic_instruments", "synthetic_daily_history")

    def test_connection(self) -> bool:
        return True

    def instruments(self) -> tuple[Instrument, ...]:
        return self._dataset.instruments

    def history(self, symbol: str, as_of: datetime) -> tuple[DailyBar, ...]:
        if as_of.utcoffset() is None:
            raise ValueError("as_of must include a timezone")
        if symbol not in {item.symbol for item in self._dataset.instruments}:
            raise KeyError(symbol)
        return tuple(bar for bar in self._dataset.bars if bar.symbol == symbol and bar.available_at <= as_of)
