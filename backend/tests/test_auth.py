from alembic import command
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from quant_workbench.config import Settings
from quant_workbench.infrastructure import auth
from quant_workbench.infrastructure.database import build_engine
from quant_workbench.main import create_app
from test_foundation import migration_config

BASE = 'http://localhost'
ORIGIN = {'Origin': BASE + ':5173'}
API = '/api/v1'
AUTH = API + '/auth'
DEFAULT = {'username': 'admin', 'password': '123456'}
STRONG = '量化工作台 example safe passphrase'


@pytest.fixture
def settings(tmp_path):
    url = f"sqlite:///{(tmp_path / 'auth.db').as_posix()}"
    command.upgrade(migration_config(url), 'head')
    return Settings(database_url=url, jobs_enabled=False, _env_file=None)


def sign_in(client, credentials=DEFAULT, origin=ORIGIN):
    return client.post(f'{AUTH}/login', json=credentials, headers=origin)


def change(client, current='123456', new=STRONG, origin=ORIGIN):
    return client.post(f'{AUTH}/password', json={'current_password': current, 'new_password': new}, headers=origin)


def test_bootstrap_opens_workspace_and_optional_password_change_retires_cookie(settings):
    app = create_app(settings)
    ended = []
    app.state.on_auth_session_end = ended.append
    with TestClient(app, base_url=BASE) as client:
        assert client.get(f'{API}/health/ready').status_code == 200
        assert client.get(f'{AUTH}/status').json()['username'] is None
        assert client.get(f'{API}/openapi.json').status_code == 401
        assert client.get(f'{API}/datasets').status_code == 401
        assert client.post(f'{API}/datasets/import-csv', headers=ORIGIN | {'X-Workbench-Token': app.state.local_token}).status_code == 401
        assert sign_in(client, origin={}).status_code == 403
        assert sign_in(client, origin={'Origin': 'https://other.example'}).status_code == 403
        response = sign_in(client)
        assert response.status_code == 200
        assert response.json()['password_change_required'] is False
        cookie = response.cookies[auth.COOKIE_NAME]
        header = response.headers['set-cookie']
        assert 'HttpOnly' in header and 'SameSite=strict' in header and 'Path=/api' in header
        assert 'no-store' == response.headers['cache-control']
        assert cookie not in response.text
        assert client.get(f'{API}/datasets').status_code == 200
        assert client.get(f'{API}/session').status_code == 200
        assert client.get(f'{API}/openapi.json').status_code == 200
        assert change(client, origin={}).status_code == 403
        invalid = client.post(f'{AUTH}/password', json={'current_password': 'never-echo-me', 'new_password': 42}, headers=ORIGIN)
        assert invalid.status_code == 422
        assert 'never-echo-me' not in invalid.text
        assert change(client, new=' ').status_code == 422
        assert change(client, new='prefix\x00suffix').status_code == 422
        evidence = change(client)
        assert evidence.status_code == 200
        assert evidence.json()['password_change_required'] is False
        new_cookie = evidence.cookies[auth.COOKIE_NAME]
        assert new_cookie != cookie and ended == [auth.token_digest(cookie)]
        assert client.get(f'{API}/datasets').status_code == 200
        assert client.get(f'{API}/openapi.json').status_code == 200
        assert client.get(f'{API}/datasets', headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
        assert client.get(f'{API}/session', headers={'Origin': 'https://other.example'}).status_code == 403
        assert client.get(f'{API}/session').status_code == 200
        assert client.get(f'{API}/datasets', headers={'Cookie': f'{auth.COOKIE_NAME}={cookie}'}).status_code == 401
        with app.state.engine.connect() as connection:
            record = connection.execute(select(auth.users)).mappings().one()
            assert record['password_hash'].startswith('scrypt-v1$')
            assert STRONG not in record['password_hash'] and '123456' != record['password_hash']
            assert connection.execute(select(auth.sessions.c.id)).scalar_one() == auth.token_digest(new_cookie)
        assert client.post(f'{AUTH}/logout', json={}, headers=ORIGIN).status_code == 200
        assert ended == [auth.token_digest(cookie), auth.token_digest(new_cookie)]
        assert client.get(f'{API}/datasets', headers={'Cookie': f'{auth.COOKIE_NAME}={new_cookie}'}).status_code == 401


def test_username_character_allowlist_and_short_and_long_passwords(settings):
    with TestClient(create_app(settings), base_url=BASE) as client:
        for username in ('admin!', ' admin', 'admin\n', '管理'):
            invalid = sign_in(client, {'username': username, 'password': 'redact-this-password'})
            assert invalid.status_code == 422
            assert 'redact-this-password' not in invalid.text
        assert sign_in(client).status_code == 200
        assert change(client, new='a').status_code == 200
        assert sign_in(client, {'username': 'admin', 'password': 'a'}).status_code == 200
        long_password = '密码!' * 2000
        assert change(client, current='a', new=long_password).status_code == 200
        assert sign_in(client, {'username': 'admin', 'password': long_password}).status_code == 200


def test_password_change_revokes_all_prior_sessions_and_expiry_survives_restart(settings, monkeypatch):
    current = [10_000]
    monkeypatch.setattr(auth, 'clock', lambda: current[0])
    app = create_app(settings)
    with TestClient(app, base_url=BASE) as browser:
        yield_cookie = sign_in(browser).cookies[auth.COOKIE_NAME]
        browser.cookies.clear()
        assert sign_in(browser).status_code == 200
        new_cookie = change(browser).cookies[auth.COOKIE_NAME]
        assert browser.get(f'{API}/datasets', headers={'Cookie': f'{auth.COOKIE_NAME}={yield_cookie}'}).status_code == 401

    with TestClient(create_app(settings), base_url=BASE, cookies={auth.COOKIE_NAME: new_cookie}) as restarted:
        assert restarted.get(f'{API}/datasets').status_code == 200
        current[0] += auth.SESSION_SECONDS
        assert restarted.get(f'{API}/datasets').status_code == 401
        assert restarted.get(f'{AUTH}/status').json()['username'] is None
        assert sign_in(restarted).status_code == 401
        assert sign_in(restarted, {'username': 'admin', 'password': STRONG}).status_code == 200


def test_failed_login_rate_limit_is_persistent(settings, monkeypatch):
    current = [20_000]
    monkeypatch.setattr(auth, 'clock', lambda: current[0])
    with TestClient(create_app(settings), base_url=BASE) as client:
        for attempt in range(auth.MAX_FAILURES):
            response = sign_in(client, {'username': f'unknown{attempt}', 'password': 'incorrect'})
            assert response.status_code == (429 if attempt == auth.MAX_FAILURES - 1 else 401)
    with TestClient(create_app(settings), base_url=BASE) as restarted:
        blocked = sign_in(restarted)
        assert blocked.status_code == 429
        assert blocked.headers['retry-after'] == str(auth.LOCK_SECONDS)
        current[0] += auth.LOCK_SECONDS
        assert sign_in(restarted).status_code == 200


def test_auth_migration_preserves_existing_database_and_uses_per_database_salt(tmp_path):
    hashes = []
    for i in range(2):
        db = f"sqlite:///{(tmp_path / f'old-{i}.db').as_posix()}"
        migration = migration_config(db)
        command.upgrade(migration, '0011_paper_replay')
        command.upgrade(migration, 'head')
        engine = build_engine(db)
        try:
            with engine.connect() as connection:
                hashes.append(connection.execute(select(auth.users.c.password_hash)).scalar_one())
        finally:
            engine.dispose()
    assert hashes[0] != hashes[1]
    assert all(auth.verify_password(DEFAULT['password'], encoded) for encoded in hashes)
