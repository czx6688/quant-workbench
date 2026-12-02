# 开发约定

## 目录

`frontend/src/api` 存放 API 调用；`App.tsx` 提供顶部导航与概览；数据中心在 features/data-center 中按需加载。`backend/src/quant_workbench/api` 是 HTTP 边界；`data` 是合成契约、生成器、Provider 与 CLI；`infrastructure` 是数据库和快照适配。文档和测试与所属模块一起修改。

## 配置与依赖

后端使用 Pydantic Settings，读取仓库根目录 `.env`，环境变量优先；前缀为 QW_。前端不接收秘密，不在 VITE_* 中存 API 密钥。后端依赖由 pyproject.toml 和 uv.lock 管理，前端由 package.json 和 package-lock.json 管理。CI 使用锁文件安装。

未来使用 Pandas、NumPy、ECharts、Monaco 时再添加依赖。当前没有相应业务，故未提前安装。

## 数据库迁移

在 backend 目录运行 `uv run --locked alembic upgrade head`。修改数据库必须提交迁移，明确升级和回退行为；涉及真实用户数据时需备份及单独评估数据损失。测试只使用临时数据库，覆盖 upgrade → downgrade → upgrade，不对实际用户数据库执行回退。

新增迁移时同步更新 `config.py` 中 REQUIRED_SCHEMA，确保就绪检查与应用支持的结构一致。初期无 ORM 业务模型；引入模型时再配置 Alembic target_metadata，当前迁移为手写，不能依靠 autogenerate 检测业务变化。

## 验证

- Pytest：迁移缺失/恢复、可重复升级、升降级、版本不匹配、Host 拒绝、环境配置。
- Vitest + Testing Library：正常状态、后端断开与重试、数据库未就绪、模块导航。
- TypeScript 与 Vite：类型检查和生产静态构建。
- CI：Windows 和 Linux 后端测试；Linux 前端测试与构建。

前端组件测试与真实浏览器验收分别执行。验收脚本用独立 SQLite、生产构建和 Edge 核对数据、因子、回测、模型审批与模拟交易。发布前检查敏感信息、数据来源、许可证和依赖。 [浏览器验收](research-acceptance.md)

每次只完成已明确的小任务，提交说明包含修改、验证结果、限制和下一步；不默认继续下一项业务实现。

