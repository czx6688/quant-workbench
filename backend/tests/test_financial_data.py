import json
from datetime import date, datetime
from decimal import Decimal
from urllib.parse import quote

import pytest

from quant_workbench.config import Settings
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.csv_table import decode_csv
from quant_workbench.data.financial_data import FinancialData, FinancialView, parse_financial_csv
from quant_workbench.infrastructure.datasets import DatasetRepository, canonical_payload
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.main import create_app
from test_jobs import setup
from workbench_client import AuthenticatedClient

CSV = (
    '说明;最低价;证券代码;成交额（元）;换手率（%）;收盘价;成交量（股）;交易日;开盘价;最高价\n'
    '"本地;样本";9.9;600000.SH;101234.50;1.5%;10.10;10000;2024/1/2;10;10.2\n'
    '忽略;10;600000;111234;1.75;10.20;11000;20240103;10.10;10.3\n'
)
FINANCIAL = (
    '净资产收益率,备注,公告时间,股票代码,报告期,可见时间,每股收益\n'
    '12%,旧稿,2024-01-02T10:00:00+08:00,SYN0001,20231231,2024-01-02T17:00:00+08:00,1.20\n'
    '13.50%,更正,2024-01-04T10:00:00+08:00,SYN0001,20231231,2024-01-04T17:00:00+08:00,1.35\n'
    '7%,历史资料,2024-01-05T10:00:00+08:00,SYN0001,20230930,2024-01-05T17:00:00+08:00,0.70\n'
)


@pytest.mark.parametrize('encoding', ['utf-8-sig', 'gb18030', 'utf-16'])
def test_flexible_market_csv_keeps_money_and_percentage_units(encoding):
    data = parse_csv(decode_csv(CSV.encode(encoding)))
    assert data.calendar == (date(2024, 1, 2), date(2024, 1, 3))
    assert [bar.symbol for bar in data.bars] == ['SH.600000'] * 2
    assert [bar.amount_cents for bar in data.bars] == [10123450, 11123400]
    assert [bar.turnover_rate for bar in data.bars] == [Decimal('1.5'), Decimal('1.75')]
    assert [bar.volume_shares for bar in data.bars] == [10000, 11000]


def test_market_snapshot_without_optional_metrics_keeps_legacy_serialization():
    csv = (
        '交易日\t开盘价\t最高价\t最低价\t收盘价\t成交量\n'
        '20240102\t10\t11\t9\t10\t0\n2024/1/3\t10\t11\t9\t10\t0\n'
    )
    legacy_csv = ('date,symbol,open,high,low,close,volume\n'
                  '2024-01-02,SZ.000001,10,11,9,10,0\n2024-01-03,SZ.000001,10,11,9,10,0\n')
    data = parse_csv(csv, 'SZ000001.csv')
    serialized = canonical_payload(data)
    assert serialized == canonical_payload(parse_csv(legacy_csv))
    assert set(json.loads(serialized)['bars'][0]) == {
        'symbol', 'trade_date', 'available_at', 'open_cents', 'high_cents', 'low_cents',
        'close_cents', 'volume_shares', 'suspended', 'limit_up_cents', 'limit_down_cents',
        'pre_close_cents', 'is_st', 'listing_session', 'no_limit',
    }


def test_financial_data_uses_available_timestamp_and_latest_revision_for_period():
    data = FinancialData(snapshot='a' * 64, source='测试资料', observations=parse_financial_csv(FINANCIAL))
    view = FinancialView(data)

    def latest(instant):
        return view.latest('SYN0001', 'roe', datetime.fromisoformat(instant))

    assert latest('2024-01-02T16:00:00+08:00') is None
    assert latest('2024-01-02T09:00:00+00:00') == Decimal('12')
    assert latest('2024-01-04T16:59:59+08:00') == Decimal('12')
    assert latest('2024-01-04T17:00:00+08:00') == Decimal('13.50')
    assert latest('2024-01-06T09:00:00+08:00') == Decimal('13.50')
    assert view.on_date('SYN0001', 'roe', date(2023, 9, 30), datetime.fromisoformat('2024-01-06T09:00:00+08:00')) == 7
    assert view.on_date('SYN0001', 'roe', date(2023, 9, 30), datetime.fromisoformat('2024-01-05T16:00:00+08:00')) is None


def test_financial_import_rejects_naive_timestamps_and_ambiguous_duplicates():
    with pytest.raises(ValueError, match='必须包含时区'):
        parse_financial_csv(FINANCIAL.replace('2024-01-02T17:00:00+08:00', '2024-01-02T17:00:00'))
    with pytest.raises(ValueError, match='不得早于'):
        parse_financial_csv(FINANCIAL.replace('2024-01-02T17:00:00+08:00', '2024-01-02T09:00:00+08:00'))
    duplicate = FINANCIAL.splitlines()[1].replace('17:00:00+08:00', '09:00:00+00:00')
    with pytest.raises(ValueError, match='重复记录'):
        FinancialData(snapshot='a' * 64, source='测试', observations=parse_financial_csv(FINANCIAL + duplicate))


