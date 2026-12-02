# Python 因子与策略

因子和策略页面提供 Python 预览。预览输入为手动填写的收盘价和 JSON 参数，提交后可查看单次输出。保存为 Python 计算策略后，回测中心可选择该版本。已保存的 Python 因子可在因子截面研究中选择相应版本和回看期。Python 草稿仍可以保存未完成代码。

## 输入与输出

- 因子入口为 `def factor(closes, params):`。它接收一只证券从早到晚的收盘价，返回有限数字或代表缺失的 `None`。使用历史快照时，N 日回看需要连续 N+1 个已可见的收盘价。行情以整数分提供。
- 策略入口为 `def strategy(closes, params):`。它接收以证券代码为键、按时间排序的收盘价字典，参数包含 `lookback`、`top` 和 `target_weight`。每只证券最多传入最近 N+1 条已可见的收盘价，单位为整数分。预热或稀疏行情的序列可能更短。
- 策略输出当前股票池内证券的目标仓位字典。权重在 0 到 1 之间，总和至多为 1。回测将权重向下取整至 8 位小数，并按原有仓位和交易规则运行。空字典代表目标仓位为零。
- 开盘前的策略只看到之前收盘价。收盘决策可使用当日已可见收盘价，产生的订单在后续开盘尝试成交。版本和运行清单记录源码、参数、解释器版本和代码哈希。
- 选择历史元数据时，收盘价按信号时点已生效的公司行动调整，并四舍五入到分。 [复权口径](market-history.md)

一个回看期动量因子示例。

```python
def factor(closes, params):
    window = params["lookback"]
    if len(closes) <= window:
        return None
    return closes[-1] / closes[-1 - window] - 1
```

一个按预热完整的证券等权分配的策略。

```python
def strategy(closes, params):
    ready = [symbol for symbol in closes if len(closes[symbol]) > params["lookback"]]
    return {symbol: params["target_weight"] / len(ready) for symbol in ready}
```

## 语法与资源限制

`python_subset_v1` 将源码解析为语法树，以自有解释器执行其中的数据运算。可使用变量赋值、`if`、`return`、数字运算、比较、布尔逻辑、索引、切片、JSON 式字面量，以及单个 `for` 子句的列表或字典推导式。可调用的函数为 `len`、`abs`、`round`、`sum`、`min`、`max`、`mean`、`sorted`、`range`。这些函数按位置传参。`sum` 和 `mean` 使用浮点数汇总。`sorted` 支持标量和小型标量元组。`params` 为有限大小的 JSON 对象。

解释器直接处理解析后的语法节点。运行时的能力限于收盘价、JSON 参数和上面列出的纯数据操作。导入、对象属性访问、用户函数调用、循环语句、递归和集合就地修改会触发语法错误。通用 Python 和第三方库需要独立的操作系统沙箱方案。

单次运算最多使用 320 个语法节点、24 层嵌套和 300,000 个计费操作。最长收盘价序列为 504 条。每次策略计算最多接收 100,000 条收盘价。超限时返回原因并停止该次计算。

预览请求最大 256 KiB，本机并发上限为 2。预览由单独进程执行，仅继承 Windows 所需的系统目录参数。Windows Job Object 和 Linux 资源限制将内存上限设为 128 MiB，并限制约 2 秒 CPU 时间。预览父进程在 4 秒后终止超时子进程。平台无法启用资源限制时拒绝预览。回测使用独立回测进程，Python 计算策略整个任务最多运行 120 秒并支持取消。因子截面研究与回测使用同一个受限解释器和相应任务预算。
