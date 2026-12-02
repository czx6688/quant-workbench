# 架构基线

工作台采用模块化单体、独立回测进程和前后端分离。SQLite 保存行或分片快照、历史元数据、因子与策略版本、回测清单、模型审批及模拟账户。浏览器通过 FastAPI 使用这些能力。

## 依赖方向

浏览器 → API → application 应用服务 → 领域模块及协议。
infrastructure 实现持久化、文件、进程等适配器。未来 worker 通过回测引擎调用受时点约束的数据视图和策略接口。领域模块不依赖 FastAPI、SQLAlchemy、第三方数据商或券商 SDK。

`data` 提供数据契约、时点与公司行动规则。`factors` 和 `strategies` 提供计算、只读输入与版本管理。`backtest` 负责时间推进、撮合、整数账本和指标。核心引擎不依赖 FastAPI 或 SQLAlchemy。`jobs` 负责装配快照与工作进程，`code_runner` 提供受限表达式解释器及样本进程。

## 长期契约

- MarketDataProvider：能力声明、连接测试、证券、日线、日历、复权及财务查询；不支持能力明确拒绝。
- HistoricalDataView：仅返回当前模拟时间之前已可得的数据。
- Factor：输入需求、参数定义、纯计算输出；不下单。
- Strategy：根据可见数据及组合状态输出目标权重，不访问数据库或具体券商。
- BacktestEngine：时间推进、执行模型、费用、账本、绩效与不可变运行清单。
- CodeRunner：资源限制、超时、取消与隔离等级；普通进程不是安全沙箱。
- BrokerAdapter：资产、持仓、下单、撤单、成交和订单查询；初期只有模拟适配器。
- ModelProvider：模型能力与生成/工具调用提议。执行权限由应用层决定。

当前实现包括本地数据 Provider、不可变回测运行清单、受限 Python、文本型模型适配和券商模拟账户。第三方行情、任意 Python 沙箱和真实券商随各自的验收范围推进。

## 数据与版本

长期实体包括 Instrument、历史 InstrumentState、TradingCalendar、DailyBar、CorporateAction、FinancialObservation、UniverseVersion、DatasetSnapshot、FactorVersion、StrategyVersion、BacktestRun、Order、Fill、PositionSnapshot、EquityPoint、Job、Artifact、Approval、AuditEvent。

代码、参数、因子引用、股票池、原始数据及哈希、日历、交易规则、费用、滑点、基准、随机种子、引擎与运行环境共同构成可复现输入。正式版本不可覆盖，删除默认为归档。

证券代码用字符串；交易日与事件时间分开；事件时间显式记录时区，展示使用 Asia/Shanghai。财务数据区分报告期与可得时间。账本金额采用固定精度，研究指标可使用浮点数。模拟标记必须贯穿数据及报告。

SQLite 初期保存元数据和小规模数据，后续文件快照通过存储协议扩展。SQLAlchemy 支持迁移准备，但切换 PostgreSQL 前仍需独立验证驱动、数据迁移、约束、精度与并发。当前没有安装 PostgreSQL 驱动，也不声明已经支持 PostgreSQL 运行。

## 已实现的最小持久化

迁移从 `0001_foundation` 至 `0013_financial_data`，含本地身份验证和财务观测版本。一键启动器在启动服务前执行迁移，应用本身不隐式建表。就绪检查要求版本为当前受支持版本且必要表可访问。

## API 与本地边界

API 前缀为 `/api/v1`。请求分配服务端 request ID，并通过 `X-Request-ID` 返回。数据库就绪失败记录异常类型，未处理异常返回通用错误。

浏览器通过同源代理访问 API，后端限制 Host 为回环地址。业务 API 要求有效的本机登录会话，写入及计算提交同时要求写令牌和受信 Origin。模型请求和券商模拟单另需逐次确认。

