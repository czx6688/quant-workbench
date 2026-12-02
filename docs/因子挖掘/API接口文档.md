# API 接口文档

全部路径相对于 /api/v1/mining。读取需要已登录会话，写请求复用工作台的回环 Origin 和 X-Workbench-Token（从 /api/v1/session 取得）。请求体默认为 JSON，上传端点接受原始字节。详细类型可在已登录的 /api/v1/openapi.json 查询。

| 方法 | 路径 | 请求与响应 |
|---|---|---|
| GET | /sources | 可用研究源，含数据性质及导入标识。 |
| POST | /sources/upload?name=...&source=... | CSV/Parquet 字节，最大 16 MB，返回数据源记录。source 为 USER MARKET DATA、SYNTHETIC DATA 或 EXAMPLE DATA。 |
| POST | /sources/local?name=...&source=... | 从管理员配置目录复制单个标准行情文件。 |
| POST | /sources/snapshot?identity=... | 按固定数据中心快照导出收盘可见的日线，返回研究源 id。限制 20 万证券日。 |
| POST | /jobs | goal、mode、dataset、horizon、count、min_coverage。创建成功返回 201 及 id。manual 另需 proposal。 |
| GET | /jobs、/jobs/{id} | 最近 100 个任务，或单个任务及全部阶段事件。 |
| POST | /jobs/{id}/{action} | pause、resume、cancel、retry。暂停停止本次计算，恢复或重试会创建新的尝试；每次模型调用可能单独计费。 |
| GET | /factors、/factors/{id} | 候选和库内版本摘要，或完整表达式、逐日评价、实验及操作历史。详情可导出 JSON。 |
| GET | /library/options | 策略编辑器可选的已审核版本与固定表达式。 |
| POST | /factors/{id}/approve 或 reject | 仅接受待审核版本，approve 同事务正式入库。 |
| POST | /factors/{id}/disable 或 delete | 停用已审核版本；逻辑删除已停用、未通过或待审核版本。 |
| POST | /factors/{id}/revise?copy=false | 请求体为完整 proposal，返回新研究任务 id。copy=true 创建独立系列；两者均需复算和审核。 |

最小本地演示请求：
```json
{"goal":"验证短期反弹","mode":"template","dataset":"synthetic-v1","horizon":5,"count":1,"min_coverage":0.5}
```

创建后轮询 /jobs/{id}。succeeded 表示计算完成，相关版本仍需各自通过质量门槛与用户审核。非法结构返回 422；状态冲突返回 409；未登录或本地写令牌失效返回 401/403；后台失败保留在 job.error 与实验事件中。
