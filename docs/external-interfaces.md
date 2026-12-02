# 付费数据和券商模拟接口

## 数据中心

在「数据接口」中选择 Tushare Pro 数据类型，输入自己的 Token、证券和日期，再点击「获取并导入数据」。工作台将 Token 发送至 Tushare 的 HTTPS 端点，用于本次请求。各接口权限取决于账户。每次最多选择 10 只沪、深、北交所证券，日期跨度最多五年。

| 数据 | 保存方式 |
| --- | --- |
| 未复权日线 | 新的行情快照。成交量从手换算为股，成交额从千元换算为元。停牌缺行保留。 |
| 每日估值与基本面 | 绑定当前行情快照的财务版本。含估值、总市值、流通市值、换手率和股息率。 |
| 财务指标 | 绑定当前行情快照的财务版本。日期筛选报告期，公告日结束作为保守的可用时点。 |

接口返回达到单次记录限制时，缩短日期后再查询。供应商历史数据可能包含回填，严格时点研究可导入带原始可用时间及修订的本地财务 CSV。回测使用已保存的行情快照和财务版本。 [Tushare 请求格式](https://www.tushare.pro/document/2?doc_id=130) · [日线字段](https://tushare.pro/document/1?doc_id=27) · [每日指标](https://tushare.pro/document/2?doc_id=32) · [财务指标](https://tushare.pro/document/2?doc_id=79)

## 模拟交易

从「模拟交易」选择券商。连接后工作台读取资金、持仓和订单，支持提交当日有效的模拟限价单及撤单。提交前页面显示冻结的证券、方向、股数与限价，确认仅能使用一次，有效期两分钟。响应超时时先刷新券商订单，确认结果再考虑重发。

| 模拟接口 | 使用方式 |
| --- | --- |
| 富途 OpenD · 沪深 A 股 | 在官方 OpenD 完成平台登录，监听 `127.0.0.1`，默认端口 `11111`。调用层固定 `CN` 与 `SIMULATE`。下单和撤单会重验绑定的模拟账户 ID，账户在实盘列表中出现或环境不明确时直接拒绝。 |
| Alpaca Paper · 美股 | 在 Alpaca Paper 控制台生成模拟 Key ID 与 Secret Key，再在工作台连接。底层固定 Paper 域名和接口路径，禁止重定向。 |

富途使用可选官方 SDK。需要重装工作台 Python 环境时，在 `backend` 目录运行 `uv sync --locked --extra futu`。富途登录密码在 OpenD 中输入，Alpaca 凭据留在当前登录会话的后端内存，退出或断开连接会清除。 [富途 OpenD](https://openapi.futunn.com/futu-api-doc/quick/opend-base.html) · [富途市场与交易环境](https://openapi.futunn.com/futu-api-doc/trade/trade.html) · [Alpaca 模拟认证](https://docs.alpaca.markets/us/docs/authentication)
