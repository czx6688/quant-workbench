# 量化工作台

量化工作台是一套 Windows 本机运行的 A 股日频研究工具，支持导入行情、研究和挖掘因子、保存策略并运行历史回测，也可以连接券商模拟账户。

[主界面](#主界面) · [历史回测](#历史回测) · [因子挖掘](#因子挖掘) · [行情导入](#行情导入) · [模拟交易](#模拟交易) · [安装与启动](#安装与启动)

截图使用生成的示例行情和券商测试账户。

## 主界面

概览集中显示已导入行情、因子版本、已保存策略和最近回测任务，并提供各功能入口。AI 工作台可复制研究提示词，也可通过配置好的模型使用研究助手。[AI 工作台使用说明](docs/ai-and-paper.md)

![工作台概览与研究功能入口](docs/screenshots/overview.png)

## 历史回测

在「因子研究」组合指标，或在「策略研究」保存等权、动量、多因子组合和受限 Python 策略。在「回测中心」选择行情快照、股票池、日期、资金、费用和基准。默认以收盘信号在下一交易日开盘尝试成交。[因子组合](docs/factor-research.md) · [Python 策略](docs/python-runner.md)

回测完成后可查看策略与基准净值、收益与回撤、逐日持仓及成交，也可按冻结配置重跑。遇到持仓证券缺少行情时，回测会停止并指出缺口。[回测规则](docs/backtest-semantics.md)

![历史回测的收益指标、比较基准和净值曲线](docs/screenshots/backtest.png)

## 因子挖掘

填写研究方向，选择本地模板、人工表达式、已配置的 AI 模型或独立 Agent。工作台通过 Qlib 计算 IC、Rank IC、覆盖率、分组收益和换手，候选审核入库后可带入策略编辑器。[因子挖掘使用说明](docs/因子挖掘/AI因子挖掘模块使用说明.md)

可使用合成日线、工作台行情快照或上传的 CSV、Parquet 数据。启动前先安装独立 Qlib 环境。使用模型或 Agent 时，在「AI 工作台」的「模型服务与 Agent」绑定相应配置。[挖掘模块安装](docs/因子挖掘/项目启动说明.md) · [模型和 Agent 配置](docs/AI服务与Agent适配架构.md)

![Qlib 因子评价报告，含覆盖率、Rank IC 和分组收益](docs/screenshots/factor-mining.png)

## 行情导入

「数据中心」支持选择多个 CSV 文件或整个目录，也可通过自己的 Tushare Pro 权限获取行情。导入时按列名识别字段，校验价格关系和重复记录，完成后可查看每只证券的覆盖日期并选作回测数据。请使用不复权日线。[CSV 导入格式](docs/batch-import.md) · [数据接口](docs/external-interfaces.md)

可在同一行情快照下绑定财务数据、历史股票池成分和公司行动。[财务数据](docs/financial-data.md) · [历史成分与公司行动](docs/market-history.md)

![行情批量导入后的快照校验和逐证券覆盖结果](docs/screenshots/market-import.png)

## 模拟交易

支持富途 OpenD 的 A 股模拟账户和 Alpaca Paper 的美股模拟账户。连接后可查看资金、持仓和委托。填写股票代码、方向、数量和限价，核对后提交订单。券商标记为可撤的委托可以撤销。[券商模拟接口](docs/external-interfaces.md) · [安全说明](SECURITY.md)

![Alpaca Paper 模拟账户的资金、持仓和限价委托](docs/screenshots/paper-trading.png)

## 安装与启动

需要 Python 3.11–3.13（推荐 3.12）、uv 和 Node.js 22.12 及以上版本。第一次使用，在项目根目录打开 PowerShell 安装依赖。

```powershell
Set-Location backend
uv sync --locked
Set-Location ../frontend
npm.cmd ci
```

回到项目根目录，双击 [`启动工作台.cmd`](启动工作台.cmd)。启动器会升级本地数据库、启动服务并用默认浏览器打开工作台。关闭启动窗口即可停止服务。

首次登录使用账号 `admin`，初始密码为 `123456`。可以在页面里自行修改密码。网页在 `http://127.0.0.1:5173` 打开，默认数据保存在 `var/workbench.db`。[账户与登录](docs/auth.md)

开发和验收入口见 [Agent 阅读指南](readme_agent.md)。

## 开源许可

项目源码采用 MIT 许可证。[项目许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
