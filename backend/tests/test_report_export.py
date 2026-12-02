from csv import DictReader
from datetime import date, timedelta

from quant_workbench.backtest.report_export import daily_csv, PAGE_SIZE


def test_daily_csv_exports_all_pages_with_safe_security_cells():
    start = date(2024, 1, 1)
    curve = [{
        'trade_date': str(start + timedelta(days=offset)), 'equity_cents': 10001,
        'cash_cents': 1000, 'market_value_cents': 8989, 'receivables_cents': 12,
        'positions': [('SH.600000', 100), ('SZ.000001', 100)],
    } for offset in range(PAGE_SIZE + 1)]
    result = {'curve': curve, 'orders': []}
    source = ''.join(daily_csv(None, result, {'SH.600000': '=示例,简称'}, receivables=True))
    rows = list(DictReader(source.removeprefix('\ufeff').splitlines()))

    assert [row['日期'] for row in rows] == [row['trade_date'] for row in curve]
    assert rows[-1]['权益（元）'] == '100.01' and rows[-1]['应收分红（元）'] == '0.12'
    assert rows[-1]['基准净值'] == rows[-1]['当日成交证券'] == ''
    assert rows[-1]['收盘持有证券'] == "'=示例,简称（600000）、SZ.000001"
