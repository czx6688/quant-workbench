# 量化工作台

量化工作台是一套在 Windows 本机运行的 A 股日频研究工具。你可以导入自己的行情和财务数据，挑选因子并保存成策略，再查看回测净值、成交、持仓和各项指标。

AI 因子挖掘支持独立 Qlib 计算、候选审核、因子版本入库和事件回测。[安装、使用与验收记录](docs/因子挖掘/项目启动说明.md)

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

## 导入数据并运行回测

1. 在「数据中心」选择 CSV 文件或整个目录，也可以用自己的付费数据接口获取行情。CSV 按列名识别，列顺序不限。单证券文件可用文件名识别代码。请选择不复权行情，目录导入会跳过文件名标明为前复权或后复权的文件。[行情导入格式](docs/batch-import.md) · [数据接口](docs/external-interfaces.md)
2. 使用财务因子时，在行情快照下导入财报或基本面数据。需要按历史成分选股或纳入公司行动时，也在这里绑定相应资料。[财务数据](docs/financial-data.md) · [历史成分与公司行动](docs/market-history.md)
3. 在「因子研究」组合指标并保存为策略，或在「策略研究」保存等权、动量或受限 Python 策略。[因子组合](docs/factor-research.md) · [Python 策略](docs/python-runner.md)
4. 进入「回测中心」，选择已保存的策略，设置日期、股票池、资金和交易成本。收盘决策默认在下一交易日开盘撮合。若持仓证券缺少行情，回测会停止并给出原因。[回测规则](docs/backtest-semantics.md)

## AI 服务与 Agent

首次启动时服务列表为空。在「AI 工作台」的「模型服务与 Agent」中添加服务，然后分别为研究助手、因子挖掘或 Agent 实例选择模型。无 API 时可以使用人工表达式和本地模板。[架构、配置和验收记录](docs/AI服务与Agent适配架构.md)

## AI 工作台与模拟交易

「AI 工作台」提供可复制的研究提示词，也可以在「研究助手」中向已配置的模型提问。模拟交易界面支持富途 A 股模拟和 Alpaca 美股模拟，券商连接限定在模拟交易环境。[AI 工作台使用说明](docs/ai-and-paper.md) · [券商模拟接口](docs/external-interfaces.md) · [安全说明](SECURITY.md)

开发和验收入口见 [Agent 阅读指南](readme_agent.md)。

## 开源许可

项目源码采用 MIT 许可证。[项目许可证](LICENSE) · [第三方声明](THIRD_PARTY_NOTICES.md)
