"""Bounded-memory ingestion: each upload is one shard; batch stores references only."""
import json
from datetime import date, datetime, timezone
from hashlib import sha256
from collections import defaultdict

from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.exc import IntegrityError

from quant_workbench.data.contracts import LocalInstrument, LocalSpec, ResearchDataset, parse_dataset
from .datasets import canonical_payload, SnapshotCorruptError, table as snapshots

shards = Table('data_shards',MetaData(),Column('id',String(64),primary_key=True),Column('payload',Text,nullable=False),Column('summary',Text,nullable=False))


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


class BatchSnapshot:
    is_synthetic = False
    schema_version = 'local-batch-v1'

    def __init__(self, value):
        self.value = value
        self.calendar = tuple(date.fromisoformat(d) for d in value['calendar'])
        names = {entry['symbol']: entry['name'] for entry in value['shards'] if entry.get('name')}
        self.instruments = tuple(LocalInstrument(symbol=s,name=names.get(s, s),exchange=s.split('.')[0]) for s in value['symbols'])

    def model_dump(self, **kwargs):
        return self.value


class BatchRepository:
    def __init__(self,engine):
        self.engine = engine

    def upload_file(self, dataset):
        if len(dataset.instruments) == 1:
            return self.upload(dataset)
        grouped = defaultdict(list)
        for bar in dataset.bars:
            grouped[bar.symbol].append(bar)
        identities = []
        for instrument in dataset.instruments:
            bars = tuple(grouped[instrument.symbol])
            days = tuple(bar.trade_date for bar in bars)
            shard = ResearchDataset(
                instruments=(instrument,), calendar=days, bars=bars,
                spec=LocalSpec(start=days[0], sessions=len(days), instruments=1),
            )
            identities.append(self.upload(shard)['id'])
        value = {'kind': 'csv-file-v1', 'shards': identities, 'rows': len(dataset.bars)}
        payload = encode(value)
        identity = sha256(payload.encode('utf-8')).hexdigest()
        try:
            with self.engine.begin() as connection:
                connection.execute(shards.insert().values(id=identity, payload=payload, summary=payload))
        except IntegrityError:
            if self.summary(identity) != value:
                raise SnapshotCorruptError(identity)
        return {'id': identity, 'rows': len(dataset.bars), 'instruments': len(dataset.instruments)}

    def upload(self,dataset):
        if len(dataset.instruments)!=1:
            raise ValueError('批量导入每个 CSV 请只放一只股票；可按证券拆分文件')
        payload=canonical_payload(dataset)
        identity=sha256(payload.encode('utf-8')).hexdigest()
        summary={'id':identity,'symbol':dataset.instruments[0].symbol,'start':str(dataset.calendar[0]),'end':str(dataset.calendar[-1]),
                 'rows':len(dataset.bars),'calendar':[str(d) for d in dataset.calendar],
                 'suspended_rows':sum(b.suspended for b in dataset.bars),
                 'unknown_st_rows':sum(b.is_st is None for b in dataset.bars),
                 'unknown_listing_rows':sum(b.listing_session is None for b in dataset.bars)}
        if dataset.instruments[0].name != dataset.instruments[0].symbol:
            summary['name'] = dataset.instruments[0].name
        try:
            with self.engine.begin() as conn:
                conn.execute(shards.insert().values(id=identity,payload=payload,summary=encode(summary)))
        except IntegrityError:
            if canonical_payload(self.read(identity))!=payload:
                raise SnapshotCorruptError(identity)
        return {k:v for k,v in summary.items() if k!='calendar'}

    def read(self,identity):
        with self.engine.connect() as conn:
            payload=conn.execute(select(shards.c.payload).where(shards.c.id==identity)).scalar_one_or_none()
        if payload is None:
            raise ValueError('数据分片不存在，请重新上传失败的文件')
        if sha256(payload.encode('utf-8')).hexdigest()!=identity:
            raise SnapshotCorruptError(identity)
        return parse_dataset(payload)

    def summary(self,identity):
        with self.engine.connect() as conn:
            payload=conn.execute(select(shards.c.summary).where(shards.c.id==identity)).scalar_one_or_none()
        if payload is None:
            raise ValueError('文件尚未上传完成，不能汇总')
        return json.loads(payload)

    def finalize(self,identities):
        references = set()
        for identity in sorted(set(identities)):
            info=self.summary(identity)
            if info.get('kind') == 'csv-file-v1':
                if sha256(encode(info).encode('utf-8')).hexdigest() != identity:
                    raise SnapshotCorruptError(identity)
                references.update(info['shards'])
            else:
                references.add(identity)
        groups={}
        for identity in sorted(references):
            info = self.summary(identity)
            if 'symbol' not in info:
                raise SnapshotCorruptError(identity)
            groups.setdefault(info['symbol'],[]).append(identity)
        if not groups or len(groups)>6000:
            raise ValueError('批次应包含 1 至 6000 只证券')
        references=[]; union=set(); common=None; total=0; suspended=0; unknown_st=0; unknown_listing=0
        for symbol, group in sorted(groups.items()):
            if len(group)>1:
                rows={}
                names=[]
                for shard_id in group:
                    shard = self.read(shard_id)
                    if shard.instruments[0].name != symbol:
                        names.append((shard.calendar[-1], shard.instruments[0].name))
                    for bar in shard.bars:
                        if bar.trade_date in rows and rows[bar.trade_date]!=bar:
                            raise ValueError(f'{symbol} {bar.trade_date} 存在冲突记录；未发布本批次，请修正后重试')
                        rows[bar.trade_date]=bar
                if len(rows)>100000:
                    raise ValueError(f'{symbol} 合并后超过 100000 行')
                days=sorted(rows)
                merged=ResearchDataset(spec=LocalSpec(start=days[0],sessions=len(days),instruments=1),
                    instruments=(LocalInstrument(symbol=symbol,name=max(names, default=(None, symbol))[1],exchange=symbol.split('.')[0]),),
                    calendar=tuple(days),bars=tuple(rows[d] for d in days))
                entry=self.summary(self.upload(merged)['id'])
            else:
                entry=self.summary(group[0])
            days=set(entry['calendar']);union.update(days);common=days if common is None else common&days
            total+=entry['rows'];suspended+=entry['suspended_rows'];unknown_st+=entry['unknown_st_rows'];unknown_listing+=entry['unknown_listing_rows']
            references.append({k:v for k,v in entry.items() if k!='calendar'})
        days=sorted(union)
        if len(days) < 2:
            raise ValueError('汇总行情至少需要两个不同交易日')
        value={'schema_version':'local-batch-v1','generator_version':'csv-shards-v1','is_synthetic':False,
            'symbols':sorted(groups),'calendar':days,'shards':references,'rows':total,'files':len(identities),
            'spec':{'start':days[0],'sessions':len(days),'instruments':len(groups)},'start':days[0],'end':days[-1],
            'common_start':min(common) if common else None,'common_end':max(common) if common else None,'common_sessions':len(common or []),
            'quality':{'status':'passed','rows':total,'suspended_rows':suspended,'checks':['unique_keys','ohlc','per_security_coverage','content_hash'],
                'limitations':['用户提供数据，未核验真实性；没有填充缺失行','数据集合不等于历史全市场；公司行动与完整上市退市过程尚未实现'],
                'unknown_st_rows':unknown_st,'unknown_listing_rows':unknown_listing}}
        payload=encode(value);identity=sha256(payload.encode('utf-8')).hexdigest()
        try:
            with self.engine.begin() as conn:
                conn.execute(snapshots.insert().values(id=identity,created_at=datetime.now(timezone.utc).isoformat(),payload=payload))
        except IntegrityError:
            from .datasets import DatasetRepository
            DatasetRepository(self.engine).get(identity)
        return identity

    def window(self,batch,start,end,symbols,warmup=1):
        # Small in-memory reference used by equivalence tests, not the web worker.
        # Production bulk backtests use BatchDaySource without this materialization cap.
        rows=[]; instruments=[]; dates=set(); limit=500000
        for entry in batch['shards']:
            if entry['symbol'] not in symbols or entry['end']<str(start) or entry['start']>str(end):
                continue
            data=self.read(entry['id'])
            before=[b for b in data.bars if b.trade_date<start][-max(1,warmup):]
            selected=before+[b for b in data.bars if start<=b.trade_date<=end]
            if len(rows)+len(selected)>limit:
                raise ValueError('内存参考窗口超过 500000 行；大批量回测请使用 BatchDaySource 逐日读取路径')
            rows.extend(selected);dates.update(b.trade_date for b in selected);instruments.extend(data.instruments)
        if not rows or len(dates)<2:
            raise ValueError('所选范围没有足够行情')
        return ResearchDataset(spec=LocalSpec(start=min(dates),sessions=len(dates),instruments=len(instruments)),
            instruments=tuple(instruments),calendar=tuple(sorted(dates)),bars=tuple(sorted(rows,key=lambda b:(b.trade_date,b.symbol))))

    def preview(self,batch,offset,limit):
        result=[]
        for entry in batch['shards']:
            if offset>=entry['rows']:
                offset-=entry['rows'];continue
            rows=self.read(entry['id']).bars
            result.extend(b.model_dump(mode='json') for b in rows[offset:offset+limit-len(result)])
            offset=0
            if len(result)>=limit:break
        return result
