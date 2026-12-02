"""An independent, versioned input to the benchmark, outside the trading universe."""
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
import re
from typing import Annotated

from pydantic import Field

from .contracts import Contract
from .csv_table import CsvTable, columns_for, parse_day

IndexValue = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=8)]
COLUMNS = columns_for({'date': ('日期', '交易日', 'trade_date'),
                       'open': ('开盘', '开盘价'), 'close': ('收盘', '收盘价')})


class IndexBenchmark(Contract):
    code: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$')
    name: str = Field(min_length=1, max_length=80, pattern=r'^[^\x00-\x1f\x7f]+$')
    prices: dict[date, tuple[IndexValue, IndexValue]] = Field(min_length=2, max_length=20000)


def parse_index_csv(text: str, filename: str) -> IndexBenchmark:
    stem = PurePath(filename).stem
    match = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]{0,19})\s+(.+)', stem)
    if match is None:
        raise ValueError('指数文件名请使用「代码 名称.csv」')
    table = CsvTable(text, COLUMNS)
    if missing := {'date', 'open', 'close'} - table.columns:
        raise ValueError('指数行情缺少表头：' + '、'.join(sorted(missing)))
    prices = {}
    for line, row in table.rows():
        try:
            day = parse_day(row['date'])
            if day in prices:
                raise ValueError('指数日期重复')
            prices[day] = Decimal(row['open']), Decimal(row['close'])
        except (ValueError, InvalidOperation) as error:
            raise ValueError(f'指数 CSV 第 {line} 行无效') from error
    return IndexBenchmark(code=match[1], name=match[2].strip(), prices=dict(sorted(prices.items())))
