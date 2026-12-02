from logging import INFO
from pathlib import Path
import sys
from types import SimpleNamespace
from urllib.error import HTTPError
from uuid import uuid4

import pytest

from quant_workbench.api import broker_paper
from quant_workbench.config import Settings
from quant_workbench.infrastructure.futu_paper import opend_call
from quant_workbench.infrastructure import vendor_transport
from quant_workbench.main import create_app
from test_jobs import setup
from workbench_client import AuthenticatedClient

API = '/api/v1/broker-paper'
ORIGIN = {'Origin': 'http://localhost:5173'}


def test_alpaca_uses_paper_only_and_order_confirmation_once(setup, monkeypatch, caplog):
    engine, url, _ = setup
    caplog.set_level(INFO, logger='quant_workbench.main')
    app = create_app(Settings(database_url=url, jobs_enabled=False, _env_file=None))
    order_id = str(uuid4())
    calls = []
    key_id, secret = 'PAPERTEST99', 'synthetic-secret-999'

    def provider(kind, method, path, supplied_key, supplied_secret, body):
        calls.append((kind, method, path, body))
        assert kind == 'alpaca-paper'
        assert supplied_key == key_id and supplied_secret == secret
        if path == '/v2/account':
            return {'status': 200, 'data': {'id': 'test-paper-account-id', 'status': 'ACTIVE',
                                            'cash': '100000', 'equity': '100000', 'currency': 'USD'}}
        if method == 'POST':
            return {'status': 200, 'data': {'id': order_id, 'symbol': body['symbol'], 'side': body['side'],
                                            'qty': body['qty'], 'status': 'new', 'limit_price': body['limit_price']}}
        if method == 'DELETE':
            assert path == '/v2/orders/' + order_id
            return {'status': 204, 'data': None}
        return {'status': 200, 'data': []}

    monkeypatch.setattr(broker_paper, 'vendor_call', provider)
    with AuthenticatedClient(app, base_url='http://localhost') as client:
        headers = ORIGIN | {'X-Workbench-Token': client.get('/api/v1/session').json()['token']}
        assert client.get(API + '/state').json() is None
        credentials = {'provider': 'alpaca', 'key_id': key_id, 'secret': secret}
        assert client.post(API + '/connect', json=credentials).status_code == 403
        rejected = client.post(API + '/connect', json=credentials | {'provider': 'other'}, headers=headers)
        assert rejected.status_code == 422 and secret not in rejected.text
        extra = client.post(API + '/connect', json=credentials | {secret: 'unexpected field'}, headers=headers)
        assert extra.status_code == 422 and secret not in extra.text
        assert calls == []
        connected = client.post(API + '/connect', json=credentials, headers=headers)
        assert connected.status_code == 200, connected.text
        call_count = len(calls)
        assert client.get('/api/v1/integrations/status').json()['broker_provider'] == 'alpaca'
        assert len(calls) == call_count
        assert secret not in connected.text and key_id not in connected.text
        assert connected.headers['Cache-Control'] == 'no-store'
        representation = repr(next(iter(app.state.broker_connections.items.values())))
        assert secret not in representation and key_id not in representation
        assert connected.json()['account_id'] == 'count-id'
        draft = {'symbol': 'AAPL', 'side': 'buy', 'quantity': 10, 'price': '180.10'}
        denied_symbol = client.post(API + '/orders/preview', json=draft | {'symbol': 'SH.600000'}, headers=headers)
        assert denied_symbol.status_code == 422
        review = client.post(API + '/orders/preview', json=draft, headers=headers)
        assert review.status_code == 200
        assert all(call[1] == 'GET' for call in calls)
        approval = {'approval_id': review.json()['approval_id']}
        submitted = client.post(API + '/orders/submit', json=approval, headers=headers)
        assert submitted.status_code == 200 and submitted.json()['id'] == order_id
        assert client.post(API + '/orders/submit', json=approval, headers=headers).status_code == 409
        writes = [call for call in calls if call[1] == 'POST']
        assert writes == [('alpaca-paper', 'POST', '/v2/orders', {
            'symbol': 'AAPL', 'side': 'buy', 'qty': '10', 'type': 'limit', 'limit_price': '180.10',
            'time_in_force': 'day', 'client_order_id': approval['approval_id'],
        })]
        assert client.post(API + '/orders/cancel', json={'order_id': order_id}, headers=headers).status_code == 200
        assert client.post('/api/v1/auth/logout', headers=ORIGIN, json={}).status_code == 200
        assert not app.state.broker_connections.items
        assert client.get(API + '/state').status_code == 401
        assert client.post('/api/v1/auth/login', headers=ORIGIN, json={
            'username': 'admin', 'password': '123456',
        }).status_code == 200
        assert client.get(API + '/state').json() is None
        assert client.get('/api/v1/integrations/status').json()['broker_provider'] is None
        database = Path(engine.url.database).read_bytes()
        assert all(value not in caplog.text and value.encode() not in database for value in (key_id, secret))


