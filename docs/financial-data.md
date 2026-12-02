# 财务和基本面数据导入

先选择一个行情快照，再上传财务或估值 CSV。列顺序任意，支持 UTF-8、GB18030、带 BOM 的 UTF-16 和中英文列名。分隔符可为逗号、制表符或分号。证券必须已在行情快照内，最新报告可以早于行情快照的起始日。可参考以下表头。

```csv
证券代码,报告期,公告时间,可见时间,净资产收益率,每股收益
```

| 必填列 | 含义 |
| --- | --- |
| `symbol` / 证券代码 | 行情快照的证券，如 `SH.600000` 或 `600000.SH` |
| `period_end` / 报告期 | 报告期末或日频估值的交易日期 |
| `available_at` / 可见时间 | 数据实际成为可见的时间，包含时区 |
| 至少一个指标列 | 下表中的指标。一个单元格可留空，但每行须至少有一个值 |

`published_at`（公告时间）可选。若已提供，披露日不能早于报告期末，可见时间不能早于披露时间。省略公告时间时，可见时间同时作为披露时点。文件只有公告日期时，请给出可证明的可见时间，或选用该日期结束后作为保守时点。

| 指标 | 单位与列名 |
| --- | --- |
| 估值倍数 | `pe` 市盈率、`pb` 市净率、`ps` 市销率 |
| 元金额 | `market_cap` 总市值、`float_market_cap` 流通市值、`amount` 成交额、`revenue` 营业收入、`net_profit` 净利润、`operating_cash_flow` 经营现金流、`total_assets` 总资产、`total_liabilities` 总负债、`total_equity` 股东权益 |
| 元／股 | `eps` 每股收益、`bps` 每股净资产 |
| 百分数 | `roe` 净资产收益率、`roa` 总资产收益率、`gross_margin` 毛利率、`net_margin` 净利率、`debt_to_assets` 资产负债率、`revenue_growth` 营收同比、`net_profit_growth` 净利润同比、`turnover_rate` 换手率、`dividend_yield` 股息率。 `12.5` 或 `12.5%` 表示 12.5% |
| 股 | `total_shares` 总股本、`float_shares` 流通股本 |

以下扩展指标可通过同一 CSV 或 TSV 导入。可直接使用表中的英文列名，中文列名可使用因子名称中的报告字段名。

| 单位 | 扩展列 |
| --- | --- |
| 百分点 | `roic` 投入资本回报率、`roe_ttm` 滚动净资产收益率、`operating_margin` 营业利润率 |
| 倍数 | `pcf_ttm` 市现率 TTM、`current_ratio` 流动比率、`quick_ratio` 速动比率、`interest_coverage` 利息保障倍数、`inventory_turnover` 存货周转率、`receivables_turnover` 应收账款周转率、`asset_turnover` 总资产周转率 |
| 元／股 | `eps_diluted` 稀释每股收益、`revenue_per_share` 每股营业收入、`ocf_per_share` 每股经营现金流 |
| 元，利润表 | `operating_profit` 营业利润、`cost_of_revenue` 营业成本、`gross_profit` 营业毛利、`rd_expense` 研发费用、`selling_expense` 销售费用、`admin_expense` 管理费用、`finance_expense` 财务费用 |
| 元，资产负债表 | `current_assets` 流动资产合计、`current_liabilities` 流动负债合计、`inventory` 存货、`accounts_receivable` 应收账款、`goodwill` 商誉 |
| 元，现金流量表 | `cash_and_equivalents` 现金及现金等价物余额、`capital_expenditure` 资本性支出、`investing_cash_flow` 投资现金流、`financing_cash_flow` 筹资现金流、`free_cash_flow` 自由现金流 |

上传后生成不可变版本，绑定行情快照，供因子研究和策略回测选择。观察时点只可使用可见时间已到的记录，财报指标优先取最新报告期，再取该期最后可见的修订。成交额和换手率等日频指标查询指定交易日。相同证券、报告期、指标及可见时间重复时，请先消除冲突。缺失值由研究或策略设定的缺失规则处理。

如需在同一策略用估值和财报，可在版本列表勾选 2 至 10 个版本后合并。系统创建新版本并记录源版本，合并完全一致的观测。同一指标与可见时间的数值或披露时间冲突时，会拒绝合并并显示证券及指标。

## Tushare Pro 数据接口

在数据中心打开「数据接口」，用自己的 Token 抓取最多 10 只证券、最多五年。日线形成行情快照。每日估值和财务指标附加到已选择的行情快照。任何所选证券无返回、请求出错或响应校验失败时，本批不会发布结果。各证券日期可以不同，缺行不补值。 [Tushare 日线](https://tushare.pro/document/2?doc_id=27)

每日估值日期按交易日查询，总市值和流通市值以元保存，股本以股保存。每日估值没有精确可见时间，按北京时间当日结束记为可见。 [Tushare 每日指标](https://tushare.pro/document/2?doc_id=32)

财务指标日期按报告期查询。仅有公告日期时，按北京时间公告日结束记为可见。同日报告记录相同或字段互补时合并，有冲突时拒绝。 [Tushare 财务指标](https://tushare.pro/document/2?doc_id=79)

本地接口 `GET /api/v1/datasets/{snapshot}/financial` 列出版本，`POST /api/v1/datasets/{snapshot}/financial/import-csv` 接收 CSV 原始字节。写操作使用工作台本地登录会话与请求令牌，每个文件最多 10 MB。
