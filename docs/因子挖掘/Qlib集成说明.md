# Qlib 集成说明

适配器位于 integrations/qlib_adapter。worker 启动时检查 pyqlib 的 PEP 610 direct_url.json 与审计提交。每个作业在独立 Python 进程初始化 provider，以一个 D.features 请求提取所有候选的基础列和受信算子。宿主 Python 环境只传输 JSON，不导入 Qlib。

**数据契约**。CSV/Parquet 按 date、symbol、close、volume 读取，可选 amount。日线日期不得重复或包含盘中时间，价格为元，量为股，金额为元；股票代码保留前导零。数据性质由提交方声明。固定种子合成集有 12 个虚构标的及 72 个工作日，仅用于测试。导入目录/上传/快照的内容按 SHA-256 固定。适配器把证券映射到任务私有代码，写交易日历和小端 float32 bin。量价窗口不足、无穷值、分母为零和缺失值不会计为有效预测。

**原生 provider 与扩展**。可信部署代码可调用 worker.compute(spec,scratch)，传 provider_uri、symbols、frequency、start/end、horizon、expressions、dataset 与 source。每次需传独立 scratch。设置 include_values=true 可导出最多 20000 个带证券和日期的数值。现有原生日历与 features 支持按 freq 读取；本次文件转换及 Web 入口仅实现日线。第三方行情可先经工作台数据中心生成快照，或将标准 CSV/Parquet 提交到 upload API。凭据由数据提供方管理。

**评价口径**。固定信号日收盘，标签为 h 个面板交易日后的收盘价比值减一。Qlib calc_ic 与 SigAnaRecord 使用同一 Pearson、Spearman 实现。平均值按有效日期等权，标准差取样本标准差，ICIR 不年化。有效样本数对齐信号与标签，覆盖率以完整证券日历面板为分母。按信号分三组，证券代码作并列时的稳定次序；组内标签缺失则该组当日不计，分组收益为可用日期的平均持有期收益。多空为最高组减最低组，高分组单边换手按相邻可形成组合的等权持仓重叠计算。多期标签可重叠。相关性按同批候选两两计算同日横截面 Pearson 后取均值。报告记录原始窗口和目标，可与相同样本及口径作比较。

**Qlib 工作流边界**。Alpha158 提供预定义特征集合，其中 alpha158_ma 调用 Alpha158DL 的原始 MA 定义。许多其他特征还需 high/low/open/VWAP。当前批准的算子子集直接使用 ops 中的 Ref、Mean、Std、Sum、Min、Max；不在字段不足时构造 Alpha158 替代值。SignalRecord/SigAnaRecord 的预测归档依赖 recorder，工作台复用评价函数并将结果以 JSON 入库。PortAnaRecord 的组合分析与本地事件回测、禄得 EVENT 各自独立。
