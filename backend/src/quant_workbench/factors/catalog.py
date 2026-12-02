"""Available factor definitions and point-in-time market calculations."""
from dataclasses import asdict, dataclass
from decimal import Decimal
from math import sqrt
from statistics import mean, pstdev

from .market_signals import (
    DISTRIBUTION_SIGNALS, LIQUIDITY_SIGNALS, RANGE_SIGNALS, distribution_signal, liquidity_signal, range_signal,
)


@dataclass(frozen=True)
class FactorDefinition:
    id: str
    name: str
    group: str
    description: str
    unit: str
    default_lookback: int | None = None
    min_lookback: int = 1
    max_lookback: int = 1
    requires_financial: bool = False
    prior_bar: bool = False
    category: str = ''
    financial_fields: tuple[str, ...] = ()


def market(identity, name, description, unit, *, window=None, prior=False, minimum=1, category='行情', fields=()):
    return FactorDefinition(identity, name, 'market', description, unit, window, minimum, 503 if window else 1,
                            prior_bar=prior, category=category, financial_fields=fields)


def basic(identity, name, description, unit):
    return FactorDefinition(identity, name, 'fundamental', description, unit, category='基本信息')


def imported(identity, name, description, unit, group='financial', *, category=None, fields=()):
    return FactorDefinition(identity, name, group, description, unit, requires_financial=True,
                            category=category or ('估值与股本' if group == 'fundamental' else '财务指标'),
                            financial_fields=fields or (identity,))


TURNOVER = ('turnover_rate',)
AMOUNT = ('amount',)