def test_financial_upload_is_atomic_and_scoped_to_snapshot(setup):
    engine, url, run = setup
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    path = f'/api/v1/datasets/{run.snapshot}/financial'
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        token = client.get('/api/v1/session').json()['token']
        headers = {
            'origin': 'http://localhost:5173', 'X-Workbench-Token': token, 'content-type': 'text/csv',
            'X-Data-Source': quote('财务 CSV 演练'),
        }
        assert client.post(path + '/import-csv', content=FINANCIAL.encode('gb18030')).status_code == 403
        unknown = FINANCIAL.replace('SYN0001', 'SYN9999')
        assert client.post(path + '/import-csv', content=unknown.encode('gb18030'), headers=headers).status_code == 422
        assert client.get(path).json()['items'] == []
        response = client.post(path + '/import-csv', content=FINANCIAL.encode('gb18030'), headers=headers)
        assert response.status_code == 200, response.text
        summary = response.json()
        assert summary['source'] == '财务 CSV 演练' and summary['metrics'] == ['eps', 'roe']
        assert summary['rows'] == 3 and summary['symbol_count'] == 1
        lines = FINANCIAL.splitlines()
        shuffled = '\n'.join((lines[0], *reversed(lines[1:])))
        assert client.post(path + '/import-csv', content=shuffled, headers=headers).json() == summary
        assert client.get(path).json()['items'] == [summary]
        market = client.post('/api/v1/datasets/import-csv', content=CSV.encode('gb18030'), headers=headers)
        assert market.status_code == 200, market.text
    other = DatasetRepository(engine).describe(market.json()['id'])
    with pytest.raises(ValueError, match='不匹配'):
        FinancialRepository(engine).load(summary['id'], other['id'])
    repo = FinancialRepository(engine).load(summary['id'], run.snapshot)
    assert repo.latest('SYN0001', 'eps', datetime.fromisoformat('2024-01-06T09:00:00+08:00')) == Decimal('1.35')


def test_merge_financial_versions_keeps_revisions_and_explicit_conflicts(setup):
    engine, url, run = setup
    repo = FinancialRepository(engine)
    report = repo.save(run.snapshot, '财报', parse_financial_csv(FINANCIAL))
    quote = repo.save(run.snapshot, '估值', parse_financial_csv(
        'symbol,period_end,published_at,available_at,pe,roe\n'
        'SYN0001,20231231,2024-01-02T02:00:00+00:00,2024-01-02T09:00:00+00:00,4.5,12\n'
    ))
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    path = f'/api/v1/datasets/{run.snapshot}/financial/merge'
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        payload = {'versions': [report['id'], quote['id']], 'source': '混合资料'}
        assert client.post(path, json=payload).status_code == 403
        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 200, response.text
        summary = response.json()
        assert summary['merged_from'] == sorted(payload['versions']) and summary['source'] == '混合资料'
        assert summary['metrics'] == ['eps', 'pe', 'roe'] and summary['rows'] == 3
        assert client.post(path, json=payload | {'versions': payload['versions'][::-1]}, headers=headers).json() == summary
        conflicted = repo.save(run.snapshot, '冲突版本', parse_financial_csv(FINANCIAL.replace('12%,旧稿', '8%,旧稿')))
        before = repo.list(run.snapshot)
        error = client.post(path, json={'versions': [conflicted['id'], quote['id']]}, headers=headers)
        assert error.status_code == 422 and '冲突' in error.json()['detail']['message']
        assert repo.list(run.snapshot) == before
    view = repo.load(summary['id'], run.snapshot)
    later = datetime.fromisoformat('2024-01-05T16:00:00+08:00')
    assert view.latest('SYN0001', 'pe', later) == Decimal('4.5')
    assert view.latest('SYN0001', 'roe', later) == Decimal('13.50')


def test_batch_accepts_multi_security_daily_slices_and_preserves_shards(setup):
    engine, url, _ = setup
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    header = '证券代码;交易日;开盘价;最高价;最低价;收盘价;成交量（手）\n'
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        identifiers = []
        for trading_day in ('20240102', '20240103'):
            rows = '\n'.join(f'{code};{trading_day};10;11;9;10;12.34' for code in ('600000.SH', '000001.SZ'))
            response = client.post('/api/v1/datasets/batch-files', content=header + rows, headers=headers)
            assert response.status_code == 200, response.text
            assert response.json()['instruments'] == 2
            identifiers.append(response.json()['id'])
        incomplete = client.post('/api/v1/datasets/batch-finish', json={'files': identifiers[:1]}, headers=headers)
        assert incomplete.status_code == 422 and '两个' in incomplete.json()['detail']['message']
        finished = client.post('/api/v1/datasets/batch-finish', json={'files': identifiers}, headers=headers)
        assert finished.status_code == 200, finished.text
        snapshot = finished.json()
        assert snapshot['files'] == 2 and snapshot['quality']['rows'] == 4
        assert snapshot['symbols'] == ['SH.600000', 'SZ.000001']
        rows = client.get(f"/api/v1/datasets/{snapshot['id']}/bars").json()['items']
        assert {row['volume_shares'] for row in rows} == {1234}
