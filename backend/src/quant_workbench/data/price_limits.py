"""Versioned daily A-share price bands. See docs/batch-import.md for primary sources."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

VERSION = 'a-share-bands-2026-07-06-v1'


def board(symbol):
    exchange, code = symbol.split('.')
    if exchange == 'BJ':
        return 'bse'
    if exchange == 'SH' and code.startswith('688'):
        return 'star'
    if exchange == 'SZ' and code.startswith(('300', '301')):
        return 'chinext'
    if (exchange == 'SH' and code.startswith('60')) or (exchange == 'SZ' and code.startswith('00')):
        return 'main'
    raise ValueError(f'{symbol} 不是当前支持的 A 股代码，不能推断涨跌幅规则')


def price_band(symbol, day, previous_close, *, is_st=False, listing_session=None, no_limit=False):
    market = board(symbol)
    earliest = {'main':date(1996,12,16),'star':date(2019,7,22),'chinext':date(2009,10,30),'bse':date(2021,11,15)}[market]
    if day < earliest:
        raise ValueError(f'{symbol} {day} 超出已实现的历史涨跌幅规则区间')
    if no_limit:
        return 0, 0
    if listing_session is not None:
        registered = market in ('star','bse') or (market == 'chinext' and day >= date(2020,8,24)) or (market == 'main' and day >= date(2023,4,10))
        if registered and listing_session <= (1 if market=='bse' else 5):
            return 0, 0
        if not registered and listing_session == 1:
            raise ValueError('旧制 IPO 首日规则尚未实现，不能按普通交易日推算')
    if previous_close is None:
        return None, None  # First imported row is warm-up, never invent yesterday's close.
    if market == 'bse':
        ratio = Decimal('.30')
    elif market == 'star' or (market == 'chinext' and day >= date(2020,8,24)):
        ratio = Decimal('.20')
    elif is_st and day < date(2026,7,6):
        ratio = Decimal('.05')
    else:
        ratio = Decimal('.10')
    rounding = lambda value: int(value.to_integral_value(rounding=ROUND_HALF_UP))
    up = max(previous_close+1, rounding(Decimal(previous_close)*(1+ratio)))
    down = max(1, min(previous_close-1, rounding(Decimal(previous_close)*(1-ratio))))
    return up, down
