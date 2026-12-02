"""Point-in-time financial and valuation observations."""

from bisect import bisect_right
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated

from pydantic import Field, model_validator

from .contracts import Contract
from .csv_table import CsvTable, columns_for, parse_day, parse_symbol

FINANCIAL_METRICS = {
    'pe': ('市盈率', '市盈率PE', 'pe_ttm'),
    'pb': ('市净率', '市净率PB'),
    'ps': ('市销率', '市销率PS', 'ps_ttm'),
    'market_cap': ('总市值', '总市值(元)', 'market_cap_cny'),
    'float_market_cap': ('流通市值', '流通市值(元)', 'float_market_cap_cny'),
    'turnover_rate': ('换手率', '换手率(%)'),
    'amount': ('成交额', '成交金额', '成交额(元)', 'amount_cny'),
    'roe': ('净资产收益率', '净资产收益率(%)', 'roe_pct'),
    'roa': ('总资产收益率', '总资产收益率(%)', 'roa_pct'),
    'eps': ('每股收益', '基本每股收益', '每股收益(元)'),
    'bps': ('每股净资产', '每股净资产(元)'),
    'revenue': ('营业收入', '营业收入(元)', 'operating_revenue'),
    'net_profit': ('净利润', '净利润(元)', '归母净利润'),
    'gross_margin': ('毛利率', '毛利率(%)', 'gross_profit_margin'),
    'net_margin': ('净利率', '净利率(%)', 'net_profit_margin'),
    'debt_to_assets': ('资产负债率', '资产负债率(%)', 'debt_ratio'),
    'operating_cash_flow': ('经营现金流', '经营现金流(元)', '经营活动现金流量净额'),
    'revenue_growth': ('营收同比', '营收同比(%)', '营业收入同比', 'revenue_yoy'),
    'net_profit_growth': ('净利润同比', '净利润同比(%)', '净利润增长率', 'profit_yoy'),
    'total_assets': ('总资产', '资产总计', '资产总计(元)'),
    'total_liabilities': ('总负债', '负债合计', '负债合计(元)'),
    'total_equity': ('股东权益', '所有者权益合计', '所有者权益合计(元)'),
    'dividend_yield': ('股息率', '股息率(%)'),
    'total_shares': ('总股本', '总股本(股)'),
    'float_shares': ('流通股本', '流通股本(股)'),
    'pcf_ttm': ('市现率TTM', '滚动市现率'),
    'roic': ('投入资本回报率', '资本回报率(ROIC)', '投入资本回报率(%)'),
    'roe_ttm': ('滚动净资产收益率', '净资产收益率TTM'),
    'operating_margin': ('营业利润率', '营业利润率(%)'),
    'eps_diluted': ('稀释每股收益', 'diluted_eps'),
    'revenue_per_share': ('每股营业收入', '每股营收'),
    'ocf_per_share': ('每股经营现金流', '每股经营活动现金流量净额'),
    'current_ratio': ('流动比率',),
    'quick_ratio': ('速动比率',),
    'interest_coverage': ('利息保障倍数', '利息覆盖倍数'),
    'inventory_turnover': ('存货周转率',),
    'receivables_turnover': ('应收账款周转率',),
    'asset_turnover': ('总资产周转率',),
    'operating_profit': ('营业利润', '营业利润(元)'),
    'cost_of_revenue': ('营业成本', '营业成本(元)'),
    'gross_profit': ('营业毛利', '营业毛利(元)'),
    'rd_expense': ('研发费用', '研发费用(元)'),
    'selling_expense': ('销售费用', '销售费用(元)'),
    'admin_expense': ('管理费用', '管理费用(元)'),
    'finance_expense': ('财务费用', '财务费用(元)'),
    'current_assets': ('流动资产合计', '流动资产'),
    'current_liabilities': ('流动负债合计', '流动负债'),
    'cash_and_equivalents': ('现金及现金等价物余额', '期末现金及现金等价物余额'),
    'inventory': ('存货', '存货(元)'),
    'accounts_receivable': ('应收账款', '应收账款(元)'),
    'goodwill': ('商誉', '商誉(元)'),
    'capital_expenditure': ('资本性支出', '资本开支'),
    'investing_cash_flow': ('投资活动现金流量净额',),
    'financing_cash_flow': ('筹资活动现金流量净额',),
    'free_cash_flow': ('自由现金流', '自由现金流(元)'),
}
PERCENTAGE_METRICS = {
    'turnover_rate', 'roe', 'roa', 'gross_margin', 'net_margin', 'debt_to_assets',
    'revenue_growth', 'net_profit_growth', 'dividend_yield', 'roic', 'roe_ttm', 'operating_margin',
}
NONNEGATIVE_METRICS = {
    'amount', 'market_cap', 'float_market_cap', 'turnover_rate', 'dividend_yield',
    'total_assets', 'total_liabilities', 'total_shares', 'float_shares',
}
MAX_OBSERVATIONS = 100000
SHANGHAI_TIME = timezone(timedelta(hours=8))
CSV_COLUMNS = columns_for(FINANCIAL_METRICS | {
    'symbol': ('证券代码', '股票代码', '代码', 'ticker', 'ts_code', 'stock_code'),
    'period_end': ('报告期', '报告期末', '报告截止日', '统计日期', '日期', 'end_date', 'report_date', 'trade_date'),
    'published_at': ('公告时间', '披露时间', '发布时间', '公开时间', 'announcement_at', 'publication_time'),
    'available_at': ('可见时间', '数据可用时间', '首次可得时间', '可用时间', 'known_at'),
})
MetricValue = Annotated[Decimal, Field(max_digits=26, decimal_places=12, allow_inf_nan=False)]


