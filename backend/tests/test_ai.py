from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from threading import Event, Thread
import time

from workbench_client import AuthenticatedClient as TestClient
from pydantic import SecretStr
from sqlalchemy import select

from quant_workbench.api.ai import change_pending, requests
from quant_workbench.config import Settings
from quant_workbench.infrastructure import ai_provider, ai_transport
from quant_workbench.main import create_app
from test_jobs import setup


def test_provider_only_receives_the_frozen_approved_text_and_audit_redacts_content(setup, monkeypatch):
    engine, url, _ = setup
    settings = Settings(database_url=url, jobs_enabled=False, _env_file=None,
                        ai_endpoint='https://models.example.test/v1/chat/completions',
                        ai_model='test-model', ai_api_key=SecretStr('dummy-key'))
    sent = []

    class DummyOpener:
        def open(self, request, *, timeout):
            assert timeout == 8
            assert request.full_url == settings.ai_endpoint
            assert request.get_method() == 'POST'
            assert request.get_header('Authorization') == 'Bearer dummy-key'
            sent.append(json.loads(request.data))
            return BytesIO(b'{"choices":[{"message":{"content":"sample answer"}}]}')

    def opener(proxy, redirect):
        assert proxy.proxies == {}
        assert isinstance(redirect, ai_transport.NoRedirect)
        assert redirect.redirect_request(None, None, 302, None, None, 'https://other.example.test') is None
        return DummyOpener()

    monkeypatch.setattr(ai_transport, 'build_opener', opener)
    monkeypatch.setattr(ai_provider, 'run_transport', ai_transport.send)
    app = create_app(settings)
    with TestClient(app, base_url='http://localhost') as client:
        path = '/api/v1/ai'
        capability = client.get(f'{path}/capability').json()
        assert capability == {'enabled': True, 'provider': settings.ai_endpoint, 'model': settings.ai_model}
        assert 'dummy-key' not in repr(settings)
        payload = {'message': '  两条合成收益曲线有何差异？  '}
        token = client.get('/api/v1/session').json()['token']
        headers = {'Origin': 'http://localhost:5173', 'X-Workbench-Token': token}
        assert client.post(f'{path}/requests', json=payload).status_code == 403
        prepared = client.post(f'{path}/requests', json=payload, headers=headers)
        assert prepared.status_code == 201
        pending = prepared.json()
        assert pending['status'] == 'pending'
        assert pending['message'] == payload['message'].strip()
        assert pending['message_hash'] == sha256(pending['message'].encode()).hexdigest()
        assert 'provider_revision' not in pending and 'dummy-key' not in prepared.text
        assert sent == []
        location = f'{path}/requests/{pending["id"]}'
        assert client.post(f'{location}/approve').status_code == 403
        approved = client.post(f'{location}/approve', json={'message': 'replacement'}, headers=headers)
        assert approved.json() == {'id': pending['id'], 'answer': 'sample answer'}
        assert client.post(f'{location}/approve', headers=headers).status_code == 409
        assert sent == [{
            'model': settings.ai_model,
            'messages': [
                {'role': 'system', 'content': ai_provider.SYSTEM_MESSAGE},
                {'role': 'user', 'content': pending['message']},
            ],
            'max_tokens': 1000,
            'stream': False,
        }]
        audit = client.get(f'{path}/audit').json()['items']
        assert len(audit) == 1 and audit[0]['status'] == 'succeeded'
        assert audit[0]['decided_at'] and audit[0]['finished_at']
        assert 'message' not in audit[0] and 'provider_revision' not in audit[0]
        assert 'dummy-key' not in str(audit) and 'sample answer' not in str(audit)
    with engine.connect() as connection:
        assert connection.execute(select(requests.c.message)).scalar_one() is None


def test_provider_changes_cancel_and_failure_leave_audit_without_sending_again(setup, monkeypatch):
    engine, url, _ = setup
    settings = Settings(database_url=url, jobs_enabled=False, _env_file=None,
                        ai_endpoint='https://models.example.test/chat', ai_model='research')
    calls = []

    def rejected(_provider, message):
        calls.append(message)
        raise ai_provider.ProviderError('模型调用失败')

    monkeypatch.setattr(ai_provider.ModelProvider, 'generate', rejected)
    app = create_app(settings)
    with TestClient(app, base_url='http://127.0.0.1') as client:
        path = '/api/v1/ai'
        headers = {'Origin': 'http://127.0.0.1:5173', 'X-Workbench-Token': app.state.local_token}
        first = client.post(f'{path}/requests', json={'message': '准备后改变配置'}, headers=headers).json()
        first_action = f'{path}/requests/{first["id"]}'
        app.state.settings = settings.model_copy(update={'ai_api_key': SecretStr('new-dummy-key')})
        assert client.post(f'{first_action}/approve', headers=headers).status_code == 409
        app.state.settings = settings.model_copy(update={'ai_model': 'other-model'})
        assert client.post(f'{first_action}/approve', headers=headers).status_code == 409
        assert client.post(f'{first_action}/cancel', headers=headers).json()['status'] == 'cancelled'
        assert client.post(f'{first_action}/approve', headers=headers).status_code == 409
        assert calls == []
        second = client.post(f'{path}/requests', json={'message': '已确认的测试消息'}, headers=headers).json()
        second_action = f'{path}/requests/{second["id"]}'
        assert client.post(f'{second_action}/approve', headers=headers).status_code == 502
        assert client.post(f'{second_action}/approve', headers=headers).status_code == 409
        assert calls == [second['message']]
        audit = client.get(f'{path}/audit').json()['items']
        assert {item['id']: item['status'] for item in audit} == {first['id']: 'cancelled', second['id']: 'failed'}
    with engine.connect() as connection:
        assert connection.execute(select(requests.c.message)).scalars().all() == [None, None]