DEFINITIONS = (
    market('open_price', '开盘价', '最近已可见日线的开盘价。', 'cny'),
    market('high_price', '最高价', '最近已可见日线的最高价。', 'cny'),
    market('low_price', '最低价', '最近已可见日线的最低价。', 'cny'),
    market('close_price', '收盘价', '最近已可见日线的收盘价。', 'cny'),
    market('previous_close', '前收盘价', '优先使用最近日线的参考前收，缺失时使用上一连续日收盘。', 'cny', prior=True),
    market('price_change', '日涨跌幅', '最近收盘价相对参考前收的涨跌幅。', 'percent', prior=True),
    market('intraday_return', '日内涨跌幅', '最近收盘价相对其开盘价的涨跌幅。', 'percent'),
    market('opening_gap', '开盘跳空幅度', '最近开盘价相对参考前收的涨跌幅。', 'percent', prior=True),
    market('amplitude', '日振幅', '最近最高与最低价之差除以参考前收。', 'percent', prior=True),
    market('volume', '成交量', '最近已可见日线的成交量。', 'shares'),
    market('amount', '成交额', '最近交易日实际导入的成交额，缺少字段时为空。', 'cny', category='成交与流动性', fields=AMOUNT),
    market('turnover_rate', '换手率', '最近交易日实际导入的换手率，缺少字段时为空。', 'percent', category='成交与流动性', fields=TURNOVER),
    market('limit_flag', '涨跌停标记', '按已提供的涨跌停价判断收盘状态，上限为 1，下限为 -1，普通为 0。', 'number'),
    market('adjustment_factor', '复权因子', '上一连续交易日价格换算到观察日价格基准的倍数，需选择历史元数据。', 'ratio', prior=True),
    market('momentum', 'N 日涨跌幅', 'N 个连续交易日的收盘收益。', 'percent', window=20, prior=True, category='动量与趋势'),
    market('volatility', 'N 日日收益波动率', 'N 个连续日收益的总体标准差。', 'percent', window=20, prior=True, category='波动与回撤'),
    market('annualized_volatility', 'N 日年化波动率', '日收益标准差乘以 252 的平方根。', 'percent', window=20, prior=True, category='波动与回撤'),
    market('average_volume', 'N 日日均成交量', '最近 N 个连续交易日的平均成交量。', 'shares', window=20, category='成交与流动性'),
    market('volume_ratio', 'N 日量比', '最近成交量除以之前 N 日平均成交量。', 'ratio', window=20, prior=True, category='成交与流动性'),
    market('average_close', 'N 日收盘均线', '最近 N 个连续交易日的收盘均值。', 'cny', window=20, category='动量与趋势'),
    market('distance_from_average', 'N 日均线偏离', '最近收盘相对 N 日收盘均线的偏离。', 'percent', window=20, category='动量与趋势'),
    market('period_high', 'N 日最高价', '最近 N 个连续交易日的最高价。', 'cny', window=20, category='区间与形态'),
    market('period_low', 'N 日最低价', '最近 N 个连续交易日的最低价。', 'cny', window=20, category='区间与形态'),
    market('distance_from_high', 'N 日高点回撤', '最近收盘相对 N 日最高价的偏离。', 'percent', window=20, category='区间与形态'),
    market('positive_days_ratio', 'N 日上涨天数占比', 'N 个日收盘收益中严格为正的比例。', 'percent', window=20, prior=True, category='动量与趋势'),
    market('rsi', 'N 日 RSI', 'N 个收盘价变动的简单均值口径，单位 0 至 100。', 'number', window=14, prior=True, category='动量与趋势'),
    market('reversal', 'N 日累计涨跌幅反转', 'N 日收盘累计收益取负，默认 5 日。', 'percent', window=5, prior=True, category='动量与趋势'),
    market('ema_close', 'N 日指数收盘均线 EMA', '对窗口内收盘价做指数平滑，初值为窗口首个收盘价。', 'cny', window=20, category='动量与趋势'),
    market('ema_distance', 'N 日指数均线偏离', '最近收盘除以窗口内 EMA 再减 1。', 'percent', window=20, category='动量与趋势'),
    market('trend_slope', 'N 日价格趋势斜率', '收盘价对交易日序号的线性回归斜率，除以窗口首日收盘价。', 'percent', window=20, minimum=2, category='动量与趋势'),
    market('trend_r_squared', 'N 日价格趋势拟合度 R²', '收盘价对交易日序号的线性回归决定系数，恒价窗口为空。', 'number', window=20, minimum=2, category='动量与趋势'),
    market('candle_body', 'K 线实体比例', '最近日线的收盘减开盘，再除以最高与最低价之差。', 'percent', category='区间与形态'),
    market('upper_shadow', 'K 线上影线比例', '最近日线的最高价减较高的开盘或收盘价，再除以开盘价。', 'percent', category='区间与形态'),
    market('lower_shadow', 'K 线下影线比例', '较低的开盘或收盘价减最近日线最低价，再除以开盘价。', 'percent', category='区间与形态'),
    market('range_position', 'N 日区间收盘位置 RSV', '收盘价在 N 日最低价和最高价之间的相对位置。', 'percent', window=20, category='区间与形态'),
    market('distance_from_low', 'N 日低点反弹', '最近收盘相对 N 日最低价的涨幅。', 'percent', window=20, category='区间与形态'),
    market('days_since_high', '距 N 日最高价的交易日数', '从最近一次达到窗口最高价至最近日线的交易日数。', 'days', window=20, category='区间与形态'),
    market('days_since_low', '距 N 日最低价的交易日数', '从最近一次达到窗口最低价至最近日线的交易日数。', 'days', window=20, category='区间与形态'),
    market('max_drawdown', 'N 日收盘最大回撤', '窗口内各日收盘相对截至当日的收盘峰值的最大跌幅，输出非正数。', 'percent', window=20, category='波动与回撤'),
    market('average_true_range', 'N 日平均真实波幅', '对 N 个真实波幅取算术平均，包含前收与当日区间之间的跳空。', 'cny', window=14, prior=True, category='波动与回撤'),
    market('normalized_true_range', 'N 日归一化真实波幅', '平均真实波幅除以最近收盘价。', 'percent', window=14, prior=True, category='波动与回撤'),
    market('downside_deviation', 'N 日下行波动（零阈值）', '日收益的负向部分平方后取全窗口均值，再开平方。', 'percent', window=20, prior=True, category='波动与回撤'),
    market('upside_deviation', 'N 日上行波动（零阈值）', '日收益的正向部分平方后取全窗口均值，再开平方。', 'percent', window=20, prior=True, category='波动与回撤'),
    market('close_zscore', 'N 日收盘价 Z 分数', '最近收盘减窗口均价，再除以收盘价总体标准差。', 'number', window=20, minimum=2, category='波动与回撤'),
    market('bollinger_width', 'N 日布林带宽度', '上下轨取收盘均线加减 2 个总体标准差，轨距除以均线。', 'percent', window=20, minimum=2, category='波动与回撤'),
    market('average_turnover', 'N 日日均换手率', '窗口内实际换手率的算术平均，需要每日字段。', 'percent', window=20, category='成交与流动性', fields=TURNOVER),
    market('relative_turnover', 'N 日相对换手率', '最近日换手率除以之前 N 日平均换手率。', 'ratio', window=20, prior=True, category='成交与流动性', fields=TURNOVER),
    market('average_amount', 'N 日日均成交额', '最近 N 日实际成交额的算术平均。', 'cny', window=20, category='成交与流动性', fields=AMOUNT),
    market('amount_ratio', 'N 日相对成交额', '最近日成交额除以之前 N 日平均成交额。', 'ratio', window=20, prior=True, category='成交与流动性', fields=AMOUNT),
    market('volume_zscore', 'N 日成交量 Z 分数', '最近成交量减窗口均量，再除以成交量总体标准差。', 'number', window=20, minimum=2, category='成交与流动性'),
    market('volume_cv', 'N 日成交量变异系数', '成交量总体标准差除以窗口平均成交量。', 'ratio', window=20, minimum=2, category='成交与流动性'),
    market('amihud_illiquidity', 'N 日 Amihud 非流动性', '取日绝对收益除以当日成交额的 N 日均值，成交额以百万元计。', 'inverse_million_cny', window=20, prior=True, category='成交与流动性', fields=AMOUNT),
    market('price_volume_correlation', 'N 日价量相关性', '计算窗口收盘价与 log(1 + 成交量) 的 Pearson 相关系数。', 'number', window=20, minimum=2, category='成交与流动性'),
    market('signed_volume_ratio', 'N 日净方向成交量占比', '按收盘涨跌方向给每日成交量加符号，求和后除以窗口总成交量。', 'percent', window=20, prior=True, category='成交与流动性'),
    basic('suspended_flag', '停牌标记', '最近已可见日线停牌为 1，否则为 0。', 'number'),
    basic('st_flag', 'ST 标记', '最近已可见日线记录的 ST 状态，已知为 1 或 0。', 'number'),
    basic('listing_session', '上市交易日序号', '最近已可见日线记录的上市交易日序号。', 'days'),
    imported('market_cap', '总市值', '已披露的总市值。', 'cny', 'fundamental'),
    imported('float_market_cap', '流通市值', '已披露的流通市值。', 'cny', 'fundamental'),
    imported('total_shares', '总股本', '已披露的总股本。', 'shares', 'fundamental'),
    imported('float_shares', '流通股本', '已披露的流通股本。', 'shares', 'fundamental'),
    imported('pe', '市盈率', '导入的市盈率倍数。', 'ratio', 'fundamental'),
    imported('pb', '市净率', '导入的市净率倍数。', 'ratio', 'fundamental'),
    imported('ps', '市销率', '导入的市销率倍数。', 'ratio', 'fundamental'),
    imported('dividend_yield', '股息率', '导入的股息率。', 'percent', 'fundamental'),
    imported('pcf_ttm', '市现率 TTM', '导入的滚动市现率倍数。', 'ratio', 'fundamental'),
    imported('earnings_yield', '盈利收益率 E/P', '已知市盈率为正时取倒数，导入的是 PE TTM 时沿用滚动口径。', 'percent', 'fundamental', fields=('pe',)),
    imported('book_to_price', '市净率倒数 B/P', '已知市净率为正时取倒数。', 'percent', 'fundamental', fields=('pb',)),
    imported('sales_to_price', '市销率倒数 S/P', '已知市销率为正时取倒数。', 'percent', 'fundamental', fields=('ps',)),
    imported('cash_flow_to_price', '市现率 TTM 倒数', '已知滚动市现率为正时取倒数。', 'percent', 'fundamental', fields=('pcf_ttm',)),
    imported('float_cap_share', '流通市值占比', '同一日期流通市值除以总市值。', 'percent', 'fundamental', fields=('float_market_cap', 'market_cap')),
    imported('float_share_ratio', '流通股本占比', '同一日期流通股本除以总股本。', 'percent', 'fundamental', fields=('float_shares', 'total_shares')),
    imported('roe', '净资产收益率', '已披露的净资产收益率。', 'percent', category='收益率与回报率'),
    imported('roa', '总资产收益率', '已披露的总资产收益率。', 'percent', category='收益率与回报率'),
    imported('roic', '投入资本回报率 ROIC', '读取导入的 ROIC 百分点，沿用提供方统计口径。', 'percent', category='收益率与回报率'),
    imported('roe_ttm', '滚动净资产收益率 ROE TTM', '读取导入的最近十二个月净资产收益率。', 'percent', category='收益率与回报率'),
    imported('gross_margin', '销售毛利率', '已披露的销售毛利率。', 'percent', category='收益率与回报率'),
    imported('net_margin', '销售净利率', '已披露的销售净利率。', 'percent', category='收益率与回报率'),
    imported('operating_margin', '营业利润率', '读取导入的报告期营业利润率。', 'percent', category='收益率与回报率'),
    imported('gross_profits_to_assets', '毛利与资产比', '同一报告期营业毛利除以期末总资产。', 'percent', category='收益率与回报率', fields=('gross_profit', 'total_assets')),
    imported('eps', '每股收益', '已披露的每股收益。', 'cny', category='每股指标'),
    imported('bps', '每股净资产', '已披露的每股净资产。', 'cny', category='每股指标'),
    imported('eps_diluted', '稀释每股收益', '已披露的稀释每股收益。', 'cny', category='每股指标'),
    imported('revenue_per_share', '每股营业收入', '已披露的每股营业收入。', 'cny', category='每股指标'),
    imported('ocf_per_share', '每股经营现金流', '已披露的每股经营活动现金流量净额。', 'cny', category='每股指标'),
    imported('debt_to_assets', '资产负债率', '已披露的资产负债率。', 'percent', category='偿债与资本结构'),
    imported('current_ratio', '流动比率', '读取导入的流动比率。', 'ratio', category='偿债与资本结构'),
    imported('quick_ratio', '速动比率', '读取导入的速动比率。', 'ratio', category='偿债与资本结构'),
    imported('interest_coverage', '利息保障倍数', '读取导入的利息保障倍数。', 'ratio', category='偿债与资本结构'),
    imported('debt_to_equity', '负债权益比', '同一报告期负债合计除以正的所有者权益。', 'ratio', category='偿债与资本结构', fields=('total_liabilities', 'total_equity')),
    imported('equity_to_assets', '权益资产比', '同一报告期所有者权益除以总资产。', 'percent', category='偿债与资本结构', fields=('total_equity', 'total_assets')),
    imported('inventory_turnover', '存货周转率', '读取导入的存货周转次数。', 'ratio', category='周转指标'),
    imported('receivables_turnover', '应收账款周转率', '读取导入的应收账款周转次数。', 'ratio', category='周转指标'),
    imported('asset_turnover', '总资产周转率', '读取导入的总资产周转次数。', 'ratio', category='周转指标'),
    imported('revenue', '营业收入', '已披露报告期的营业收入。', 'cny', category='利润表'),
    imported('net_profit', '净利润', '已披露报告期的净利润。', 'cny', category='利润表'),
    imported('operating_profit', '营业利润', '已披露报告期的营业利润。', 'cny', category='利润表'),
    imported('cost_of_revenue', '营业成本', '已披露报告期的营业成本。', 'cny', category='利润表'),
    imported('gross_profit', '营业毛利', '已披露报告期的营业毛利。', 'cny', category='利润表'),
    imported('rd_expense', '研发费用', '已披露报告期的研发费用。', 'cny', category='利润表'),
    imported('selling_expense', '销售费用', '已披露报告期的销售费用。', 'cny', category='利润表'),
    imported('admin_expense', '管理费用', '已披露报告期的管理费用。', 'cny', category='利润表'),
    imported('finance_expense', '财务费用', '已披露报告期的财务费用。', 'cny', category='利润表'),
    imported('revenue_growth', '营业收入同比增速', '已披露的营业收入同比增速。', 'percent', category='增长指标'),
    imported('net_profit_growth', '净利润同比增速', '已披露的净利润同比增速。', 'percent', category='增长指标'),
    imported('total_assets', '资产总计', '已披露报告期的资产总计。', 'cny', category='资产负债表'),
    imported('total_liabilities', '负债合计', '已披露报告期的负债合计。', 'cny', category='资产负债表'),
    imported('total_equity', '所有者权益合计', '已披露报告期的所有者权益合计。', 'cny', category='资产负债表'),
    imported('current_assets', '流动资产合计', '已披露报告期的流动资产合计。', 'cny', category='资产负债表'),
    imported('current_liabilities', '流动负债合计', '已披露报告期的流动负债合计。', 'cny', category='资产负债表'),
    imported('cash_and_equivalents', '现金及现金等价物余额', '已披露报告期的期末现金及现金等价物余额。', 'cny', category='现金流量表'),
    imported('inventory', '存货', '已披露报告期的期末存货。', 'cny', category='资产负债表'),
    imported('accounts_receivable', '应收账款', '已披露报告期的应收账款。', 'cny', category='资产负债表'),
    imported('goodwill', '商誉', '已披露报告期的商誉。', 'cny', category='资产负债表'),
    imported('operating_cash_flow', '经营活动现金流量净额', '已披露报告期的经营活动现金流量净额。', 'cny', category='现金流量表'),
    imported('investing_cash_flow', '投资活动现金流量净额', '已披露报告期的投资活动现金流量净额。', 'cny', category='现金流量表'),
    imported('financing_cash_flow', '筹资活动现金流量净额', '已披露报告期的筹资活动现金流量净额。', 'cny', category='现金流量表'),
    imported('capital_expenditure', '资本性支出', '读取导入的报告期资本支出。', 'cny', category='现金流量表'),
    imported('free_cash_flow', '自由现金流', '读取导入的自由现金流，沿用提供方口径。', 'cny', category='现金流量表'),
    imported('ocf_to_revenue', '经营现金流与收入比', '同一报告期经营现金流净额除以正的营业收入。', 'percent', category='现金流量表', fields=('operating_cash_flow', 'revenue')),
    imported('ocf_to_profit', '经营现金流与净利润比', '同一报告期经营现金流净额除以正的净利润。', 'ratio', category='现金流量表', fields=('operating_cash_flow', 'net_profit')),
)
CATALOG = {item.id: item for item in DEFINITIONS}


