"""Persist financial versions by content and enforce snapshot matching."""

import json
from datetime import datetime, timezone
from hashlib import sha256

from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.exc import IntegrityError

from quant_workbench.data.financial_data import MAX_OBSERVATIONS, FinancialData, FinancialObservation, FinancialView
from quant_workbench.infrastructure.datasets import DatasetRepository

table = Table(
    'financial_data_versions', MetaData(),
    Column('id', String(64), primary_key=True), Column('snapshot', String(64), nullable=False),
    Column('created_at', String(40), nullable=False), Column('payload', Text, nullable=False),
    Column('summary', Text, nullable=False),
)


def encode(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def canonical_payload(data: FinancialData) -> str:
    observations = []
    for report in data.observations:
        observations.append({
            'symbol': report.symbol, 'period_end': str(report.period_end),
            'available_at': report.available_at.astimezone(timezone.utc).isoformat(),
            'published_at': (report.published_at or report.available_at).astimezone(timezone.utc).isoformat(),
            'values': {key: format(value.normalize() if value else 0, 'f') for key, value in report.values.items()},
        })
    observations.sort(key=lambda row: (row['symbol'], row['period_end'], row['available_at'], tuple(sorted(row['values']))))
    payload = {'snapshot': data.snapshot, 'source': data.source, 'observations': observations}
    if data.merged_from:
        payload['merged_from'] = data.merged_from
    return encode(payload)


class FinancialRepository:
    def __init__(self, engine):
        self.engine = engine

    def save(self, snapshot: str, source: str, observations: list[FinancialObservation], *, merged_from=()) -> dict:
        data = FinancialData(snapshot=snapshot, source=source.strip(), observations=tuple(observations), merged_from=merged_from)
        dataset, _ = DatasetRepository(self.engine).get(snapshot)
        symbols = {report.symbol for report in data.observations}
        unknown = symbols - {instrument.symbol for instrument in dataset.instruments}
        if unknown:
            raise ValueError('财务数据含有快照外证券：' + '、'.join(sorted(unknown)[:5]))
        payload = canonical_payload(data)
        identity = sha256(payload.encode('utf-8')).hexdigest()
        created_at = datetime.now(timezone.utc).isoformat()
        start = min(report.period_end for report in data.observations)
        end = max(report.period_end for report in data.observations)
        summary = {
            'id': identity, 'snapshot': snapshot, 'created_at': created_at, 'source': data.source,
            'rows': len(data.observations), 'metrics': sorted({
                metric for report in data.observations for metric in report.values
            }), 'symbol_count': len(symbols), 'start': str(start), 'end': str(end),
        }
        if data.merged_from:
            summary['merged_from'] = list(data.merged_from)
        try:
            with self.engine.begin() as connection:
                connection.execute(table.insert().values(
                    id=identity, snapshot=snapshot, created_at=created_at, payload=payload, summary=encode(summary),
                ))
        except IntegrityError:
            row = self._read(identity, snapshot)
            return json.loads(row['summary'])
        return summary

    def list(self, snapshot: str, offset: int = 0, limit: int = 20) -> list[dict]:
        DatasetRepository(self.engine).get(snapshot)
        with self.engine.connect() as connection:
            summaries = connection.execute(
                select(table.c.summary).where(table.c.snapshot == snapshot)
                .order_by(table.c.created_at.desc(), table.c.id).offset(offset).limit(limit)
            ).scalars().all()
        return [json.loads(summary) for summary in summaries]

    def _read(self, identity: str, snapshot: str):
        with self.engine.connect() as connection:
            row = connection.execute(select(table).where(table.c.id == identity)).mappings().one_or_none()
        if row is None:
            raise KeyError(identity)
        if row['snapshot'] != snapshot:
            raise ValueError('财务资料版本与所选行情快照不匹配')
        if sha256(row['payload'].encode('utf-8')).hexdigest() != identity:
            raise ValueError('财务资料版本的内容校验失败')
        return row

    def data(self, identity: str, snapshot: str) -> FinancialData:
        row = self._read(identity, snapshot)
        data = FinancialData.model_validate_json(row['payload'])
        if data.snapshot != snapshot:
            raise ValueError('财务资料版本的内容校验失败')
        return data

    def load(self, identity: str, snapshot: str) -> FinancialView:
        return FinancialView(self.data(identity, snapshot))

    def merge(self, snapshot: str, identities: tuple[str, ...], source: str) -> dict:
        identities = tuple(sorted(set(identities)))
        if not 2 <= len(identities) <= 10:
            raise ValueError('请选择 2 至 10 个不同的财务版本')
        grouped = {}
        seen = {}
        for identity in identities:
            for report in self.data(identity, snapshot).observations:
                key = report.symbol, report.period_end, report.available_at
                values = grouped.setdefault((*key, report.published_at), {})
                for metric, value in report.values.items():
                    field_key = (*key, metric)
                    observation = report.published_at, value
                    if field_key in seen and seen[field_key] != observation:
                        raise ValueError(f'{report.symbol} {report.period_end} {metric} 同一可用时间存在冲突')
                    seen[field_key] = observation
                    values[metric] = value
                if len(grouped) > MAX_OBSERVATIONS:
                    raise ValueError(f'合并后最多保存 {MAX_OBSERVATIONS} 条观测')
        observations = [
            FinancialObservation(symbol=symbol, period_end=period, available_at=available_at,
                                 published_at=published_at, values=values)
            for (symbol, period, available_at, published_at), values in grouped.items()
        ]
        return self.save(snapshot, source, observations, merged_from=identities)
