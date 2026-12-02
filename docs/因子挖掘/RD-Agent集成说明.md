# RD-Agent 集成说明

控制器运行于固定 Python 3.10 Linux 镜像。service.py 调用 QlibFactorHypothesisGen.gen 与上游 Trace 生成假设，再由上游模型接口将假设转换为受限候选。每个尝试有独立队列目录，包含 request.json、controller.jsonl、proposals.json 或 failed、closed.json。控制器使用文件锁保持单实例。工作台的 RD 队列与普通研究队列分开调度；只有合法候选才会交给独立禁网计算容器。返回的指标经工作台质量校验后进入待审核列表。

构建（项目根目录）：
```powershell
docker build -t qw-qlib-calculation:integration -f integrations/qlib_adapter/Dockerfile .
docker build -t qw-rdagent-controller:integration integrations/rdagent_adapter
docker image inspect -f '{{.Id}}' qw-qlib-calculation:integration
```

工作台配置 QW_RD_SPOOL 与 QW_RD_COMPUTE_SPOOL 为两个不同的专用绝对路径。由可使用 Docker 的可信宿主启动计算调度器，传入计算队列目录和上面查询到的镜像 ID。工作台进程无需访问 Docker API。

```powershell
$image = docker image inspect -f '{{.Id}}' qw-qlib-calculation:integration
.\integrations\rdagent_adapter\compute-host.ps1 -Queue D:\research\compute -Image $image
```

Linux 上确保此目录和继承的组权限允许工作台与 UID/GID 10001 读写，例如管理员预建 setgid 的组共享目录。Windows Docker Desktop 需允许共享该位置。控制器的模型配置与工作台 .env 分开。可信模型网关可通过专用内部 Docker 网络提供兼容接口；控制器配置 CHAT_MODEL、OPENAI_API_BASE、OPENAI_API_KEY，按供应商约定设置 EMBEDDING_MODEL。

Linux 控制器启动示例（替换队列路径、模型网关网络及凭据文件）：
```sh
docker run --rm --name qw-rd-controller --read-only --user 10001:10001 \
  --cap-drop ALL --security-opt no-new-privileges --cpus 1 --memory 2g --pids-limit 128 \
  --network qw-model-gateway --tmpfs /tmp:rw,nosuid,nodev,size=384m \
  --mount type=bind,src=/srv/qw/rd-queue,dst=/queue \
  --env-file /srv/qw/secrets/rd-controller.env qw-rdagent-controller:integration
```

已在「AI 工作台」的「模型服务与 Agent」中绑定实例模型时，请使用新版控制器镜像，无需给控制器传入密钥。将上例的网络改为 `--network none`，省略 `--env-file`，每个实例仅挂载自己的队列目录。[实例、目录和版本协议](../AI服务与Agent适配架构.md)

在「Agent 任务」中提交研究方向、标签和数据源。暂停或取消关闭当前尝试；恢复会重新提交。任务目录只交换 JSON，模型不接收原始行情。控制器只能访问其任务队列与模型网关。计算器由受信宿主调度，仅接收任务参数及只读行情。生成的 Python 不进入计算路径。

完整 fin_factor 的 coder/running/feedback、任意程序执行、SOTA 工件及 checkpoint 恢复尚未开放。QlibFactorRunner 的相关性去重是特征冗余判断；工作台报告中的预测 IC 以未来标签计算。
