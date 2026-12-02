# AI Provider 与 Agent Adapter 架构及验收

QuantWorkbench 首次启动时没有模型服务，也没有任务绑定。用户在「AI 工作台」的「模型服务与 Agent」中新增服务，选择协议、填写 API Base URL、模型 ID 和凭据，保存后可以查询模型和测试连接。「任务与模型绑定」分别控制研究助手、普通模型挖掘和每个 Agent 实例。模板、人工表达式、基础因子和事件回测可以离线使用。

## 此次修改的范围

原有工作台支持一组由用户显式配置的 Chat Completions 环境变量。RD-Agent 已有独立 Linux 控制器，Qlib 已有受限表达式与隔离计算路径。此次新增模型服务注册表、任务绑定、Agent 适配接口及配置页面，沿用原有任务队列、因子审核、策略编辑器和 EVENT 回测。数据库迁移 `0015_ai_profiles` 新增三张表，初始均为空。原有数据库可由工作台启动器升级。

| 能力 | 使用方式 |
| --- | --- |
| 可直接使用 | 页面管理多个服务和模型，按任务选择模型，使用内置 RD-Agent 或注册符合队列协议的新实例 |
| 需要适配 | 新的模型请求格式在协议层添加编码与解析。其他 Agent 框架实现 JSON 队列协议，或在后端注册可信适配器 |
| 不能直接使用 | 任意模型生成的 Python、未经校验的 Qlib 字符串、远程下载并运行的 Agent 插件、用 Qlib 研究指标替代 EVENT 回测 |

## Provider 接口

调用方依赖 `AIProvider.generate(message)`。模型服务管理负责解析服务 ID、模型 ID 和配置版本，协议层负责构造请求、认证头和解析响应。工作台不会依据服务名称选择端点。比如名为 DeepSeek 的测试服务与另一家兼容服务使用相同协议，可以独立配置、切换和删除。

| 页面中的协议 | Base URL 应指向 | 文本生成 | 可用模型 |
| --- | --- | --- | --- |
| OpenAI 兼容（含 DeepSeek） | 用户服务的 API 根路径，按服务约定包含或省略版本段 | `POST /chat/completions` | `GET /models` |
| Anthropic Messages | 含版本段的 API 根路径，如服务的 `/v1` | `POST /messages` | `GET /models` |
| Google Gemini | 含版本段的根路径，如服务的 `/v1beta` | `POST /models/{id}:generateContent` | `GET /models` |
| 本地 Ollama | 本机服务根地址，包含端口 | `POST /api/chat` | `GET /api/tags` |
| 自定义 JSON API | 自建网关根路径 | `POST /generate`，请求包含 model、prompt、system、parameters，返回 text | `GET /models`，返回含 models 数组的对象 |

每个服务独立保存模型列表、可选的 temperature、top_p、max_tokens、超时（1–60 秒）和最大重试次数（0–2）。临时网络错误、429 和指定 5xx 可以重试。一次探测只展示模型列表第一页的前 200 项。可先保存服务地址，再查询可用模型，点击所需模型并保存；也可直接填写已知的模型 ID。连接测试会向选定模型发送一个短文本请求，计费按该服务规则执行。

