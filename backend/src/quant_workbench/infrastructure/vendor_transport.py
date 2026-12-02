"""Bounded transport for explicitly configured vendor calls."""
import json
import os
from contextlib import redirect_stdout
from pathlib import Path
import re
import subprocess
import sys
from threading import BoundedSemaphore
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

TUSHARE_URL = 'https://api.tushare.pro'
ALPACA_PAPER_URL = 'https://paper-api.alpaca.markets'
ALPACA_PAPER_ROUTES = {
    ('GET', '/v2/account'), ('GET', '/v2/positions'),
    ('GET', '/v2/orders?status=all&limit=50'), ('POST', '/v2/orders'),
}
ORDER_PATH = re.compile(r'/v2/orders/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
RESPONSE_LIMIT = 8 * 1024 * 1024
_CAPACITY = BoundedSemaphore(6)


class VendorUnavailable(ValueError):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def https_call(url, method, headers, body):
    if url != TUSHARE_URL or method != 'POST':
        raise ValueError('Invalid vendor route')
    return _request_json(TUSHARE_URL, method, headers, body)


def alpaca_paper_call(method, path, key_id, secret, body):
    if (method, path) not in ALPACA_PAPER_ROUTES and not (method == 'DELETE' and ORDER_PATH.fullmatch(path)):
        raise ValueError('Invalid Alpaca paper route')
    return _request_json(ALPACA_PAPER_URL + path, method, {
        'APCA-API-KEY-ID': key_id, 'APCA-API-SECRET-KEY': secret,
        'Content-Type': 'application/json',
    }, body)


def _request_json(url, method, headers, body):
    payload = json.dumps(body, allow_nan=False).encode() if body is not None else None
    req = Request(url, data=payload, method=method, headers={'Accept': 'application/json', **headers})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=8) as response:
            status = response.status
            data = response.read(RESPONSE_LIMIT + 1)
    except HTTPError as error:
        error.close()
        return {'status': error.code, 'data': None}
    if len(data) > RESPONSE_LIMIT:
        raise ValueError('Vendor response limit exceeded')
    return {'status': status, 'data': json.loads(data) if data else None}


def vendor_call(kind, *args):
    """Use a child deadline including connection, response and any SDK startup."""
    if not _CAPACITY.acquire(blocking=False):
        raise VendorUnavailable('接口请求较多，请稍后再试')
    isolated = ['-I', '-B'] if kind == 'futu-paper' else ['-I', '-S', '-B']
    environment = {name: os.environ[name] for name in (
        'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'HOME', 'USERPROFILE', 'APPDATA',
        'LOCALAPPDATA', 'SSL_CERT_FILE', 'SSL_CERT_DIR',
    ) if name in os.environ}
    try:
        result = subprocess.run(
            [sys.executable, *isolated, str(Path(__file__).resolve())],
            input=json.dumps([kind, args], allow_nan=False).encode(),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=environment,
            timeout=12, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
        )
        if result.returncode or len(result.stdout) > RESPONSE_LIMIT * 2:
            raise VendorUnavailable('接口调用失败，请检查服务、凭据及连接配置')
        return json.loads(result.stdout)
    except subprocess.TimeoutExpired:
        raise VendorUnavailable('接口响应超时，请从接口页面核对状态后重试') from None
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise VendorUnavailable('接口连接失败，请稍后重试') from None
    finally:
        _CAPACITY.release()


def main():
    try:
        kind, args = json.load(sys.stdin)
        if kind == 'futu-paper':
            with open(os.devnull, 'w') as discard, redirect_stdout(discard):
                from quant_workbench.infrastructure.futu_paper import opend_call
                result = opend_call(*args)
        elif kind == 'https':
            result = https_call(*args)
        elif kind == 'alpaca-paper':
            result = alpaca_paper_call(*args)
        else:
            return 1
        sys.stdout.write(json.dumps(result, ensure_ascii=True, allow_nan=False))
    except Exception:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
