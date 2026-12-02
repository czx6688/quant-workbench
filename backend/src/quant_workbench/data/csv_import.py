import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from .contracts import LocalInstrument, LocalSpec, ResearchBar, ResearchDataset
from .csv_table import CsvTable, columns_for, parse_day, parse_symbol

REQUIRED = {'date', 'symbol', 'open', 'high', 'low', 'close', 'volume'}
COLUMNS = columns_for({
    'date': ('日期', '交易日期', '交易日', 'trade_date', 'trading_date'),
    'symbol': ('股票代码', '证券代码', '代码', 'ticker', 'ts_code', 'stock_code', '证券'),
    'open': ('开盘', '开盘价', 'open_price'),
    'high': ('最高', '最高价', 'high_price'),
    'low': ('最低', '最低价', 'low_price'),
    'close': ('收盘', '收盘价', 'close_price'),
    'volume': ('成交量(股)', 'volume_shares'),
    'volume_unlabeled': ('成交量',),
    'volume_lots': ('成交量(手)',),
    'amount': ('成交额', '成交金额', '成交额(元)', 'amount_cny'),
    'turnover_rate': ('换手率(%)', '换手率(百分比)', 'turnover_pct'),
    'turnover_unlabeled': ('换手率',),
    'suspended': ('停牌', '是否停牌', 'is_suspended'),
    'limit_up': ('涨停价', 'up_limit', 'upper_limit'),
    'limit_down': ('跌停价', 'down_limit', 'lower_limit'),
    'pre_close': ('昨收', '昨收价', '前收盘价', '前收盘', 'previous_close', 'prev_close'),
    'is_st': ('是否ST', 'ST标记', 'st'),
    'is_star_st': ('是否星ST', '是否*ST', '是否＊ST'),
    'name': ('名称', '简称', '证券简称', '股票简称', '证券名称'),
    'listing_session': ('上市交易日序号',),
    'no_limit': ('无涨跌幅限制',),
})
SHANGHAI_TIME = timezone(timedelta(hours=8))
ADJUSTED_FILENAME = re.compile(r'前复权|后复权|(?:^|[ ._-])(?:qfq|hfq)(?=$|[ ._-])', re.IGNORECASE)
VOLUME_FIELDS = {'volume', 'volume_lots', 'volume_unlabeled'}
TURNOVER_FIELDS = {'turnover_rate', 'turnover_unlabeled'}
TURNOVER_PRECISION = Decimal('0.00000001')
LOWER_PRICE_TOLERANCE = Decimal('0.98')
UPPER_PRICE_TOLERANCE = Decimal('1.02')


class UnknownVolumeUnit(ValueError):
    pass


def from_filename(filename: str) -> str | None:
    pattern = r'(?<![0-9])(?:(SH|SZ|BJ)[._-]?)?([0-9]{6})(?![0-9])(?:[._-]?(SH|SZ|BJ))?'
    candidates = set()
    for prefix, code, suffix in re.findall(pattern, filename.upper()):
        if prefix and suffix and prefix != suffix:
            continue
        try:
            candidates.add(parse_symbol(code + ('.' + (prefix or suffix) if prefix or suffix else '')))
        except ValueError:
            continue
    return next(iter(candidates)) if len(candidates) == 1 else None


def cents(value, *, allow_zero=False, max_value=Decimal('10000000')):
    number = Decimal(value)
    if not number.is_finite() or number < 0 or (not allow_zero and number == 0):
        raise ValueError('价格和成交额须为有效的元金额，行情价格必须大于 0')
    if number > max_value:
        raise ValueError('价格或成交额超出允许范围')
    scaled = number * 100
    if scaled != scaled.to_integral_value():
        raise ValueError('元金额最多两位小数')
    return int(scaled)