def test_provider_is_disabled_without_settings_and_rejects_invalid_transports(setup):
    _, url, _ = setup
    settings = Settings(database_url=url, jobs_enabled=False, _env_file=None)
    app = create_app(settings)
    with TestClient(app, base_url='http://localhost') as client:
        assert client.get('/api/v1/ai/capability').json()['enabled'] is False
        for endpoint in ('http://remote.example.test:8000/chat', 'https://example.test/chat?secret=x',
                         'https://user:pass@example.test/chat'):
            app.state.settings = settings.model_copy(update={'ai_endpoint': endpoint, 'ai_model': 'research'})
            assert client.get('/api/v1/ai/capability').json()['enabled'] is False


def test_slow_response_hits_total_deadline_and_is_never_resubmitted(setup):
    _, url, _ = setup
    stop = Event()
    called = Event()

    class SlowResponse(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers['Content-Length']))
            called.set()
            self.send_response(200)
            self.send_header('Content-Length', '1000')
            self.end_headers()
            try:
                # Data arrives continually, so a per-read socket timeout cannot end the request.
                until = time.monotonic() + ai_transport.DEADLINE_SECONDS + 4
                while time.monotonic() < until and not stop.wait(.05):
                    self.wfile.write(b' ')
                    self.wfile.flush()
            except OSError:
                return

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(('127.0.0.1', 0), SlowResponse) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            settings = Settings(database_url=url, jobs_enabled=False, _env_file=None, ai_model='local-test',
                                ai_endpoint=f'http://127.0.0.1:{server.server_port}/chat')
            app = create_app(settings)
            with TestClient(app, base_url='http://localhost') as client:
                headers = {'Origin': 'http://localhost:5173', 'X-Workbench-Token': app.state.local_token}
                prepared = client.post('/api/v1/ai/requests', json={'message': '模拟测试'}, headers=headers)
                assert prepared.status_code == 201
                identity = prepared.json()['id']
                target = f'/api/v1/ai/requests/{identity}/approve'
                assert not called.is_set()
                started = time.monotonic()
                response = client.post(target, headers=headers)
                assert time.monotonic() - started < ai_transport.DEADLINE_SECONDS + 2.5
                assert response.status_code == 502
                assert '超时' in response.json()['detail']['message']
                assert called.is_set()
                assert client.post(target, headers=headers).status_code == 409
                assert client.get('/api/v1/ai/audit').json()['items'][0]['status'] == 'failed'
        finally:
            stop.set()
            server.shutdown()
            thread.join(timeout=2)


def test_restart_preserves_uncertain_audit_and_requires_fresh_approval(setup, monkeypatch):
    engine, url, _ = setup
    settings = Settings(database_url=url, jobs_enabled=False, _env_file=None,
                        ai_endpoint='https://models.example.test/chat', ai_model='research')
    original = create_app(settings)
    root = '/api/v1/ai/requests'
    with TestClient(original, base_url='http://localhost') as client:
        headers = {'Origin': 'http://localhost:5173', 'X-Workbench-Token': original.state.local_token}
        pending = client.post(root, json={'message': '等待人工确认'}, headers=headers).json()['id']
        interrupted = client.post(root, json={'message': '等待模型返回'}, headers=headers).json()['id']
        change_pending(engine, interrupted, 'sending', ai_provider.ModelProvider(settings))

    attempts = []
    monkeypatch.setattr(ai_provider, '_APPROVAL_KEY', b'new-process-test-key')
    monkeypatch.setattr(ai_provider, 'run_transport', lambda *args: attempts.append(args))
    restarted = create_app(settings)
    with TestClient(restarted, base_url='http://localhost') as client:
        headers = {'Origin': 'http://localhost:5173', 'X-Workbench-Token': restarted.state.local_token}
        history = client.get('/api/v1/ai/audit').json()['items']
        assert {item['id']: item['status'] for item in history} == {pending: 'pending', interrupted: 'sending'}
        assert client.post(f'{root}/{pending}/approve', headers=headers).status_code == 409
        assert client.post(f'{root}/{interrupted}/approve', headers=headers).status_code == 409
        assert client.post(f'{root}/{pending}/cancel', headers=headers).status_code == 200
        assert attempts == []
