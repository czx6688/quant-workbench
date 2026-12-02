"""Session-scoped simulated broker connections, with one-use order approval."""
from dataclasses import dataclass, field
from decimal import Decimal
from importlib.util import find_spec
import re
from threading import Lock, Timer
from time import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr

from quant_workbench.api.backtests import guarded, require_local_write
from quant_workbench.data.contracts import Contract
from quant_workbench.infrastructure.futu_paper import decimal_text
from quant_workbench.infrastructure.vendor_transport import vendor_call

router = APIRouter(prefix='/api/v1/broker-paper', tags=['broker paper trading'])
ALPACA_SYMBOL = re.compile(r'[A-Z]{1,6}(?:[.-][A-Z]{1,3})?')
FUTU_SYMBOL = re.compile(r'(SH|SZ)\.[0-9]{6}')
FUTU_ID = re.compile(r'[0-9]{1,24}')


class Connect(Contract):
    provider: Literal['futu', 'alpaca']
    port: int = Field(default=11111, ge=1024, le=65535)
    key_id: SecretStr = SecretStr('')
    secret: SecretStr = SecretStr('')


class LimitOrder(Contract):
    symbol: str = Field(min_length=1, max_length=12)
    side: Literal['buy', 'sell']
    quantity: int = Field(strict=True, ge=1, le=100000)
    price: Decimal = Field(gt=0, max_digits=9, decimal_places=2)


class Approve(Contract):
    approval_id: UUID


class Cancel(Contract):
    order_id: str = Field(min_length=1, max_length=40)


@dataclass
class Connection:
    provider: str
    expires: float
    paper_id: str
    port: int
    key_id: str = field(default='', repr=False)
    secret: str = field(default='', repr=False)
    pending: dict | None = None


class BrokerConnections:
    def __init__(self):
        self.lock = Lock()
        self.items: dict[str, Connection] = {}
        self.connecting: dict[str, object] = {}
        self.expiry: dict[str, Timer] = {}

    def remove(self, session_id):
        self.items.pop(session_id, None)
        self.connecting.pop(session_id, None)
        timer = self.expiry.pop(session_id, None)
        if timer is not None:
            timer.cancel()

    def put(self, session_id, connection):
        previous = self.expiry.pop(session_id, None)
        if previous is not None:
            previous.cancel()
        self.items[session_id] = connection
        timer = Timer(max(0, connection.expires - time()), self.forget, args=(session_id,))
        timer.daemon = True
        self.expiry[session_id] = timer
        timer.start()

    def prune(self):
        for identity in tuple(self.items):
            if self.items[identity].expires <= time():
                self.remove(identity)

    def forget(self, session_id):
        with self.lock:
            self.remove(session_id)

    def close(self):
        with self.lock:
            for identity in self.items.keys() | self.connecting.keys():
                self.remove(identity)

    def lookup(self, session_id):
        self.prune()
        connection = self.items.get(session_id)
        if connection is None:
            raise HTTPException(409, detail={'message': '请先连接券商模拟账户'})
        return connection


def session_store(request):
    return request.app.state.broker_connections, request.state.auth_session


def alpaca_call(connection, method, path, body=None):
    result = vendor_call('alpaca-paper', method, path, connection.key_id, connection.secret, body)
    if result['status'] in (401, 403):
        raise ValueError('Alpaca 模拟凭据无效，或账户缺少权限')
    if result['status'] == 429:
        raise ValueError('券商接口达到频次限制，请稍后再试')
    if result['status'] not in (200, 201, 202, 204):
        raise ValueError('模拟券商拒绝请求，请检查账户及订单列表')
    return result['data']


def alpaca_order(item):
    return {'id': item['id'], 'symbol': item['symbol'], 'side': item['side'], 'status': item['status'],
            'quantity': decimal_text(item.get('qty')), 'filled_quantity': decimal_text(item.get('filled_qty')),
            'price': decimal_text(item.get('limit_price')),
            'can_cancel': item['status'] in {'new', 'accepted', 'partially_filled', 'pending_new', 'held'}}


def broker_state(connection):
    if connection.provider == 'futu':
        return vendor_call('futu-paper', 'state', connection.port, connection.paper_id or None)
    account = alpaca_call(connection, 'GET', '/v2/account')
    if connection.paper_id and connection.paper_id != account['id']:
        raise ValueError('模拟账户已变更，请重新连接')
    positions = alpaca_call(connection, 'GET', '/v2/positions')
    orders = alpaca_call(connection, 'GET', '/v2/orders?status=all&limit=50')
    return {
        'account_id': account['id'], 'currency': account.get('currency', 'USD'),
        'status': 'BLOCKED' if account.get('trading_blocked') else account['status'],
        'cash': decimal_text(account.get('cash')), 'equity': decimal_text(account.get('equity')),
        'positions': [{'symbol': item['symbol'], 'quantity': decimal_text(item.get('qty')),
                       'market_value': decimal_text(item.get('market_value'))} for item in positions[:100]],
        'orders': [alpaca_order(order) for order in orders[:50]],
    }


def public_state(connection, state):
    return state | {'provider': connection.provider, 'account_id': state['account_id'][-8:]}


