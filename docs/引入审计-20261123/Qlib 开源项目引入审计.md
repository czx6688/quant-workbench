# Qlib 开源项目引入审计

**结论：可作为独立研究依赖。** PyPI 发行名为 pyqlib，导入名为 qlib。固定源码版本的行为须以该提交构建物验证，安装同名最新发行包不能保证一致。[官方固定提交](https://github.com/microsoft/qlib/tree/54355232463878d2eebb91fe0ee5fa7fa1f5976c)

| 检查项 | 发现及处置 |
|---|---|
| 环境 | pyproject 声明 Python ≥3.8，README 矩阵列出 3.8–3.12 和 Windows/Linux/macOS。优先以独立 3.12 环境验证 wheel。源码构建涉及 Cython、NumPy 和本机编译工具链。Docker 可选。 |
| 计算接口 | qlib.init 指向私有 provider_uri，qlib.data.D.features 按证券、日期和表达式取值。qlib/data/ops.py 实现窗口和引用算子。跨股票排序需显式给定当日股票池。 |
| 研究与评价 | Alpha158 等特征集适合做对照。以训练、验证、留出期组织实验，SignalRecord 产生预测，SigAnaRecord 评价 IC/RankIC，PortAnaRecord 可做研究组合分析。保存评价区间、标签跨度及成本口径。 |
| 挖掘分工 | Qlib 提供计算、数据处理和实验记录。研究假设、代码生成和反馈迭代交给 RD-Agent。qrun 配置具有加载类和执行工作流的能力，仅由受信模板产生。 |
| 依赖与资源 | 默认依赖包括 MLflow、dill、Redis 客户端、LightGBM、PyArrow 等。客户端依赖不等于必须部署 Redis 服务。RL 额外依赖涉及 torch、numpy<2。 |
| 授权 | 仓库 LICENSE 为 Microsoft Corporation 的 MIT。README 指向 Yahoo Finance 来源数据；数据访问、衍生及分发权须按来源取得。示例模型实现与外部预训练权重分别登记。 |
| 信任边界 | 禁止接收外部 pickle、dill、joblib 或 MLflow 模型制品作为工作台输入。Qlib 启动配置和模型加载限定在独立研究环境。 |

[安装与数据说明](https://github.com/microsoft/qlib/tree/54355232463878d2eebb91fe0ee5fa7fa1f5976c/README.md) · [构建及依赖](https://github.com/microsoft/qlib/tree/54355232463878d2eebb91fe0ee5fa7fa1f5976c/pyproject.toml) · [评价实现](https://github.com/microsoft/qlib/tree/54355232463878d2eebb91fe0ee5fa7fa1f5976c/qlib/workflow/record_temp.py)
