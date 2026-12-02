from dataclasses import dataclass
from decimal import Decimal

from .interfaces import StrategyContext


@dataclass(frozen=True)
class EqualWeight:
    name = "equal_weight"
    version = "1"

    def target_weights(self, context: StrategyContext):
        # A tiny downward rounding prevents total weights exceeding one.
        weight = (Decimal('0.95') / len(context.symbols)).quantize(Decimal('0.00000001'), rounding='ROUND_DOWN')
        return {symbol: weight for symbol in context.symbols}


@dataclass(frozen=True)
class Momentum:
    lookback: int = 5
    top: int = 2
    name = "momentum"
    version = "1"

    def __post_init__(self):
        if not 1 <= self.lookback <= 503 or not 1 <= self.top <= 20:
            raise ValueError("lookback must be 1..503 and top must be 1..20")

    @property
    def close_lookback(self):
        return self.lookback

    def target_weights(self, context: StrategyContext):
        pairs = []
        for symbol in context.symbols:
            bars = context.history[symbol]
            if len(bars) <= self.lookback:
                return {}
            pairs.append((symbol, bars[-1-self.lookback].close_cents, bars[-1].close_cents))
        return self.weights_from_closes(pairs)

    def weights_from_closes(self, pairs):
        ranked = [(Decimal(current) / past - 1, symbol) for symbol, past, current in pairs]
        chosen = sorted(ranked, key=lambda item: (-item[0], item[1]))[:self.top]
        weight = (Decimal('0.95') / len(chosen)).quantize(Decimal('0.00000001'), rounding='ROUND_DOWN')
        return {symbol: weight for _, symbol in chosen}
