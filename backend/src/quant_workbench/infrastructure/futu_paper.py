"""Run one Futu OpenD A-share simulation operation in the transport child."""
from decimal import Decimal, InvalidOperation
import re

ENVIRONMENT = 'SIMULATE'
MARKET = 'CN'
ACCOUNT_ID = re.compile(r'[1-9][0-9]{0,23}')


def decimal_text(value):
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    return str(parsed) if parsed.is_finite() else None


def rows(result, sdk):
    status, frame = result
    if status != sdk.RET_OK:
        raise ValueError('OpenD operation rejected')
    return frame.to_dict('records')


def account_for(context, sdk, account_id):
    accounts = rows(context.get_acc_list(), sdk)
    candidates = [str(row.get('acc_id')) for row in accounts
                  if row.get('trd_env') == ENVIRONMENT
                  and isinstance(row.get('trdmarket_auth'), (list, tuple))
                  and MARKET in row['trdmarket_auth']
                  and row.get('acc_status') == 'ACTIVE'
                  and ACCOUNT_ID.fullmatch(str(row.get('acc_id')))]
    if account_id is not None:
        candidates = [item for item in candidates if item == account_id]
    if len(candidates) != 1 or any(
        str(row.get('acc_id')) == candidates[0] and row.get('trd_env') != ENVIRONMENT for row in accounts
    ):
        raise ValueError('Select one active CN simulation account')
    return candidates[0]


def opend_call(operation, port, account_id=None, order=None):
    if operation not in {'state', 'submit', 'cancel'}:
        raise ValueError('Unknown paper operation')
    if operation != 'state' or account_id is not None:
        if not isinstance(account_id, str) or not ACCOUNT_ID.fullmatch(account_id):
            raise ValueError('A bound simulation account ID is required')

    import futu as sdk

    if sdk.TrdEnv.SIMULATE != ENVIRONMENT or sdk.TrdMarket.CN != MARKET:
        raise ValueError('OpenD simulation environment is unavailable')
    context = sdk.OpenSecTradeContext(
        filter_trdmarket=MARKET, host='127.0.0.1', port=port,
        security_firm=sdk.SecurityFirm.FUTUSECURITIES,
    )
    try:
        account_id = account_for(context, sdk, account_id)
        paper = {'trd_env': ENVIRONMENT, 'acc_id': int(account_id)}
        if operation == 'submit':
            placed = rows(context.place_order(
                price=float(order['price']), qty=order['quantity'], code=order['symbol'],
                trd_side=sdk.TrdSide.BUY if order['side'] == 'buy' else sdk.TrdSide.SELL,
                order_type=sdk.OrderType.NORMAL, time_in_force=sdk.TimeInForce.DAY,
                remark=order['client_id'], **paper,
            ), sdk)
            return {'id': str(placed[0]['order_id'])}
        if operation == 'cancel':
            rows(context.modify_order(sdk.ModifyOrderOp.CANCEL, order, 0, 0, **paper), sdk)
            return {'id': order}
        info = rows(context.accinfo_query(currency=sdk.Currency.CNH, **paper), sdk)[0]
        positions = rows(context.position_list_query(**paper), sdk)
        orders = rows(context.order_list_query(**paper), sdk)
        return {
            'account_id': account_id, 'currency': 'CNY', 'equity': decimal_text(info.get('total_assets')),
            'cash': decimal_text(info.get('cash')), 'status': 'ACTIVE',
            'positions': [{'symbol': str(item['code']), 'quantity': decimal_text(item.get('qty')),
                           'market_value': decimal_text(item.get('market_val'))} for item in positions[:100]],
            'orders': [{
                'id': str(item['order_id']), 'symbol': str(item['code']), 'side': str(item['trd_side']).lower(),
                'status': str(item['order_status']), 'quantity': decimal_text(item.get('qty')),
                'filled_quantity': decimal_text(item.get('dealt_qty')), 'price': decimal_text(item.get('price')),
                'can_cancel': str(item['order_status']) in {'WAITING_SUBMIT', 'SUBMITTING', 'SUBMITTED', 'FILLED_PART'},
            } for item in orders[:100]],
        }
    finally:
        context.close()
