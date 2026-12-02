"""Content-addressed persistence and raw snapshot validation for historical metadata."""
import json
from bisect import bisect_left
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256

from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.exc import IntegrityError

from quant_workbench.data.market_history import MarketHistory, MarketHistoryView
from .batches import BatchRepository, BatchSnapshot
from .datasets import DatasetRepository, SnapshotCorruptError

table = Table('market_history_versions', MetaData(),
              Column('id', String(64), primary_key=True),
              Column('snapshot', String(64), nullable=False),
              Column('created_at', String(40), nullable=False),
              Column('payload', Text, nullable=False))


def canonical_payload(history: MarketHistory) -> str:
    value = history.model_dump(mode='json')
    for universe in value['universes']:
        for change in universe['changes']:
            change['members'].sort()
        universe['changes'].sort(key=lambda change: change['effective_date'])
    value['universes'].sort(key=lambda universe: universe['key'])
    value['actions'].sort(key=lambda action: (action['ex_date'], action['symbol']))
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def validate_action_bars(history, dataset, engine):
    view = MarketHistoryView(history)
    actions = view.actions_by_symbol
    if not actions:
        return
    if isinstance(dataset, BatchSnapshot):
        batches = BatchRepository(engine)
        bars_by_symbol = ((entry['symbol'], batches.read(entry['id']).bars)
                          for entry in dataset.value['shards'] if entry['symbol'] in actions)
    else:
        grouped = {symbol: [] for symbol in actions}
        for bar in dataset.bars:
            if bar.symbol in grouped:
                grouped[bar.symbol].append(bar)
        bars_by_symbol = grouped.items()
    for symbol, bars in bars_by_symbol:
        dates = [bar.trade_date for bar in bars]
        for action in actions[symbol]:
            index = bisect_left(dates, action.ex_date)
            if index == 0 or index == len(dates) or dates[index] != action.ex_date:
                raise ValueError(f'{symbol} {action.ex_date} 公司行动缺少除权日或之前的原始行情')
            reference = action.reference_price(bars[index - 1].close_cents)
            reference_cents = reference.quantize(Decimal(1), rounding=ROUND_HALF_UP)
            if not reference_cents:
                raise ValueError(f'{symbol} {action.ex_date} 除权参考价低于一个最小报价单位')
            listed_ref = getattr(bars[index], 'pre_close_cents', None)
            if listed_ref is not None and abs(reference_cents - listed_ref) > 1:
                raise ValueError(f'{symbol} {action.ex_date} 公司行动与日线参考前收不符')


class MarketHistoryRepository:
    def __init__(self, engine):
        self.engine = engine

    def save(self, history: MarketHistory) -> dict:
        dataset, _ = DatasetRepository(self.engine).get(history.snapshot)
        history.verify_snapshot(dataset)
        validate_action_bars(history, dataset, self.engine)
        payload = canonical_payload(history)
        identity = sha256(payload.encode('utf-8')).hexdigest()
        created_at = datetime.now(timezone.utc).isoformat()
        try:
            with self.engine.begin() as connection:
                connection.execute(table.insert().values(id=identity, snapshot=history.snapshot,
                                                          created_at=created_at, payload=payload))
        except IntegrityError:
            saved, created_at = self.get(identity)
            if canonical_payload(saved) != payload:
                raise SnapshotCorruptError(identity)
        return self.summary(identity, history, created_at, dataset.is_synthetic)

    def get(self, identity: str) -> tuple[MarketHistory, str]:
        with self.engine.connect() as connection:
            row = connection.execute(select(table).where(table.c.id == identity)).mappings().one_or_none()
        if row is None:
            raise KeyError(identity)
        if sha256(row['payload'].encode('utf-8')).hexdigest() != identity:
            raise SnapshotCorruptError(identity)
        history = MarketHistory.model_validate_json(row['payload'])
        if history.snapshot != row['snapshot']:
            raise SnapshotCorruptError(identity)
        return history, row['created_at']

    def describe(self, identity: str) -> dict:
        history, created_at = self.get(identity)
        dataset, _ = DatasetRepository(self.engine).get(history.snapshot)
        return self.summary(identity, history, created_at, dataset.is_synthetic)

    def list(self, snapshot: str, offset: int, limit: int) -> list[dict]:
        dataset, _ = DatasetRepository(self.engine).get(snapshot)
        with self.engine.connect() as connection:
            identities = connection.execute(select(table.c.id).where(table.c.snapshot == snapshot)
                .order_by(table.c.created_at.desc(), table.c.id).offset(offset).limit(limit)).scalars().all()
        summaries = []
        for identity in identities:
            history, created_at = self.get(identity)
            summaries.append(self.summary(identity, history, created_at, dataset.is_synthetic))
        return summaries

    def for_snapshot(self, identity: str, snapshot: str) -> MarketHistoryView:
        history, _ = self.get(identity)
        if history.snapshot != snapshot:
            raise ValueError('历史资料版本与所选行情快照不匹配')
        return MarketHistoryView(history)

    @staticmethod
    def summary(identity: str, history: MarketHistory, created_at: str, is_synthetic: bool) -> dict:
        return {'id': identity, 'created_at': created_at, 'snapshot': history.snapshot, 'name': history.name,
                'source': history.source, 'coverage_start': history.coverage_start, 'coverage_end': history.coverage_end,
                'universes': [{'key': u.key, 'name': u.name, 'changes': len(u.changes)} for u in history.universes],
                'actions': len(history.actions), 'is_synthetic': is_synthetic}
