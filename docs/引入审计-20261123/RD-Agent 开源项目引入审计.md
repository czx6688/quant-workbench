# RD-Agent 开源项目引入审计

**结论：可试点 Linux 隔离研究服务。** 包作者为 MSRA-MIIC，版权人为 Microsoft Corporation。README 明确当前支持 Linux，多数场景要求可调用 Docker；包元数据的 OS Independent 分类不能作为 Windows 原生运行依据。[官方固定提交](https://github.com/microsoft/RD-Agent/tree/484776c211e4fbbeef03e0ec00d6bbee7362a4f4)

包名 rdagent，Python ≥3.10，分类列出 3.10、3.11，README 安装示例采用 3.10。requirements.txt 为默认依赖，包含模型客户端、Docker SDK、PDF 处理、MLflow、Prefect 等。示例量化镜像使用 PyTorch 2.2.1、CUDA 12.1、cuDNN 8，另装 CatBoost、XGBoost、tables。GPU 默认开启，共享内存默认 16g；CPU 试点需另行验证。

**一次迭代。** fin_factor 启动 qlib_rd_loop，factor_proposal 产生假设，factor_coder 生成和迭代实现，evaluators 检查结果，QlibFactorRunner 合并候选、去重并调用 Qlib 实验。其去重代码按日期计算新旧因子的相关性并与 0.99 比较；这项相关性与预测未来收益的 IC 含义不同。保留每轮提示版本、种子、候选、失败原因和反馈。[循环入口](https://github.com/microsoft/RD-Agent/tree/484776c211e4fbbeef03e0ec00d6bbee7362a4f4/rdagent/app/qlib_rd_loop) · [运行器](https://github.com/microsoft/RD-Agent/tree/484776c211e4fbbeef03e0ec00d6bbee7362a4f4/rdagent/scenarios/qlib/developer/factor_runner.py)

**接口与凭据。** 首期可由队列处理器调用固定 CLI 子命令，内部类按提交封装。官方 Flask UI 默认回环监听，要求 UI_SERVER_AUTH_TOKEN，可通过 Bearer 调用。适配器持有服务令牌，模型网关持有独立模型 Key。关闭含查询串的访问日志，禁止向任务子进程继承模型、工作台或 Docker 凭据。仓库忽略 .env* 和 *.env。报告上传与模型供应商的数据留存需单独授权。

**执行边界。** env.py 的量化配置将宿主 ~/.qlib 以 rw 挂载至 /root/.qlib，任务目录也可写，基础 Docker 网络默认 bridge；默认配置不足以执行不受信代码。专用 Linux VM 内分开控制器与计算容器，计算容器离线、非 root、只读根文件系统，仅任务输出目录可写；禁用特权、宿主命名空间和 socket，限制 CPU、内存、进程、时长与输出量。cache_with_pickle 和 secure_pickle_load 存在于执行路径，缓存限定同一受信运行域，禁用跨任务复用外来缓存。[执行环境](https://github.com/microsoft/RD-Agent/tree/484776c211e4fbbeef03e0ec00d6bbee7362a4f4/rdagent/utils/env.py)

**资源授权。** MIT 覆盖上游授权代码。报告全文、行情、模型服务、权重及 CUDA 镜像各有权利人；默认下载入口不构成再分发授权。本次仅取审计文本和选定源文件。
