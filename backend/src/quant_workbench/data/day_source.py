"""Disk-backed daily view of immutable CSV shards; no persistent cache to go stale."""
import sqlite3
from datetime import date

from quant_workbench.data.contracts import ResearchBar


class BatchDaySource:
    is_synthetic = False

    def __init__(self, repository, manifest, start, end, symbols, history_limit, cache_path, progress=None,
                 use_snapshot_calendar=False):
        if history_limit < 1:
            raise ValueError('History length must be positive')
        self.history_limit = history_limit
        self.start = start
        self.max_daily_rows = 0
        self.prepared_rows = 0
        self.connection = sqlite3.connect(str(cache_path))
        try:
            self.connection.execute('PRAGMA cache_size=-4096')  # 4 MiB SQLite page cache.
            self.connection.execute('PRAGMA temp_store=FILE')
            self.connection.execute('CREATE TABLE bars(day TEXT NOT NULL,symbol TEXT NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(day,symbol)) WITHOUT ROWID')
            selected = [s for s in manifest['shards'] if s['symbol'] in symbols and s['start'] <= str(end) and s['end'] >= str(start)]
            found = []
            for index, entry in enumerate(selected):
                data = repository.read(entry['id'])  # Verifies content hash before any use.
                if len(data.instruments) != 1 or data.instruments[0].symbol != entry['symbol']:
                    raise ValueError('数据分片与清单证券不一致')
                found.append(data.instruments[0])
                before = [bar for bar in data.bars if bar.trade_date < start][-history_limit:]
                def records():
                    for bar in before:
                        self.prepared_rows += 1
                        yield str(bar.trade_date), bar.symbol, bar.model_dump_json()
                    for bar in data.bars:
                        if start <= bar.trade_date <= end:
                            self.prepared_rows += 1
                            yield str(bar.trade_date), bar.symbol, bar.model_dump_json()
                self.connection.executemany('INSERT INTO bars VALUES (?,?,?)', records())
                # Disposable per-task cache: batch disk commits rather than syncing
                # for every security. SQLite's page cache remains bounded above.
                if (index+1)%100==0:
                    self.connection.commit()
                if progress:
                    progress(index+1,len(selected))
            self.connection.commit()
            self.instruments = tuple(found)
            if use_snapshot_calendar:
                self.observation_calendar = tuple(date.fromisoformat(value) for value in manifest['calendar'])
                self.calendar = tuple(day for day in self.observation_calendar if start <= day <= end)
            else:
                self.calendar = tuple(date.fromisoformat(row[0]) for row in self.connection.execute(
                    'SELECT DISTINCT day FROM bars WHERE day>=? AND day<=? ORDER BY day',(str(start),str(end))))
            if len(self.calendar)<2:
                raise ValueError('所选范围没有至少两个交易日的行情')
        except BaseException:
            self.close()
            raise

    def warmup(self,before=None):
        for (payload,) in self.connection.execute('SELECT payload FROM bars WHERE day<? ORDER BY day,symbol',(str(before or self.start),)):
            yield ResearchBar.model_validate_json(payload)

    def session(self,day):
        rows = {bar.symbol:bar for bar in (ResearchBar.model_validate_json(payload) for (payload,) in
            self.connection.execute('SELECT payload FROM bars WHERE day=? ORDER BY symbol',(str(day),)))}
        self.max_daily_rows = max(self.max_daily_rows,len(rows))
        return rows

    def close(self):
        self.connection.close()

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()
