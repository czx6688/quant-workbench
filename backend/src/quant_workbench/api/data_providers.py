from concurrent.futures import ThreadPoolExecutor
from csv import DictWriter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from io import StringIO
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import Field, SecretStr, model_validator

from quant_workbench.api.backtests import guarded, require_local_write
from quant_workbench.api.integrations import mark_tushare_imported
from quant_workbench.data.contracts import Contract
from quant_workbench.data.csv_import import parse_csv
from quant_workbench.data.financial_data import FinancialObservation
from quant_workbench.infrastructure.datasets import DatasetRepository
from quant_workbench.infrastructure.financial_data import FinancialRepository
from quant_workbench.infrastructure.vendor_transport import TUSHARE_URL, VendorUnavailable, vendor_call

router = APIRouter(prefix='/api/v1/data-providers', tags=['paid data'])
SHANGHAI = timezone(timedelta(hours=8))
CODE = re.compile(r'(SH|SZ|BJ)\.[0-9]{6}')
DAILY = ('ts_code', 'trade_date', 'open', 'high', 'low', 'close', 'pre_close', 'vol', 'amount')
BASIC = {
    'pe_ttm': ('pe', 1), 'pb': ('pb', 1), 'ps_ttm': ('ps', 1),
    'turnover_rate': ('turnover_rate', 1), 'total_mv': ('market_cap', 10000),
    'circ_mv': ('float_market_cap', 10000), 'dv_ttm': ('dividend_yield', 1),
    'total_share': ('total_shares', 10000), 'float_share': ('float_shares', 10000),
}
REPORT = {
    'eps': ('eps', 1), 'bps': ('bps', 1), 'roe': ('roe', 1), 'roa': ('roa', 1),
    'grossprofit_margin': ('gross_margin', 1), 'netprofit_margin': ('net_margin', 1),
    'debt_to_assets': ('debt_to_assets', 1), 'or_yoy': ('revenue_growth', 1),
    'netprofit_yoy': ('net_profit_growth', 1),
}


class FetchSpec(Contract):
    token: SecretStr
    dataset: Literal['daily', 'daily_basic', 'fina_indicator']
    symbols: tuple[str, ...] = Field(min_length=1, max_length=10)
    start: date
    end: date
    snapshot: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')

    @model_validator(mode='after')
    def validate_scope(self):
        token = self.token.get_secret_value()
        if not 8 <= len(token) <= 512 or not token.isascii() or not token.isprintable() or any(c.isspace() for c in token):
            raise ValueError('请填写有效的 Tushare Pro Token')
        if len(set(self.symbols)) != len(self.symbols) or any(not CODE.fullmatch(code) for code in self.symbols):
            raise ValueError('请填写不同的标准证券代码，如 SH.600000 或 SZ.000001')
        if (self.start < date(1990, 1, 1) or self.start > self.end
                or self.end > datetime.now(SHANGHAI).date() or (self.end - self.start).days > 5 * 366):
            raise ValueError('单次下载最多覆盖五年，请核对起止日期')
        if self.dataset != 'daily' and not self.snapshot:
            raise ValueError('请先选择要绑定的日线快照')
        return self


def fetch_rows(spec, symbol):
    market, ticker = symbol.split('.')
    fields = DAILY
    if spec.dataset == 'daily_basic':
        fields = ('ts_code', 'trade_date', *BASIC)
    if spec.dataset == 'fina_indicator':
        fields = ('ts_code', 'ann_date', 'end_date', *REPORT)
    response = vendor_call('https', TUSHARE_URL, 'POST', {'Content-Type': 'application/json'}, {
        'api_name': spec.dataset, 'token': spec.token.get_secret_value(),
        'params': {'ts_code': f'{ticker}.{market}', 'start_date': spec.start.strftime('%Y%m%d'),
                   'end_date': spec.end.strftime('%Y%m%d')},
        'fields': ','.join(fields),
    })
    if response['status'] in (401, 403, 429):
        raise ValueError('Tushare 鉴权失败或达到接口频次限制')
    raw = response['data']
    if response['status'] != 200 or not isinstance(raw, dict) or raw.get('code') != 0:
        raise ValueError('Tushare 请求未成功，请检查 Token、积分权限及日期')
    nested = raw.get('data') or {}
    if not isinstance(nested, dict) or not isinstance(nested.get('fields'), list) or not isinstance(nested.get('items'), list):
        raise ValueError('Tushare 响应缺少数据字段')
    names, items = nested['fields'], nested['items']
    limit = 100 if spec.dataset == 'fina_indicator' else 6000
    if len(items) >= limit:
        raise ValueError('接口返回达到单次上限，请缩短日期范围以避免漏行')
    if not items:
        raise ValueError(f'{symbol} 所选日期内无可用数据，未导入本批数据')
    if (any(not isinstance(name, str) for name in names) or len(set(names)) != len(names)
            or not set(fields) <= set(names)):
        raise ValueError('Tushare 返回了缺失或重复的字段')
    if any(not isinstance(row, list) or len(row) != len(names) for row in items):
        raise ValueError('Tushare 返回的数据列数不一致')
    rows = [dict(zip(names, row)) for row in items]
    date_field = 'end_date' if spec.dataset == 'fina_indicator' else 'trade_date'
    if any(row['ts_code'] != f'{ticker}.{market}' for row in rows):
        raise ValueError('接口返回了与请求不一致的证券')
    if any(not spec.start <= day(row[date_field]) <= spec.end for row in rows):
        raise ValueError('接口返回了超出所选范围的日期')
    return symbol, rows


