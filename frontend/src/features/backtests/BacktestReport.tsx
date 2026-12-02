import {useEffect, useState} from 'react';
import {Alert, Button} from 'antd';
import {getBacktestReport, type BacktestReport as Report} from '../../api/backtests';
import NavChart from './NavChart';
import ResultPages from './ResultPages';

const fields = [
  ['total_return', '总收益率', 'percent'],
  ['final_equity_cents', '累计资产（万）', 'asset'],
  ['annual_return', '年化收益率', 'percent'],
  ['max_drawdown', '最大回撤', 'percent'],
  ['sharpe', '夏普比', 'ratio'],
  ['sortino', '索提诺比', 'ratio'],
  ['calmar', '卡玛比', 'ratio'],
  ['average_daily_turnover', '日均换手', 'percent'],
  ['trading_periods', '交易周期', 'count'],
  ['winning_periods', '盈利周期', 'count'],
  ['losing_periods', '亏损周期', 'count'],
  ['period_win_rate', '胜率', 'percent'],
  ['profit_loss_ratio', '盈亏比', 'ratio'],
  ['average_period_return', '平均每周期收益', 'percent'],
  ['max_period_gain', '最大单周期盈利', 'percent'],
  ['max_period_loss', '最大单周期亏损', 'percent'],
  ['max_drawdown_days', '最大回撤持续天数', 'count'],
] as const;

function format(value: number | null | undefined, unit: typeof fields[number][2]) {
  if (value == null) return '—';
  if (unit === 'percent') return (value * 100).toFixed(2) + '%';
  if (unit === 'asset') return (value / 1_000_000).toFixed(2);
  return unit === 'count' ? String(value) : value.toFixed(2);
}

export default function BacktestReport({id, frequency, receivables}: {id: string; frequency: unknown; receivables: boolean}) {
  const [report, setReport] = useState<Report>();
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setError('');
    getBacktestReport(id).then(data => {if (active) setReport(data);})
      .catch(failure => {if (active) setError(failure.message);});
    return () => {active = false;};
  }, [id, retry]);

  return <>
    {error && <Alert type="error" message={error} action={<Button onClick={() => setRetry(value => value + 1)}>重试指标</Button>}/>}
    {report ? <>
      <p className="backtest-benchmark"><strong>比较基准</strong> {report.benchmark_name}
        <span>基准收益率 {format(report.benchmark_nav == null ? null : report.benchmark_nav - 1, 'percent')}</span>
        <span>超额收益 {report.excess_return == null ? '—' : `${(report.excess_return * 100).toFixed(2)} 个百分点`}</span>
      </p>
      <h3>收益与风险指标</h3>
      <dl className="backtest-metrics">{fields.map(([key, label, unit]) => <div key={key}>
        <dt>{label}</dt><dd>{format(report.metrics[key], unit)}</dd>
      </div>)}</dl>
      <details className="form-note"><summary>指标口径</summary>
        <p>本次每{frequency === 'weekly' ? '周' : '个交易日'}计一个交易周期，含区间首尾的部分周期。胜率为盈利周期占全部周期的比例，盈亏比为平均盈利周期收益除以平均亏损周期损失的绝对值。</p>
        <p>日均换手按单边口径计算，年化按 252 个交易日、无风险收益率为零。最大回撤持续天数按净值连续低于前高的最长交易日数计算。分母为零或缺少样本的指标显示「—」。</p>
      </details>
    </> : !error && <p role="status">正在计算回测指标…</p>}
    <NavChart id={id} benchmarkName={report?.benchmark_name}/>
    <ResultPages id={id} receivables={receivables}/>
  </>;
}
