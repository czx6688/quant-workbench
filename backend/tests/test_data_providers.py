from datetime import date, datetime
from decimal import Decimal
from logging import INFO
from pathlib import Path

import pytest

from quant_workbench.api import data_providers
from quant_workbench.config import Settings
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.main import create_app
from test_jobs import setup
from workbench_client import AuthenticatedClient

IMPORT = '/api/v1/data-providers/tushare/import'
TOKEN = 'fixture-token-do-not-export'
MARKET_CSV = (
    'date,symbol,open,high,low,close,volume\n'
    '2024-01-02,SH.600000,10,11,9,10,1500\n'
    '2024-01-03,SH.600000,10,11,9,10,1500\n'
)


class TushareFixture:
    def __init__(self, groups):
        self.groups = groups
        self.calls = []

    def __call__(self, transport, url, method, headers, body):
        assert (transport, url, method) == ('https', 'https://api.tushare.pro', 'POST')
        assert body['token'] == TOKEN and headers['Content-Type'] == 'application/json'
        self.calls.append(body)
        symbol = body['params']['ts_code']
        fields = body['fields'].split(',')[::-1]
        return {
            'status': 200, 'data': {'code': 0, 'data': {
                'fields': fields,
                'items': [[row.get(field) for field in fields] for row in self.groups[symbol]],
            }},
        }