def number(value, multiplier=1):
    try:
        result = Decimal(str(value)) * multiplier
    except InvalidOperation:
        raise ValueError('接口返回了无法识别的数值') from None
    if not result.is_finite():
        raise ValueError('接口返回了非有限数值')
    return result


def day(value):
    if isinstance(value, str) and re.fullmatch(r'[0-9]{8}', value):
        try:
            return date(int(value[:4]), int(value[4:6]), int(value[6:]))
        except ValueError:
            pass
    raise ValueError('接口返回了无法识别的日期')


def quote_csv(groups):
    result = StringIO(newline='')
    fields = ['symbol', 'trade_date', 'open', 'high', 'low', 'close', 'pre_close', 'volume', 'amount']
    writer = DictWriter(result, fields)
    writer.writeheader()
    for symbol, rows in groups:
        for row in rows:
            volume = number(row['vol'], 100)
            if volume != volume.to_integral_value():
                raise ValueError('成交量无法换算为整数股')
            writer.writerow({
                'symbol': symbol, 'trade_date': day(row['trade_date']).isoformat(),
                **{field: row[field] for field in fields[2:7]},
                'volume': str(volume.to_integral_value()), 'amount': str(number(row['amount'], 1000)),
            })
    return result.getvalue()


def financial_rows(groups, dataset):
    report = dataset == 'fina_indicator'
    mapping = REPORT if report else BASIC
    for symbol, rows in groups:
        observations = {}
        for row in rows:
            period = day(row['end_date'] if report else row['trade_date'])
            publication = day(row['ann_date']) if report else period
            if publication > datetime.now(SHANGHAI).date():
                raise ValueError('接口返回了晚于当前日期的公告')
            values = {target: number(row[field], scale) for field, (target, scale) in mapping.items()
                      if row.get(field) is not None}
            if values:
                bucket = observations.setdefault((period, publication), {})
                if any(bucket[key] != values[key] for key in bucket.keys() & values.keys()):
                    raise ValueError(f'{symbol} {period} 同一天披露的财务记录存在冲突，无法判断修订顺序')
                bucket.update(values)
        if not observations:
            raise ValueError(f'{symbol} 没有可保存的财务或估值指标，未导入本批数据')
        for (period, publication), values in observations.items():
            # The feeds carry publication/observation dates rather than exact timestamps.
            available = datetime.combine(publication, time(23, 59, 59), SHANGHAI)
            yield FinancialObservation(symbol=symbol, period_end=period, published_at=available,
                                       available_at=available, values=values)


@router.post('/tushare/import', dependencies=[Depends(require_local_write)])
def import_tushare(spec: FetchSpec, request: Request):
    engine = request.app.state.engine

    def fetch_and_save():
        snapshots = DatasetRepository(engine)
        if spec.dataset != 'daily':
            snapshot, _ = snapshots.get(spec.snapshot)
            if not set(spec.symbols) <= {item.symbol for item in snapshot.instruments}:
                raise ValueError('选择的证券必须全部存在于目标行情快照')
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                groups = list(pool.map(lambda symbol: fetch_rows(spec, symbol), spec.symbols))
            if spec.dataset == 'daily':
                data = parse_csv(quote_csv(groups))
                identity = snapshots.save(data.model_copy(update={'source': 'Tushare Pro / daily'}))
                return {'kind': 'quotes', 'snapshot': snapshots.describe(identity)}
            version = FinancialRepository(engine).save(
                spec.snapshot, f'Tushare Pro / {spec.dataset}', list(financial_rows(groups, spec.dataset)),
            )
            return {'kind': 'financial', 'version': version}
        except VendorUnavailable as error:
            raise HTTPException(502, detail={'message': str(error)}) from None
        except (KeyError, TypeError):
            raise HTTPException(502, detail={'message': 'Tushare 返回格式与接口契约不符'}) from None

    def import_and_record():
        result = fetch_and_save()
        mark_tushare_imported(engine)
        return result

    return guarded(import_and_record)
