import {useEffect, useState} from 'react';
import {Alert, Button} from 'antd';
import {request} from '../../api/backtests';

type Point = {day: string; strategy: number; benchmark: number | null};

export default function NavChart({id, benchmarkName}: {id: string; benchmarkName?: string}) {
  const [points, setPoints] = useState<Point[]>([]);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    let active = true;
    setError('');
    setPoints([]);
    request<{points: Point[]}>(`/backtests/${id}/nav`).then(data => {
      if (active) setPoints(data.points);
    }).catch(e => { if (active) setError(e.message); });
    return () => { active = false; };
  }, [id, retry]);

  if (error) return <Alert type="error" message={error} action={<Button onClick={() => setRetry(v => v+1)}>重试净值图</Button>}/>;
  if (!points.length) return <p>正在读取净值曲线…</p>;
  const values = points.flatMap(p => p.benchmark == null ? [p.strategy] : [p.strategy, p.benchmark]);
  const low = Math.min(1, ...values);
  const high = Math.max(1, ...values);
  const padding = Math.max((high - low) * 0.08, 0.001);
  const y = (value: number) => 150 - (value - low + padding) / (high - low + 2 * padding) * 135;
  const path = (key: 'strategy' | 'benchmark') => points.map((point, index) => {
    const value = point[key];
    if (value == null) return '';
    const x = 52 + 590 * index / Math.max(1, points.length - 1);
    return `${index && points[index-1][key] != null ? 'L' : 'M'}${x.toFixed(2)},${y(value).toFixed(2)}`;
  }).join(' ');
  const benchmark = points.some(point => point.benchmark != null);
  return <figure className="nav-chart"><figcaption><strong>区间净值</strong>　<span>策略 ━</span>　{benchmark && <span>{benchmarkName ?? '基准'} ┄</span>}</figcaption>
    <svg viewBox="0 0 660 180" role="img" aria-label="完整回测区间的每日收盘净值">
      {[high + padding, (high + low) / 2, low - padding].map(tick => <g key={tick}>
        <text x="46" y={y(tick)+4} textAnchor="end">{tick.toFixed(3)}</text>
        <line x1="52" x2="642" y1={y(tick)} y2={y(tick)} stroke="var(--line)"/>
      </g>)}
      <path d={path('strategy')} fill="none" stroke="var(--chart-strategy)" strokeWidth="2.5"/>
      {benchmark && <path d={path('benchmark')} fill="none" stroke="var(--chart-benchmark)" strokeWidth="2" strokeDasharray="6 4"/>}
      <text x="52" y="172">{points[0].day}</text><text x="642" y="172" textAnchor="end">{points[points.length-1].day}</text>
    </svg></figure>;
}