def provider_operation(action):
    try:
        return action()
    except (TypeError, KeyError, IndexError):
        raise ValueError('券商返回的数据不完整，请先在券商端检查模拟账户') from None


@router.get('/options')
def options():
    return {'futu_sdk': find_spec('futu') is not None}


@router.post('/connect', dependencies=[Depends(require_local_write)])
def connect(body: Connect, request: Request):
    store, session = session_store(request)

    def read():
        key_id, secret = body.key_id.get_secret_value().strip(), body.secret.get_secret_value().strip()
        if body.provider == 'alpaca' and (not re.fullmatch(r'[A-Za-z0-9]{8,100}', key_id)
                                           or not re.fullmatch(r'[A-Za-z0-9+/=_-]{8,256}', secret)):
            raise ValueError('请填写 Alpaca Paper 的 Key ID 和 Secret Key')
        if body.provider == 'futu' and find_spec('futu') is None:
            raise ValueError('后端尚未安装富途官方 Python SDK')
        connection = Connection(body.provider, session.expires_at, '', body.port,
                                key_id if body.provider == 'alpaca' else '',
                                secret if body.provider == 'alpaca' else '')
        marker = object()
        with store.lock:
            store.connecting[session.id] = marker
        try:
            state = provider_operation(lambda: broker_state(connection))
            connection.paper_id = state['account_id']
            with store.lock:
                store.prune()
                if store.connecting.get(session.id) is not marker or session.expires_at <= time():
                    raise HTTPException(409, detail={'message': '连接已失效，请重新连接模拟账户'})
                store.put(session.id, connection)
            return public_state(connection, state)
        finally:
            with store.lock:
                if store.connecting.get(session.id) is marker:
                    del store.connecting[session.id]

    return guarded(read)


@router.get('/state')
def state(request: Request):
    store, session = session_store(request)
    with store.lock:
        store.prune()
        connection = store.items.get(session.id)
    if connection is None:
        return None
    return guarded(lambda: provider_operation(lambda: public_state(connection, broker_state(connection))))


@router.post('/disconnect', dependencies=[Depends(require_local_write)])
def disconnect(request: Request):
    store, session = session_store(request)
    store.forget(session.id)
    return {'connected': False}


@router.post('/orders/preview', dependencies=[Depends(require_local_write)])
def preview(body: LimitOrder, request: Request):
    store, session = session_store(request)
    with store.lock:
        connection = store.lookup(session.id)
        rule = ALPACA_SYMBOL if connection.provider == 'alpaca' else FUTU_SYMBOL
        if not rule.fullmatch(body.symbol):
            raise HTTPException(422, detail={'message': '证券代码与模拟市场不匹配'})
        if connection.provider == 'futu' and body.side == 'buy' and body.quantity % 100:
            raise HTTPException(422, detail={'message': '富途 A 股模拟买入数量须为 100 股的整数倍'})
        approval = {'approval_id': str(uuid4()), 'symbol': body.symbol, 'side': body.side,
                    'quantity': body.quantity, 'price': str(body.price), 'provider': connection.provider}
        connection.pending = approval | {'expires': time() + 120}
        return approval


@router.post('/orders/submit', dependencies=[Depends(require_local_write)])
def submit(body: Approve, request: Request):
    store, session = session_store(request)
    with store.lock:
        connection = store.lookup(session.id)
        order = connection.pending
        if not order or order['expires'] <= time() or order['approval_id'] != str(body.approval_id):
            raise HTTPException(409, detail={'message': '订单确认已过期或已使用，请先核对券商订单'})
        connection.pending = None

    def send():
        if connection.provider == 'futu':
            return vendor_call('futu-paper', 'submit', connection.port, connection.paper_id,
                               order | {'client_id': order['approval_id']})
        account = alpaca_call(connection, 'GET', '/v2/account')
        if account['id'] != connection.paper_id or account['status'] != 'ACTIVE' or account.get('trading_blocked'):
            raise ValueError('模拟账户已变更或暂不能交易')
        return alpaca_order(alpaca_call(connection, 'POST', '/v2/orders', {
            'symbol': order['symbol'], 'side': order['side'], 'qty': str(order['quantity']),
            'type': 'limit', 'limit_price': order['price'], 'time_in_force': 'day',
            'client_order_id': order['approval_id'],
        }))

    return guarded(lambda: provider_operation(send))


@router.post('/orders/cancel', dependencies=[Depends(require_local_write)])
def cancel(body: Cancel, request: Request):
    store, session = session_store(request)
    with store.lock:
        connection = store.lookup(session.id)

    def send():
        if connection.provider == 'futu':
            if not FUTU_ID.fullmatch(body.order_id):
                raise ValueError('订单标识无效')
            return vendor_call('futu-paper', 'cancel', connection.port, connection.paper_id, body.order_id)
        order_id = str(UUID(body.order_id))
        account = alpaca_call(connection, 'GET', '/v2/account')
        if account['id'] != connection.paper_id:
            raise ValueError('模拟账户已变更，请重新连接')
        alpaca_call(connection, 'DELETE', '/v2/orders/' + order_id)
        return {'id': order_id}

    return guarded(lambda: provider_operation(send))
