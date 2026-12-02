"""Serve a production build and a fresh research database for the real-browser check."""
import json
import os
import socket
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import UUID

import uvicorn
from alembic import command
from alembic.config import Config
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
CHECK_ENVIRONMENT = {
    'path', 'pathext', 'systemroot', 'windir', 'programfiles', 'programfiles(x86)',
    'localappdata', 'userprofile', 'node_path', 'qw_browser_path', 'home',
}

PAPER_ID = '00000000-0000-4000-8000-000000000021'
PAPER_ORDER = '00000000-0000-4000-8000-000000000007'
PAPER_KEY = 'FixturePaperKey01'
PAPER_SECRET = 'fixture-paper-secret-not-real'
DATA_TOKEN = 'fixture-data-token-not-real'


@contextmanager
def model_fixture():
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != '/v1/chat/completions':
                self.send_error(404)
                return
            received.append((self.headers.get('Authorization'), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            answer = json.dumps({'choices': [{'message': {'content': '验收响应：IC 衡量分数与远期收益的相关性。'}}]}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(answer)))
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f'http://127.0.0.1:{server.server_port}/v1/chat/completions', received
        finally:
            server.shutdown()
            thread.join()


def broker_fixture(kind, method, path, key_id, secret, body, mutations, orders):
    assert kind == 'alpaca-paper'
    assert key_id == PAPER_KEY and secret == PAPER_SECRET
    if method == 'GET' and path == '/v2/account':
        data = {'id': PAPER_ID, 'currency': 'USD', 'status': 'ACTIVE', 'equity': '100000', 'cash': '100000'}
    elif method == 'GET' and path == '/v2/positions':
        data = []
    elif method == 'GET' and path == '/v2/orders?status=all&limit=50':
        data = list(orders.values())
    elif method == 'POST' and path == '/v2/orders':
        assert not orders
        assert UUID(body['client_order_id'])
        assert {k: v for k, v in body.items() if k != 'client_order_id'} == {
            'symbol': 'AAPL', 'side': 'buy', 'qty': '3', 'type': 'limit', 'limit_price': '120.25', 'time_in_force': 'day',
        }
        mutations.append('submit')
        data = body | {'id': PAPER_ORDER, 'status': 'new', 'filled_qty': '0'}
        orders[PAPER_ORDER] = data
        return {'status': 201, 'data': data}
    elif method == 'DELETE' and path == '/v2/orders/' + PAPER_ORDER:
        mutations.append('cancel')
        orders[PAPER_ORDER] = orders[PAPER_ORDER] | {'status': 'canceled'}
        return {'status': 204, 'data': None}
    else:
        raise AssertionError('Unexpected broker fixture operation')
    return {'status': 200, 'data': data}


def data_fixture(kind, url, method, headers, body, seen):
    from quant_workbench.api.data_providers import TUSHARE_URL

    assert (kind, url, method) == ('https', TUSHARE_URL, 'POST')
    assert headers['Content-Type'] == 'application/json'
    assert body['api_name'] == 'daily_basic' and body['token'] == DATA_TOKEN
    assert body['params'] == {'ts_code': '600000.SH', 'start_date': '20240102', 'end_date': '20240102'}
    seen.append(body['api_name'])
    fields = body['fields'].split(',')
    row = {'ts_code': '600000.SH', 'trade_date': '20240102', 'pe_ttm': '10.2', 'total_mv': '12.3'}
    values = [row.get(key) for key in fields]
    return {'status': 200, 'data': {'code': 0, 'data': {'fields': fields, 'items': [values]}}}


def main():
    from quant_workbench.api import broker_paper, data_providers
    from quant_workbench.config import Settings
    from quant_workbench.main import create_app

    with (tempfile.TemporaryDirectory(prefix='qw-browser-', dir=ROOT / 'var') as folder,
          socket.socket() as listener, model_fixture() as (ai_endpoint, received)):
        for port in (4173, 5173, 8000):
            try:
                listener.bind(('127.0.0.1', port))
                break
            except OSError:
                if port == 8000:
                    raise
        url = f"sqlite:///{(Path(folder) / 'acceptance.db').as_posix()}"
        os.environ['QW_DATABASE_URL'] = url
        migration = Config(str(ROOT / 'backend/alembic.ini'))
        migration.set_main_option('script_location', str(ROOT / 'backend/migrations'))
        command.upgrade(migration, 'head')
        mutations, orders, pulled = [], {}, []
        broker_paper.vendor_call = lambda *args: broker_fixture(*args, mutations, orders)
        data_providers.vendor_call = lambda *args: data_fixture(*args, pulled)
        app = create_app(Settings(database_url=url, jobs_enabled=True,
                                  ai_endpoint=ai_endpoint, ai_model='acceptance-model',
                                  ai_api_key='fixture-token', _env_file=None))
        app.mount('/', StaticFiles(directory=ROOT / 'frontend/dist', html=True))
        server = uvicorn.Server(uvicorn.Config(app, log_level='warning'))
        thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]})
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError('Temporary server did not start')
                time.sleep(.05)
            check_environment = {key: value for key, value in os.environ.items() if key.lower() in CHECK_ENVIRONMENT}
            check_environment.update(TMP=folder, TEMP=folder, TMPDIR=folder)
            subprocess.run(['node', str(ROOT / 'scripts/research-flow.cjs'), f'http://127.0.0.1:{port}'],
                           env=check_environment, check=True)
            assert len(received) == 1, 'The model should receive only the approved prompt'
            authorization, request = received[0]
            assert authorization == 'Bearer fixture-token'
            assert request['model'] == 'acceptance-model'
            assert len(request['messages']) == 2 and request['messages'][0]['role'] == 'system'
            assert request['messages'][1] == {'role': 'user', 'content': '解释因子研究中的 IC。'}
            assert mutations == ['submit', 'cancel']
            assert pulled == ['daily_basic']
            assert not app.state.broker_connections.items, 'Logging out should release the broker credentials'
            print('Verified isolated model, paid data and paper broker fixtures, including broker cleanup on logout.')
        finally:
            server.should_exit = True
            thread.join()


if __name__ == '__main__':
    main()