def shares_from_volume(value, field, *, infer_unit, low, high, amount, confirmed_unit):
    quantity = Decimal(value)
    if not quantity.is_finite() or not 0 <= quantity <= Decimal('1e17'):
        raise ValueError('成交量须为有限的非负数')
    multiplier = 100 if field == 'volume_lots' else 1
    evidence = None
    if infer_unit and quantity:
        if confirmed_unit is not None:
            multiplier = confirmed_unit
        else:
            average_cents = Decimal(amount) / quantity if amount else 0
            lower, upper = low * LOWER_PRICE_TOLERANCE, high * UPPER_PRICE_TOLERANCE
            plausible = [unit for unit in (1, 100) if lower * unit <= average_cents <= upper * unit]
            if len(plausible) != 1:
                raise UnknownVolumeUnit('无法确认成交量单位，请将表头写成成交量（股）或成交量（手）')
            evidence = multiplier = plausible[0]
    shares = quantity * multiplier
    if shares != shares.to_integral_value() or shares > Decimal('1e17'):
        raise ValueError('成交量必须能换算为非负整数股；手数写入 volume_lots 或 成交量（手）')
    return int(shares), multiplier, evidence


def parse_bar(row: dict[str, str], day: date, symbol: str, volume_field: str, infer_unit: bool,
              confirmed_unit: int | None = None) -> tuple[ResearchBar, int | None]:
    for flag in ('suspended', 'is_st', 'is_star_st', 'no_limit'):
        if row.get(flag) and row[flag] not in ('0', '1'):
            raise ValueError(flag + ' 只能为 0 或 1')
    up, down = (cents(row[key], allow_zero=True) if row.get(key) else None for key in ('limit_up', 'limit_down'))
    if (up is None) != (down is None) or (up == 0) != (down == 0) or (up and down and up < down):
        raise ValueError('涨跌停价必须成对填写，均为 0 表示当日无涨跌幅限制')
    listing = row.get('listing_session')
    if listing and (not listing.isascii() or not listing.isdigit() or int(listing) < 1):
        raise ValueError('listing_session 必须为上市以来实际交易日序号，正整数')
    flags = (row.get('is_st'), row.get('is_star_st'))
    is_st = ('1' in flags) if any(flags) else ('ST' in row['name'].upper() if row.get('name') else None)
    close = cents(row['close'])
    amount = cents(row['amount'], allow_zero=True, max_value=Decimal('1e15')) if row.get('amount') else None
    # This export uses zero open/high/low for halted sessions with a recorded close.
    halted_export = (infer_unit and amount == 0 and Decimal(row[volume_field]) == 0
                     and all(Decimal(row[key]) == 0 for key in ('open', 'high', 'low')))
    opening, high, low = (close,) * 3 if halted_export else tuple(cents(row[key]) for key in ('open', 'high', 'low'))
    volume, multiplier, evidence = shares_from_volume(
        row[volume_field], volume_field, infer_unit=infer_unit, low=low, high=high, amount=amount,
        confirmed_unit=confirmed_unit,
    )
    raw_turnover = row.get('turnover_rate') or row.get('turnover_unlabeled')
    turnover = None
    if raw_turnover:
        turnover = Decimal(raw_turnover.removesuffix('%').strip())
        if not turnover.is_finite() or turnover < 0:
            raise ValueError('换手率须为有限的非负数')
        if infer_unit and row.get('turnover_unlabeled') and not raw_turnover.endswith('%'):
            # Files quoted in shares use a fraction. Files quoted in lots use percentage points.
            if multiplier == 1:
                turnover = (turnover * 100).normalize()
        rounded = turnover.quantize(TURNOVER_PRECISION, rounding=ROUND_HALF_UP)
        if rounded != turnover:
            turnover = rounded
    bar = ResearchBar(
        symbol=symbol, trade_date=day, available_at=datetime.combine(day, time(16), SHANGHAI_TIME),
        open_cents=opening, high_cents=high, low_cents=low, close_cents=close,
        volume_shares=volume, suspended=halted_export or row.get('suspended') == '1',
        limit_up_cents=up, limit_down_cents=down,
        pre_close_cents=cents(row['pre_close']) if row.get('pre_close') else None,
        is_st=is_st, listing_session=int(listing) if listing else None, no_limit=row.get('no_limit') == '1',
        amount_cents=amount,
        turnover_rate=turnover,
    )
    if up and not down <= bar.low_cents <= bar.high_cents <= up:
        raise ValueError('最高/最低价超出提供的涨跌停价范围')
    return bar, evidence