def test_futu_checks_simulation_account_at_each_operation(monkeypatch):
    calls = []
    accounts = [
        {'acc_id': 88, 'trd_env': 'REAL', 'trdmarket_auth': ['CN'], 'acc_status': 'ACTIVE'},
        {'acc_id': 123, 'trd_env': 'SIMULATE', 'trdmarket_auth': ['CN'], 'acc_status': 'ACTIVE'},
    ]

    def frame(data):
        return 0, SimpleNamespace(to_dict=lambda mode: data)

    class Context:
        def __init__(self, **parameters):
            assert parameters['host'] == '127.0.0.1'
            assert parameters['filter_trdmarket'] == 'CN'

        def get_acc_list(self):
            return frame(accounts)

        def place_order(self, **parameters):
            assert parameters['trd_env'] == 'SIMULATE' and parameters['acc_id'] == 123
            assert parameters['remark'] == 'local-review'
            calls.append('submit')
            return frame([{'order_id': 101}])

        def modify_order(self, operation, identity, quantity, price, **parameters):
            assert operation == 'CANCEL' and identity == '101'
            assert parameters['trd_env'] == 'SIMULATE' and parameters['acc_id'] == 123
            calls.append('cancel')
            return frame([{'order_id': 101}])

        def close(self):
            pass

    monkeypatch.setitem(sys.modules, 'futu', SimpleNamespace(
        OpenSecTradeContext=Context, TrdEnv=SimpleNamespace(SIMULATE='SIMULATE'), TrdMarket=SimpleNamespace(CN='CN'),
        SecurityFirm=SimpleNamespace(FUTUSECURITIES='FUTUSECURITIES'), RET_OK=0,
        OrderType=SimpleNamespace(NORMAL='NORMAL'), TimeInForce=SimpleNamespace(DAY='DAY'),
        TrdSide=SimpleNamespace(BUY='BUY', SELL='SELL'), ModifyOrderOp=SimpleNamespace(CANCEL='CANCEL'),
    ))
    order = {'price': '10', 'symbol': 'SH.600000', 'quantity': 100, 'side': 'buy', 'client_id': 'local-review'}
    with pytest.raises(ValueError):
        opend_call('submit', 11111, None, order)
    with pytest.raises(ValueError):
        opend_call('cancel', 11111, '0', '101')
    with pytest.raises(ValueError):
        opend_call('submit', 11111, '88', order)
    assert opend_call('submit', 11111, '123', order) == {'id': '101'}
    assert opend_call('cancel', 11111, '123', '101') == {'id': '101'}
    accounts.append(accounts[0] | {'acc_id': 123})
    with pytest.raises(ValueError):
        opend_call('submit', 11111, '123', order)
    accounts.pop()
    accounts.pop()
    with pytest.raises(ValueError):
        opend_call('cancel', 11111, '123', '101')
    assert calls == ['submit', 'cancel']


def test_transport_pins_paper_endpoint_and_keeps_other_calls_separate(monkeypatch):
    calls = []
    monkeypatch.setattr(vendor_transport, '_request_json', lambda *args: calls.append(args))
    for address in ('https://api.alpaca.markets/v2/orders', 'https://paper-api.alpaca.markets/v2/orders',
                    'http://api.tushare.pro', 'https://localhost:11111'):
        with pytest.raises(ValueError, match='Invalid vendor route'):
            vendor_transport.https_call(address, 'POST', {}, {})
    for path in ('https://api.alpaca.markets/v2/orders', '//api.alpaca.markets/v2/orders', '/v2/orders?env=live'):
        with pytest.raises(ValueError, match='Invalid Alpaca paper route'):
            vendor_transport.alpaca_paper_call('POST', path, 'paper-key', 'paper-secret', {})
    assert calls == []
    vendor_transport.alpaca_paper_call('POST', '/v2/orders', 'paper-key', 'paper-secret', {'qty': '2'})
    vendor_transport.https_call('https://api.tushare.pro', 'POST', {}, {'api_name': 'daily'})
    assert [call[:2] for call in calls] == [
        ('https://paper-api.alpaca.markets/v2/orders', 'POST'),
        ('https://api.tushare.pro', 'POST'),
    ]


def test_vendor_transport_does_not_follow_redirects_or_use_environment_proxy(monkeypatch):
    def opener(proxy, redirect):
        assert proxy.proxies == {}

        def respond(request, timeout):
            target = 'https://untrusted.example.test'
            assert redirect.redirect_request(request, None, 307, 'redirect', {}, target) is None
            raise HTTPError(request.full_url, 307, 'redirect', {'Location': target}, None)

        return SimpleNamespace(open=respond)

    monkeypatch.setattr(vendor_transport, 'build_opener', opener)
    monkeypatch.setenv('HTTPS_PROXY', 'http://localhost:11111')
    redirected = vendor_transport.alpaca_paper_call('GET', '/v2/account', 'fixture-key', 'fixture-secret', None)
    assert redirected == {'status': 307, 'data': None}