@pytest.fixture
def browser(setup):
    engine, url, _ = setup
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        headers = {'origin': 'http://localhost:5173', 'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        yield engine, client, headers


def fetch_request(kind, **overrides):
    return {
        'dataset': kind, 'token': TOKEN, 'symbols': ['SH.600000'],
        'start': '2024-01-02', 'end': '2024-01-03',
    } | overrides


def price_history(symbol):
    return [{
        'ts_code': symbol, 'trade_date': day, 'open': '10.0', 'high': 10.25, 'low': 9.9, 'close': 10.1,
        'vol': 12.34, 'amount': 12.345, 'pre_close': 10,
    } for day in ('20240102', '20240103')]


def test_paid_daily_keeps_source_and_correct_unit_conversions(browser, monkeypatch, caplog):
    engine, client, headers = browser
    caplog.set_level(INFO, logger='quant_workbench.main')
    adapter = TushareFixture({'600000.SH': price_history('600000.SH'), '000001.SZ': price_history('000001.SZ')})
    monkeypatch.setattr(data_providers, 'vendor_call', adapter)
    body = fetch_request('daily', symbols=['SH.600000', 'SZ.000001'])
    status = '/api/v1/integrations/status'
    assert client.get(status).json()['tushare_imported'] is False
    denied = client.post(IMPORT, json=body)
    assert denied.status_code == 403 and not adapter.calls
    response = client.post(IMPORT, json=body, headers=headers)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['kind'] == 'quotes'
    assert result['snapshot']['source'] == 'Tushare Pro / daily'
    assert result['snapshot']['spec']['instruments'] == 2 and result['snapshot']['quality']['rows'] == 4
    bars, _ = DatasetRepository(engine).get(result['snapshot']['id'])
    assert [(bar.volume_shares, bar.amount_cents, bar.pre_close_cents) for bar in bars.bars] == [
        (1234, 1234500, 1000)
    ] * 4
    assert {call['params']['ts_code'] for call in adapter.calls} == {'600000.SH', '000001.SZ'}
    assert all(call['params']['start_date'] == '20240102' and call['params']['end_date'] == '20240103'
               for call in adapter.calls)
    assert TOKEN not in response.text
    assert client.get(status).json()['tushare_imported'] is True
    assert response.headers['Cache-Control'] == 'no-store'
    assert TOKEN not in caplog.text
    assert TOKEN.encode() not in Path(engine.url.database).read_bytes()


def test_paid_daily_basic_is_visible_after_day_end(browser, monkeypatch):
    engine, client, headers = browser
    snapshot = DatasetRepository(engine).save(parse_csv(MARKET_CSV))
    adapter = TushareFixture({'600000.SH': [{
        'ts_code': '600000.SH', 'trade_date': '20240102', 'pe_ttm': 7.25,
        'total_mv': 1234, 'float_share': 84.5, 'turnover_rate': 1.75, 'dv_ttm': 0,
    }]})
    monkeypatch.setattr(data_providers, 'vendor_call', adapter)
    response = client.post(IMPORT, json=fetch_request('daily_basic', snapshot=snapshot), headers=headers)
    assert response.status_code == 200, response.text
    version = response.json()['version']
    assert version['snapshot'] == snapshot and version['source'] == 'Tushare Pro / daily_basic'
    view = FinancialRepository(engine).load(version['id'], snapshot)
    close = datetime.fromisoformat('2024-01-02T16:00:00+08:00')
    open_next = datetime.fromisoformat('2024-01-03T09:25:00+08:00')
    assert view.latest('SH.600000', 'pe', close) is None
    assert view.latest('SH.600000', 'pe', open_next) == Decimal('7.25')
    assert view.latest('SH.600000', 'market_cap', open_next) == 12340000
    assert view.latest('SH.600000', 'float_shares', open_next) == 845000
    assert view.on_date('SH.600000', 'turnover_rate', date(2024, 1, 2), open_next) == Decimal('1.75')


def test_paid_financial_uses_report_end_filter_and_preserves_announced_revisions(browser, monkeypatch):
    engine, client, headers = browser
    snapshot = DatasetRepository(engine).save(parse_csv(MARKET_CSV))
    first = {'ts_code': '600000.SH', 'end_date': '20231231', 'ann_date': '20240429', 'eps': 1.21, 'roe': 10.6}
    other = first | {'ann_date': '20240701', 'eps': 1.20}
    adapter = TushareFixture({'600000.SH': [first, first, other]})
    monkeypatch.setattr(data_providers, 'vendor_call', adapter)
    body = fetch_request('fina_indicator', start='2023-12-01', end='2023-12-31', snapshot=snapshot)
    response = client.post(IMPORT, json=body, headers=headers)
    assert response.status_code == 200, response.text
    version = response.json()['version']
    assert version['rows'] == 2 and version['start'] == version['end'] == '2023-12-31'
    view = FinancialRepository(engine).load(version['id'], snapshot)
    assert view.latest('SH.600000', 'eps', datetime.fromisoformat('2024-04-29T16:00:00+08:00')) is None
    assert view.latest('SH.600000', 'eps', datetime.fromisoformat('2024-05-03T09:25:00+08:00')) == Decimal('1.21')
    assert view.latest('SH.600000', 'eps', datetime.fromisoformat('2024-07-02T09:25:00+08:00')) == Decimal('1.2')
    adapter.groups['600000.SH'].append(first | {'eps': 8})
    conflict = client.post(IMPORT, json=body, headers=headers)
    assert conflict.status_code == 422 and '冲突' in conflict.json()['detail']['message']
    assert FinancialRepository(engine).list(snapshot) == [version]


@pytest.mark.parametrize('second_group', [[], price_history('000001.SZ')[1:] + [
    price_history('000001.SZ')[0] | {'trade_date': '20240104'}
]])
def test_paid_batch_failure_publishes_no_partial_snapshot(browser, monkeypatch, second_group):
    engine, client, headers = browser
    repository = DatasetRepository(engine)
    existing = repository.list(100, 0)
    adapter = TushareFixture({'600000.SH': price_history('600000.SH'), '000001.SZ': second_group})
    monkeypatch.setattr(data_providers, 'vendor_call', adapter)
    body = fetch_request('daily', symbols=['SH.600000', 'SZ.000001'])
    response = client.post(IMPORT, json=body, headers=headers)
    assert response.status_code == 422, response.text
    assert TOKEN not in response.text
    assert repository.list(100, 0) == existing


def test_data_provider_validation_does_not_reflect_credentials(browser):
    _, client, headers = browser
    response = client.post(IMPORT, json=fetch_request('daily', start='2024-12-31'), headers=headers)
    assert response.status_code == 422
    assert TOKEN not in response.text
    extra = client.post(IMPORT, json=fetch_request('daily') | {TOKEN: 'unexpected field'}, headers=headers)
    assert extra.status_code == 422 and TOKEN not in extra.text