协议资料见 [DeepSeek API](https://api-docs.deepseek.com/)、[OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create)、[Anthropic Messages](https://platform.claude.com/docs/en/api/messages/create)、[Gemini generateContent](https://ai.google.dev/api/generate-content) 和 [Ollama Chat](https://docs.ollama.com/api/chat)。

## 模型绑定与密钥

- `ai_profiles` 保存协议、模型列表、地址、请求参数和版本。Windows 下在页面输入的密钥使用当前系统账户的 DPAPI 加密。也可选择后端**进程环境变量** `QW_PROVIDER_KEY_*`，数据库仅保存变量名。其他系统使用环境变量方式。页面只显示密钥是否配置，已经保存的值不能回读。
- `ai_routes` 把一个任务或实例绑定到一个服务和模型。普通模型和 Agent 任务入队时冻结绑定。只切换任务路由时，已提交的任务仍指向原服务。编辑或删除其服务后，尚未取得模型客户端的旧任务会报错，需按新配置重新提交。删除服务仅级联删除指向它的绑定。
- 研究助手沿用预览和人工确认流程。切换模型、修改服务或重启后，旧确认失效。已有显式配置的 `QW_AI_ENDPOINT`、`QW_AI_MODEL` 和可选 `QW_AI_API_KEY` 继续为未绑定的研究助手和普通模型挖掘提供兼容入口，作用域不包含 Agent。
- 服务远程地址要求 HTTPS，本机 HTTP 须有显式端口；拒绝 URL 内的认证信息和查询串。请求经后端独立进程发送，禁用代理和重定向，限制响应大小与总时限。写配置、测试和查询模型均检查登录会话、Origin 和本地写令牌。用户在页面手工输入的密钥仅在保存时提交给本机后端，应用不会将存储的密钥发回浏览器。需要避免在浏览器输入密钥的用户可选择环境变量。
- 团队测试使用单独的 `QW_DATABASE_URL`，例如指向 `var/developer.db` 的绝对 SQLite URL，以及开发进程自己的 `QW_PROVIDER_KEY_DEV`。开发者可在该临时库新增 DeepSeek 服务并输入测试模型 ID。公开配置没有地址、模型或凭据预置。项目忽略 `.env`、`.env.*`、`var/` 和数据库文件，自动化测试使用临时库和夹具凭据。

## Agent 适配与统一研究任务

`ai_agents` 保存实例 ID、显示名与已注册的框架。每个实例使用独立的 `agent:<实例 ID>` 绑定。用户先注册实例并选择模型，再在「AI 因子挖掘 → Agent 任务」选择实例。注册记录与外部控制器进程分别管理，宿主负责启动相应控制器。

`AgentAdapter.submit` 负责向外部框架提交目标、处理模型请求并返回候选及追踪信息。当前注册 `rdagent` 和通用 `json-queue` 两种入口，共用文件协议。队列负责运行、暂停、取消、恢复、失败记录以及重试。模型服务无法指定要执行的程序、文件路径或 Docker 参数。

1. 所有研究通过 `POST /api/v1/mining/jobs` 提交。普通模型使用 `mode=model`，外部实例使用 `mode=agent` 和 `agent_id`。兼容旧的 `mode=rdagent`。状态与历史从 `GET /api/v1/mining/jobs/{id}` 获取。
2. 绑定模型的实例接收 `request-v2.json`，含目标、候选数、模型 ID 和允许的提案工具。控制器原子写入 `model-0.json`、`model-1.json`，每个文件带一个 prompt；工作台用该实例的模型返回对应 `reply-N.json`。每次尝试最多两次调用，队列不携带密钥。内置 RD-Agent 依次生成假设和结构化提案。
3. 控制器原子写入 `proposals.json`，包含 items 与 trace，可声明工具 `propose_factors`。工作台校验候选数、表达式算子、字段、窗口和变换，再调用注册工具 `evaluate_factors`。该工具的行情来源与计算环境均由工作台决定。外部 Agent 的 Qlib 计算使用隔离的禁网容器。
4. 每次尝试有独立目录。取消、暂停或超时后的 `closed.json` 通知控制器终止，取消后的结果不能入库。已经发给服务商的请求可能仍在远端处理。失败或取消可通过任务动作重试。
5. `GET /api/v1/mining/factors/{id}` 在原报告之外返回统一的 `research_output`，包括假设、表达式、金融逻辑、实验与审核状态、数据上下文、评价指标、优化建议和研究记录 ID。建议可以为空。原始实验、提案和工具调用保留在研究记录。审核通过的因子沿用既有流程进入策略编辑器，策略收益由工作台 EVENT 引擎计算。

内置实例沿用 `QW_RD_SPOOL`。其他实例使用 `QW_AGENT_SPOOL_ROOT/<实例 ID>`；若未指定该根目录，则使用与内置目录同级的 `<内置目录名>.agents/<实例 ID>`。每个控制器只挂载自己的实例目录为 `/queue`。配置独立模型后，使用包含新版 `service.py` 的控制器镜像，控制器可完全禁网。旧版独立配置仍可使用 v1 队列，自行指定 `CHAT_MODEL` 和模型连接参数。计算队列 `QW_RD_COMPUTE_SPOOL` 由可信宿主调度。[容器构建与部署](因子挖掘/RD-Agent集成说明.md)

## 实测结果 · 2026-11-23

| 检查 | 实际结果 |
| --- | --- |
| 后端全量回归 | **172 通过**，耗时 201 秒。唯一警告来自 Starlette 测试客户端的依赖弃用提示 |
| Provider 与 Agent 专项 | 全量测试包含 **11 项**专项用例，更换随机测试凭据后单独复跑 11 项全部通过。覆盖五种协议、多模型与双实例绑定、在途取消、明文回显拦截和无模型的实际 Qlib 计算 |
| 前端回归 | **9 个测试文件、22 项通过**，生产构建成功 |
| 真实 Edge 浏览器 | 空库登录 → 保存服务地址 → 查询并添加模型 → 测试连接 → 绑定因子挖掘 → 生成候选 → Qlib 报告 → 审核入库 → 保存策略 → EVENT 回测显示已完成 |
| 真实 Linux RD-Agent 和 Qlib 容器 | 绑定模式下，禁网控制器通过宿主完成 **2 次**模型调用；隔离 Qlib 返回 **804 个合成评价样本**，候选进入待审核。旧版独立控制器配置另跑一次也成功 |
| 第二种 Agent | 注册通用 JSON 队列实例，外部测试工作者实际收发请求，用实例独立模型返回候选；检查工具调用历史与关闭标记。本用例替换计算器，真实容器计算另由上一项覆盖 |
| Git 忽略检查 | `.env`、`.env.dev` 和开发库路径命中忽略规则。受检凭据和数据库文件模式中，Git 仅跟踪公开的 `.env.example` |

本地记录保存在忽略目录 `var/ai-release-regression.log`、`var/ai-protocol-acceptance.log`、`var/provider-ui-tests.log` 和 `var/provider-build.log`。容器验收使用本机已有的固定版运行时，并只读挂载当前控制器源码。部署旧镜像的用户需重建控制器镜像才能使用 v2 队列。

## 十项验收的覆盖方式

后端专项测试位于 `backend/tests/test_provider_registry.py`，使用实际 HTTP 请求、临时数据库和不同协议的本机端点。浏览器脚本 `scripts/check-mining-flow.py` 从一个空配置库启动。容器脚本 `scripts/check-rdagent.ps1 -Routed` 使用已安装的固定版本运行时和当前控制器代码。三者都不依赖云端账户、真实 API Key 或券商。

| 验收项 | 验证路径 |
| --- | --- |
| 1. 空配置下工作台可用 | 断言服务列表为空、助手未启用，实际运行模板和人工表达式并读取 Qlib 指标 |
| 2–3. DeepSeek 和其他兼容 API | 保存并回读 DeepSeek 官方 Base URL；两个具名服务分别通过本机兼容端点发出模型发现与生成请求 |
| 4. 多模型 | 一个服务保存两个模型，绑定后核对请求与任务快照 |
| 5. Agent 独立配置 | 两个实例分别绑定不同服务和模型，发出实际回环请求；缺少独立绑定的注册实例提交失败。另用真实 RD-Agent 容器验证两次模型请求 |
| 6. 切换 Provider | 切换研究助手绑定，验证新服务生效及旧审批失效 |
| 7. 本地服务 | Ollama 协议夹具接收实际 `/api/tags` 与 `/api/chat` 请求。浏览器流程也使用本机服务 |
| 8. 删除隔离 | 删除一个服务，检查其绑定清除；另一个服务、模型与 Agent 仍可用 |
| 9. 密钥保护 | 检查公开读写响应、错误响应、测试日志和 SQLite 中的密钥列。服务反射夹具密钥时，后端丢弃响应 |
| 10. 更换供应商 | 同一套助手、Agent 和因子挖掘入口通过绑定解析服务；协议测试覆盖五种传输格式，浏览器完整链路覆盖选定的兼容服务 |

线上账号权限、实际云端模型质量、配额和计费，以及安装特定 Ollama 模型后的生成表现，需要在对应用户环境另行验证。
