"""CSV export for the paginated daily backtest report."""
import csv
from decimal import Decimal
from io import StringIO
from unicodedata import normalize

from quant_workbench.infrastructure.results import read_daily

PAGE_SIZE = 50


def security_cell(symbols, names):
    labels = []
    for symbol in symbols:
        name = names.get(symbol)
        labels.append(f"{name}（{symbol.rsplit('.', 1)[-1]}）" if name else symbol)
    text = '、'.join(labels)
    # CSV quoting alone does not keep spreadsheet apps from evaluating a cell formula.
    if normalize('NFKC', text).lstrip().startswith(('=', '+', '-', '@')):
        return "'" + text
    return text


def daily_csv(engine, result, names, *, receivables):
    header = ['日期', '权益（元）', '现金（元）', '市值（元）']
    amounts = ['equity_cents', 'cash_cents', 'market_value_cents']
    if receivables:
        header.append('应收分红（元）')
        amounts.append('receivables_cents')
    header.extend(('基准净值', '收盘持有证券', '当日成交证券'))

    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(header)
    yield '\ufeff' + buffer.getvalue()
    offset = 0
    while True:
        rows, total = read_daily(engine, result, offset, PAGE_SIZE)
        if not rows:
            return
        buffer.seek(0)
        buffer.truncate(0)
        for row in rows:
            values = [f'{Decimal(row[key]).scaleb(-2):.2f}' if row.get(key) is not None
                      else '0.00' if key == 'receivables_cents' else '' for key in amounts]
            benchmark = row.get('benchmark_nav')
            writer.writerow([row['trade_date'], *values, '' if benchmark is None else f'{benchmark:.4f}',
                             security_cell(row['held_symbols'], names), security_cell(row['filled_symbols'], names)])
        yield buffer.getvalue()
        offset += len(rows)
        if offset >= total:
            return
