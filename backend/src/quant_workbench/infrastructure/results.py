"""Immutable, bounded result chunks. Only a completed job publishes their index."""
import hashlib
import json
from dataclasses import asdict

from fastapi.encoders import jsonable_encoder
from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.exc import IntegrityError

chunks = Table('result_chunks', MetaData(), Column('id', String(64), primary_key=True),
               Column('payload', Text, nullable=False))
CHUNK_SIZE = 1000


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


class ResultWriter:
    def __init__(self, engine):
        self.engine = engine
        self.pages = {'orders': [], 'curve': [], 'holdings': {}}
        self.pending = {'orders': [], 'curve': []}
        self.counts = {'orders': 0, 'curve': 0}
        self.seen = set()
        self.filled = self.rejected = 0
        self.last = None

    def store(self, rows):
        payload = encode(rows)
        identity = digest(payload)
        if identity not in self.seen:
            with self.engine.begin() as conn:
                existing = conn.execute(select(chunks.c.payload).where(chunks.c.id == identity)).scalar_one_or_none()
                if existing is not None and existing != payload:
                    raise ValueError('结果分块完整性校验失败')
                if existing is None:
                    try:
                        with conn.begin_nested():
                            conn.execute(chunks.insert().values(id=identity, payload=payload))
                    except IntegrityError:
                        existing = conn.execute(select(chunks.c.payload).where(chunks.c.id == identity)).scalar_one()
                        if existing != payload:
                            raise ValueError('结果分块完整性校验失败')
            self.seen.add(identity)
        return {'id': identity, 'count': len(rows)}

    def flush(self, section):
        rows = self.pending[section]
        if rows:
            ref = self.store(rows)
            if section == 'orders':
                ref.update(first_day=rows[0]['trade_date'], last_day=rows[-1]['trade_date'])
            self.pages[section].append(ref)
            rows.clear()

    def order(self, order):
        self.pending['orders'].append(jsonable_encoder(asdict(order)))
        self.counts['orders'] += 1
        self.filled += order.status == 'filled'
        self.rejected += order.status == 'rejected'
        if len(self.pending['orders']) >= CHUNK_SIZE:
            self.flush('orders')

    def point(self, point):
        sellable = dict(point.sellable)
        pages = []
        for offset in range(0, len(point.positions), CHUNK_SIZE):
            pages.append(self.store([{'symbol': s, 'quantity': q, 'sellable': sellable.get(s, 0)}
                                     for s, q in point.positions[offset:offset + CHUNK_SIZE]]))
        self.pages['holdings'][str(point.trade_date)] = pages
        value = {k: v for k, v in asdict(point).items() if k not in ('positions', 'sellable')}
        self.last = jsonable_encoder(value) | {'position_count': len(point.positions)}
        self.pending['curve'].append(self.last)
        self.counts['curve'] += 1
        if len(self.pending['curve']) >= CHUNK_SIZE:
            self.flush('curve')

    def finish(self, result):
        self.flush('orders')
        self.flush('curve')
        value = jsonable_encoder(asdict(result))
        return value | {'storage': 'chunked-v1', 'pages': self.pages, 'curve': [], 'orders': [],
                        'summary': {'final_equity_cents': self.last['equity_cents'],
                                    'benchmark_nav': self.last['benchmark_nav'], 'excess_return': self.last['excess_return'],
                                    'curve_count': self.counts['curve'], 'order_count': self.counts['orders'],
                                    'filled': self.filled, 'rejected': self.rejected}}


def read_chunk(conn, ref):
    payload = conn.execute(select(chunks.c.payload).where(chunks.c.id == ref['id'])).scalar_one_or_none()
    if payload is None or digest(payload) != ref['id']:
        raise ValueError('结果分块完整性校验失败')
    rows = json.loads(payload)
    if len(rows) != ref['count']:
        raise ValueError('结果分块行数不匹配')
    return rows


def read_page(engine, result, section, offset, limit, day=None):
    refs = result['pages'][section]
    if section == 'holdings':
        if day is None or str(day) not in refs:
            raise ValueError('查看持仓需要指定回测区间内的交易日')
        refs = refs[str(day)]
    total = sum(ref['count'] for ref in refs)
    items = []
    start = 0
    with engine.connect() as conn:
        for ref in refs:
            end = start + ref['count']
            if start < offset + limit and end > offset:
                rows = read_chunk(conn, ref)
                items.extend(rows[max(0, offset-start):min(len(rows), offset+limit-start)])
            start = end
            if start >= offset + limit:
                break
    if section == 'orders':
        items = [row | {'row_index': offset+i} for i, row in enumerate(items)]
    return items, total


def read_daily(engine, result, offset, limit):
    chunked = result.get('storage') == 'chunked-v1'
    if chunked:
        points, total = read_page(engine, result, 'curve', offset, limit)
    else:
        points, total = result['curve'][offset:offset + limit], len(result['curve'])
    if not points:
        return [], total

    held = {}
    fills = {point['trade_date']: set() for point in points}

    def collect(orders):
        for order in orders:
            day = order['trade_date']
            if order['status'] == 'filled' and day in fills:
                fills[day].add(order['symbol'])

    if chunked:
        first, last = points[0]['trade_date'], points[-1]['trade_date']
        with engine.connect() as connection:
            for day in fills:
                held[day] = [row['symbol'] for ref in result['pages']['holdings'][day] for row in read_chunk(connection, ref)]
            for ref in result['pages']['orders']:
                if ref.get('first_day', first) > last:
                    break
                if ref.get('last_day', last) < first:
                    continue
                orders = read_chunk(connection, ref)
                collect(orders)
                if orders[-1]['trade_date'] > last:
                    break
    else:
        held = {point['trade_date']: [symbol for symbol, _ in point['positions']] for point in points}
        collect(result['orders'])

    columns = ('trade_date', 'cash_cents', 'market_value_cents', 'equity_cents', 'receivables_cents', 'benchmark_nav')
    return [({key: point[key] for key in columns if key in point}
             | {'held_symbols': held[point['trade_date']], 'filled_symbols': sorted(fills[point['trade_date']])})
            for point in points], total
