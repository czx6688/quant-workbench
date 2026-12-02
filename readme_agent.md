# 量化工作台 Agent 指南

面向使用者的启动和研究流程见 [README.md](README.md)。本文提供开发、验收和维护入口。

## 项目入口

| 路径 | 职责 |
| --- | --- |
| `启动工作台.cmd`、`scripts/start-workbench.ps1` | Windows 本机启动、迁移、健康检查与退出 |
| `backend/src/quant_workbench/main.py` | FastAPI 应用、认证、任务服务和 API 路由 |
| `backend/src/quant_workbench/data/` | 行情解析、财务数据、可用时间、涨跌幅与逐日数据源 |
| `backend/src/quant_workbench/backtest/`、`strategies/` | 回测撮合、组合策略与结果指标 |
| `backend/src/quant_workbench/infrastructure/`、`jobs/` | SQLite 存储、版本校验、后台任务与分块结果 |
| `backend/migrations/` | Alembic 迁移 |
| `frontend/src/features/`、`frontend/src/api/` | React/TypeScript 页面和 API 调用 |
| `backend/tests/`、`frontend/tests/`、`scripts/` | 自动化测试与本地验收工具 |

## 安装、迁移与验证

从仓库根目录在 PowerShell 执行。安装和测试命令分别在各自的目录运行。

```powershell
Set-Location backend
uv sync --locked
uv run --locked pytest
Set-Location ../frontend
npm.cmd ci
npm.cmd test
npm.cmd run build
```

如需手动启动后端，先在 `backend` 执行 `uv run --locked alembic upgrade head`，再执行 `uv run --locked uvicorn quant_workbench.main:app --host 127.0.0.1 --port 8000`。前端在 `frontend` 运行 `npm.cmd run dev`，开发代理将同源请求转给后端。`/api/v1/health/live` 检查进程，`/api/v1/health/ready` 检查数据库和迁移状态。登录后可读取 `/api/v1/openapi.json`。

端到端浏览器回归可在前端构建后从根目录用已安装的后端 Python 运行 `scripts/check-research-flow.py`。它需要 Node.js 能找到 Playwright 和系统 Edge，也可用 `QW_BROWSER_PATH` 指定浏览器。脚本使用临时数据库，在本地替身上验证模型、数据接口及券商交互。[开发说明](docs/development.md) · [浏览器验收](docs/research-acceptance.md) · [验收记录](docs/validation.md)

## 数据契约

- 行情批量上传经 `POST /api/v1/datasets/batch-files` 校验文件，再经 `batch-finish` 发布不可变快照。快照按内容标识，已上传分片可重试复用。单文件和批量兼容不同起止日期、乱序表头和文件名代码推断。[行情导入协议](docs/batch-import.md)
- 行情价格用未复权整数分，成交量用整数股，换手率用百分点。日线在交易日北京时间 16:00 可用。财务和历史资料各有版本及可用时间，因子和回测按决策时点读取。[财务口径](docs/financial-data.md) · [历史元数据](docs/market-history.md)
- 回测任务冻结快照、策略版本和配置。大批量使用逐日缓存和分块结果，详情中的净值、成交、持仓可分页或按需读取。改动定价、撮合或预热逻辑时，检查公司行动、停牌、历史覆盖和重跑一致性。[回测语义](docs/backtest-semantics.md) · [分块结果](docs/streaming-results.md)

## 本地状态与权限

- 后端只对本机开放。写入接口通过登录会话、来源检查及工作台令牌保护。涉及认证或资金接口的变更同时检查 API 和底层券商适配器，保持模拟环境的限制。[安全说明](SECURITY.md) · [券商接口](docs/external-interfaces.md)
- 日常库默认在 `var/workbench.db`。集成验收把 `QW_DATABASE_URL` 指向临时 SQLite 文件，完成后清理测试库。用户原始数据只读使用。回归样本由测试代码生成和销毁。
- 提交范围使用 `.gitignore` 排除 `.env`、SQLite 数据、行情 CSV、日志、依赖、缓存和构建产物。文档保留可公开的字段说明和汇总结果，运行配置和真实凭据留在本机。

首次发布的暂存核对、GitHub 仓库设置与推送命令见 [GitHub 发布步骤](docs/github-publish.md)。