def catalog_items():
    return [asdict(definition) for definition in DEFINITIONS]


def change(last, first):
    return float(Decimal(last) / Decimal(first) - 1) if first else None


def financial_value(definition, financial, symbol, as_of):
    if financial is None:
        return None
    fields = definition.financial_fields
    if len(fields) == 2:
        pair = financial.aligned_pair(symbol, *fields, as_of)
        return pair[0] / pair[1] if pair is not None and pair[1] > 0 else None
    raw = financial.latest(symbol, fields[0], as_of)
    if raw is None:
        return None
    if fields[0] != definition.id:
        return 1 / raw if raw > 0 else None
    return raw / 100 if definition.unit == 'percent' else raw


def market_value(component, window, current_day, adjustments, financial, as_of, history_attached):
    kind = component.kind
    bar = window[-1]

    def price(item, field):
        scale = adjustments.scale(item.trade_date, current_day) if adjustments else 1
        return getattr(item, field) * scale

    def day_metric(item, metric):
        if metric == 'amount':
            value = getattr(item, 'amount_cents', None)
            if value is not None:
                return Decimal(value) / 100
        else:
            value = getattr(item, metric, None)
            if value is not None:
                return value
        return financial.on_date(item.symbol, metric, item.trade_date, as_of) if financial else None

    direct_prices = {'open_price': 'open_cents', 'high_price': 'high_cents', 'low_price': 'low_cents',
                     'close_price': 'close_cents'}
    if kind in direct_prices:
        return getattr(bar, direct_prices[kind]) / 100
    if kind == 'volume':
        return bar.volume_shares
    if kind in ('amount', 'turnover_rate'):
        value = day_metric(bar, kind)
        return value / 100 if kind == 'turnover_rate' and value is not None else value
    if kind == 'intraday_return':
        return change(bar.close_cents, bar.open_cents)
    if kind == 'suspended_flag':
        return int(bar.suspended)
    if kind == 'st_flag':
        is_st = getattr(bar, 'is_st', None)
        return int(is_st) if is_st is not None else None
    if kind == 'listing_session':
        return getattr(bar, 'listing_session', None)
    if kind == 'limit_flag':
        if getattr(bar, 'no_limit', False):
            return 0
        up = getattr(bar, 'limit_up_cents', None)
        down = getattr(bar, 'limit_down_cents', None)
        if up is None or down is None:
            return None
        return int(bool(up and bar.close_cents >= up)) - int(bool(down and bar.close_cents <= down))
    if kind == 'adjustment_factor':
        if not history_attached:
            return None
        previous_day = window[-2].trade_date if bar.trade_date == current_day else bar.trade_date
        return adjustments.scale(previous_day, current_day) if adjustments else 1
    if kind in ('previous_close', 'price_change', 'opening_gap', 'amplitude'):
        previous = getattr(bar, 'pre_close_cents', None)
        if previous is None and len(window) > 1:
            previous = adjustments.close(window[-2], bar.trade_date) if adjustments else window[-2].close_cents
        if kind == 'previous_close':
            return previous / 100 if previous is not None else None
        if not previous:
            return None
        if kind == 'amplitude':
            return (bar.high_cents - bar.low_cents) / previous
        return change(bar.open_cents if kind == 'opening_gap' else bar.close_cents, previous)
    if kind == 'average_volume':
        return mean(item.volume_shares for item in window)
    if kind == 'volume_ratio':
        average = mean(item.volume_shares for item in window[:-1])
        return bar.volume_shares / average if average else None
    if kind in ('period_high', 'distance_from_high'):
        highest = max(price(item, 'high_cents') for item in window)
        return highest / 100 if kind == 'period_high' else change(price(bar, 'close_cents'), highest)
    if kind == 'period_low':
        return min(price(item, 'low_cents') for item in window) / 100
    if kind in ('candle_body', 'upper_shadow', 'lower_shadow'):
        if kind == 'candle_body':
            width = bar.high_cents - bar.low_cents
            return (bar.close_cents - bar.open_cents) / width if width else None
        if kind == 'upper_shadow':
            return (bar.high_cents - max(bar.open_cents, bar.close_cents)) / bar.open_cents
        return (min(bar.open_cents, bar.close_cents) - bar.low_cents) / bar.open_cents
    if kind in RANGE_SIGNALS:
        return range_signal(kind, window, price)
    if kind in LIQUIDITY_SIGNALS:
        return liquidity_signal(kind, window, price, day_metric)
    closes = tuple(price(item, 'close_cents') for item in window)
    if kind in DISTRIBUTION_SIGNALS:
        return distribution_signal(kind, closes)
    if kind == 'momentum':
        return Decimal(closes[-1]) / Decimal(closes[0]) - 1
    if kind == 'average_close':
        return mean(closes) / 100
    if kind == 'distance_from_average':
        return change(closes[-1], mean(closes))
    if kind == 'rsi':
        differences = tuple(last - first for first, last in zip(closes, closes[1:]))
        gains = sum(max(0, value) for value in differences)
        losses = sum(max(0, -value) for value in differences)
        return 100 * gains / (gains + losses) if gains or losses else 50
    returns = tuple(change(last, first) for first, last in zip(closes, closes[1:]))
    if kind == 'positive_days_ratio':
        return sum(value > 0 for value in returns) / len(returns)
    if kind in ('volatility', 'annualized_volatility'):
        deviation = pstdev(returns)
        return deviation * sqrt(252) if kind == 'annualized_volatility' else deviation
    raise ValueError('未知内置因子')