class FinancialObservation(Contract):
    symbol: str = Field(pattern=r'^(?:(?:SH|SZ|BJ)\.[0-9]{6}|SYN[0-9]{4})$')
    period_end: date = Field(ge=date(1990, 1, 1), le=date(2099, 12, 31))
    available_at: datetime
    published_at: datetime | None = None
    values: dict[str, MetricValue] = Field(min_length=1, max_length=len(FINANCIAL_METRICS))

    @model_validator(mode='after')
    def validate_observation(self):
        published = self.published_at or self.available_at
        if self.available_at.utcoffset() is None or published.utcoffset() is None:
            raise ValueError('available_at 和 published_at 必须包含时区')
        if published.astimezone(SHANGHAI_TIME).date() < self.period_end or self.available_at < published:
            raise ValueError('报告期末不得晚于披露日，可用时间不得早于披露时间')
        unknown = self.values.keys() - FINANCIAL_METRICS.keys()
        if unknown:
            raise ValueError('不支持的财务指标：' + '、'.join(sorted(unknown)))
        if any(self.values[key] < 0 for key in self.values.keys() & NONNEGATIVE_METRICS):
            raise ValueError('成交额、市值、股本、资产、负债、换手率和股息率不能为负')
        return self


class FinancialData(Contract):
    snapshot: str = Field(pattern=r'^[0-9a-f]{64}$')
    source: str = Field(min_length=1, max_length=100, pattern=r'^[^\x00-\x1f\x7f]+$')
    observations: tuple[FinancialObservation, ...] = Field(min_length=1, max_length=MAX_OBSERVATIONS)
    merged_from: tuple[Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')], ...] = Field(default=(), max_length=10)

    @model_validator(mode='after')
    def reject_duplicates(self):
        seen = set()
        for report in self.observations:
            for metric in report.values:
                identity = report.symbol, report.period_end, report.available_at.astimezone(timezone.utc), metric
                if identity in seen:
                    raise ValueError(f'{report.symbol} {report.period_end} {metric} 在同一可用时间出现重复记录')
                seen.add(identity)
        return self


class FinancialView:
    """Find a report using availability first, then period and revision."""

    def __init__(self, data: FinancialData):
        grouped = defaultdict(list)
        exact = defaultdict(list)
        for report in data.observations:
            for metric, value in report.values.items():
                grouped[report.symbol, metric].append((report.available_at, report.period_end, value))
                exact[report.symbol, metric, report.period_end].append((report.available_at, value))
        self._latest = {}
        for key, entries in grouped.items():
            dates, values = [], []
            period = date.min
            for available_at, period_end, value in sorted(entries):
                if period_end >= period:
                    dates.append(available_at)
                    values.append((period_end, value))
                    period = period_end
            self._latest[key] = dates, values
        self._specific = {}
        for key, entries in exact.items():
            dates, values = zip(*sorted(entries))
            self._specific[key] = dates, values

    @staticmethod
    def _visible(timeline, as_of: datetime):
        if as_of.utcoffset() is None:
            raise ValueError('因子观察时点必须包含时区')
        if timeline is None:
            return None
        dates, values = timeline
        index = bisect_right(dates, as_of) - 1
        return values[index] if index >= 0 else None

    def latest(self, symbol: str, metric: str, as_of: datetime) -> Decimal | None:
        entry = self._visible(self._latest.get((symbol, metric)), as_of)
        return entry[1] if entry is not None else None

    def aligned_pair(self, symbol: str, first: str, second: str, as_of: datetime) -> tuple[Decimal, Decimal] | None:
        left = self._visible(self._latest.get((symbol, first)), as_of)
        right = self._visible(self._latest.get((symbol, second)), as_of)
        if left is None or right is None or left[0] != right[0]:
            return None
        return left[1], right[1]

    def on_date(self, symbol: str, metric: str, report_date: date, as_of: datetime) -> Decimal | None:
        return self._visible(self._specific.get((symbol, metric, report_date)), as_of)


def parse_financial_csv(text: str) -> list[FinancialObservation]:
    table = CsvTable(text, CSV_COLUMNS)
    missing = {'symbol', 'period_end', 'available_at'} - table.columns
    if missing:
        raise ValueError(f"第 {table.leading + 1} 行缺少财务表头：{'、'.join(sorted(missing))}")
    metrics = sorted(table.columns & FINANCIAL_METRICS.keys())
    if not metrics:
        raise ValueError('请提供至少一列支持的财务或基本面指标')
    observations = []
    for line, row in table.rows():
        try:
            values = {key: Decimal(row[key].removesuffix('%').strip() if key in PERCENTAGE_METRICS else row[key])
                      for key in metrics if row[key]}
            observations.append(FinancialObservation(
                symbol=parse_symbol(row['symbol']), period_end=parse_day(row['period_end']),
                available_at=datetime.fromisoformat(row['available_at']),
                published_at=datetime.fromisoformat(row['published_at']) if row.get('published_at') else None,
                values=values,
            ))
            if len(observations) > MAX_OBSERVATIONS:
                raise ValueError(f'每份资料版本最多 {MAX_OBSERVATIONS} 行')
        except (ValueError, InvalidOperation, OverflowError) as error:
            raise ValueError(f'第 {line} 行：{error}') from error
    if not observations:
        raise ValueError('财务 CSV 没有数据行')
    return observations