def parse_csv(text: str, filename: str = '', *, allow_one_day: bool = False) -> ResearchDataset:
    if ADJUSTED_FILENAME.search(filename):
        raise ValueError('回测行情请导入不复权文件；前复权和后复权文件不能作为成交价格')
    table = CsvTable(text, COLUMNS)
    inferred = from_filename(filename) if 'symbol' not in table.columns else None
    missing = REQUIRED - table.columns - ({'symbol'} if inferred else set())
    volumes = VOLUME_FIELDS & table.columns
    if volumes:
        if len(volumes) != 1:
            raise ValueError('成交量只能提供一列')
        missing.discard('volume')
    if missing:
        fields = '、'.join(sorted(missing))
        raise ValueError(f'第 {table.leading + 1} 行缺少行情列 {fields}；证券代码可从标准文件名推断')
    if TURNOVER_FIELDS <= table.columns:
        raise ValueError('换手率只能提供一列')
    volume_field = next(iter(volumes))
    infer_unit = volume_field == 'volume_unlabeled' and {'amount', 'is_st', 'is_star_st', 'turnover_unlabeled'} <= table.columns
    bars = []
    unresolved = []
    units: dict[str, set[int]] = {}
    names = {}
    seen = set()
    today = datetime.now(SHANGHAI_TIME).date()
    for line, row in table.rows():
        try:
            day = parse_day(row['date'])
            if not date(1990, 1, 1) <= day <= today:
                raise ValueError('日期须在 1990 年至系统今天之间')
            symbol = inferred or parse_symbol(row['symbol'])
            if symbol.startswith('SYN'):
                raise ValueError('行情 CSV 须使用 A 股证券代码')
            if (day, symbol) in seen:
                raise ValueError('同一日期和证券重复')
            seen.add((day, symbol))
            if row.get('name') and (symbol not in names or day > names[symbol][0]):
                names[symbol] = day, row['name']
            if len(seen) > 100000:
                raise ValueError('单次最多导入 100000 行，请拆分文件')
            try:
                bar, evidence = parse_bar(row, day, symbol, volume_field, infer_unit)
            except UnknownVolumeUnit:
                unresolved.append((line, row, day, symbol))
                continue
            bars.append(bar)
            if evidence is not None:
                units.setdefault(symbol, set()).add(evidence)
        except (ValueError, InvalidOperation, OverflowError) as error:
            raise ValueError(f'第 {line} 行：{error}') from error
    for line, row, day, symbol in unresolved:
        confirmed = units.get(symbol, set())
        try:
            bar, _ = parse_bar(row, day, symbol, volume_field, infer_unit,
                               confirmed_unit=next(iter(confirmed)) if len(confirmed) == 1 else None)
            bars.append(bar)
        except (ValueError, InvalidOperation, OverflowError) as error:
            raise ValueError(f'第 {line} 行：{error}') from error
    days = sorted({bar.trade_date for bar in bars})
    symbols = sorted({bar.symbol for bar in bars})
    if not days or (len(days) < 2 and not allow_one_day):
        raise ValueError('至少需要两个交易日')
    return ResearchDataset(
        spec=LocalSpec(start=days[0], sessions=len(days), instruments=len(symbols)),
        instruments=tuple(LocalInstrument(symbol=s, name=names.get(s, (None, s))[1], exchange=s.split('.')[0]) for s in symbols),
        calendar=tuple(days), bars=tuple(sorted(bars, key=lambda bar: (bar.trade_date, bar.symbol))),
    )
