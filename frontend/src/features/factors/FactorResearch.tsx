import {useEffect, useRef, useState, type ReactNode} from 'react';
import {Alert, Button, Table} from 'antd';
import type {DatasetSummary} from '../../api/datasets';
import {listFinancial, type FinancialVersion} from '../../api/financial';
import type {HistoryVersion} from '../../api/marketHistory';
import {researchFactors, type CatalogFactor, type FactorSelection, type FactorVersion, type ResearchParameters, type ResearchResult} from '../../api/factors';
import FactorConfiguration, {type EditableFactor} from './FactorConfiguration';

const textValue = (value: number | null, percent = false) => value === null ? '—'
  : percent ? `${(value * 100).toFixed(2)}%` : value.toLocaleString('zh-CN', {maximumFractionDigits: 4});

export default function FactorResearch({dataset, versions, history, catalog, factors, picker, onChange, choose, createStrategy}: {
  dataset?: DatasetSummary; versions: FactorVersion[]; catalog: CatalogFactor[];
  history: {items: HistoryVersion[]; error: string}; factors: EditableFactor[];
  picker: ReactNode;
  onChange: (next: EditableFactor[]) => void; choose?: () => void; createStrategy?: (selection: FactorSelection) => void;
}) {
  const [day, setDay] = useState(dataset?.end ?? '');
  const [session, setSession] = useState<ResearchParameters['session']>('close');
  const [missing, setMissing] = useState<ResearchParameters['missing']>('exclude');
  const [symbols, setSymbols] = useState('');
  const [evaluate, setEvaluate] = useState(false);
  const [horizon, setHorizon] = useState(5);
  const [result, setResult] = useState<{data: ResearchResult; signature: string}>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [historyId, setHistoryId] = useState('');
  const [universe, setUniverse] = useState('');
  const [financeId, setFinanceId] = useState('');
  const [finance, setFinance] = useState<FinancialVersion[]>([]);
  const [financeError, setFinanceError] = useState('');
  const form = useRef<HTMLFormElement>(null);
  const metadata = history.items.find(item => item.id === historyId);
  const usesFinance = factors.some(factor => catalog.some(item => item.id === factor.kind && item.requires_financial));
  const offersFinance = usesFinance || factors.some(factor => catalog.some(item => item.id === factor.kind && item.financial_fields?.length));
  const cleanFactors = factors.map(({key: _key, ...item}) => item);
  const signature = JSON.stringify(cleanFactors);

  useEffect(() => {
    const snapshot = dataset?.id;
    if (!snapshot) return;
    let disposed = false;
    void listFinancial(snapshot).then(value => {if (!disposed) setFinance(value.items);})
      .catch(failure => {if (!disposed) setFinanceError(failure.message);});
    return () => {disposed = true;};
  }, [dataset?.id]);

  return <section className="backtest-form" id="factor-combination">
    <div className="section-heading"><h2>截面因子组合与评价</h2>
      <div className="research-actions">{picker}
        {choose && <Button onClick={choose}>{dataset ? '更换研究快照' : '选择研究快照'}</Button>}
      </div>
    </div>
    {dataset && <p className="form-note">快照 {dataset.id.slice(0, 12)} · {dataset.start} 至 {dataset.end}</p>}
    {!factors.length && <p className="form-note">选取打分因子后，可以评价组合或创建回测策略。</p>}
    <form ref={form} onChange={() => {setResult(undefined); setError('');}} onSubmit={async event => {
      event.preventDefault();
      if (!dataset || !factors.length) return;
      setBusy(true);
      setResult(undefined);
      setError('');
      const chosen = symbols.toUpperCase().split(/[\s,，、]+/).filter(Boolean);
      try {
        const data = await researchFactors({
          snapshot: dataset.id, day, session, missing, factors: cleanFactors,
          symbols: !universe && chosen.length ? [...new Set(chosen)] : undefined,
          forward_horizon: evaluate ? horizon : undefined,
          market_history_id: historyId || undefined,
          historical_universe: universe || undefined,
          financial_version_id: offersFinance && financeId ? financeId : undefined,
        });
        setResult({data, signature});
      } catch (failure) {
        setError(failure instanceof Error && failure.name === 'TimeoutError'
          ? '因子计算等待超时，请缩小研究范围后重试'
          : failure instanceof Error ? failure.message : '因子计算失败');
      } finally {
        setBusy(false);
      }
    }}>
      <fieldset className="research-fields" disabled={busy}>
        <FactorConfiguration items={factors} catalog={catalog} versions={versions} onChange={onChange}/>
        {factors.length > 0 && <div className="backtest-fields">
          <label>缺失处理<select value={missing} onChange={e => setMissing(e.target.value as ResearchParameters['missing'])}>
            <option value="exclude">任一因子缺失即排除</option><option value="neutral">缺失因子记为中性分</option>
          </select></label>
          {dataset && <>
            <label>截面日期<input type="date" required min={metadata?.coverage_start ?? dataset.start} max={metadata?.coverage_end ?? dataset.end} value={day} onChange={e => setDay(e.target.value)}/></label>
            <label>截面观察时点<select value={session} onChange={e => setSession(e.target.value as ResearchParameters['session'])}>
              <option value="close">收盘后 16:00</option><option value="open">开盘前 09:25</option>
            </select></label>
            {history.items.length > 0 && <label>历史元数据版本<select value={historyId} onChange={e => {
              setHistoryId(e.target.value);
              setUniverse('');
              const version = history.items.find(item => item.id === e.target.value);
              if (version) setDay(current => current >= version.coverage_start && current <= version.coverage_end ? current : version.coverage_end);
            }}><option value="">使用原始价格</option>
              {history.items.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id.slice(0, 8)}</option>)}
            </select></label>}
            {metadata && metadata.universes.length > 0 && <label>历史股票池<select value={universe} onChange={e => setUniverse(e.target.value)}>
              <option value="">使用快照或自选证券</option>
              {metadata.universes.map(pool => <option key={pool.key} value={pool.key}>{pool.name}</option>)}
            </select></label>}
            {!universe && <label>研究范围<input value={symbols} onChange={e => setSymbols(e.target.value)} placeholder="留空使用整个快照，或填入逗号分隔的代码"/></label>}
            {offersFinance && <label>财务数据版本<select value={financeId} onChange={e => setFinanceId(e.target.value)}>
              <option value="">未选择财务数据</option>
              {finance.map(item => <option key={item.id} value={item.id}>{item.source} · {item.id.slice(0, 8)}</option>)}
            </select></label>}
          </>}
        </div>}
        {usesFinance && (!dataset || !financeId) && <p className="form-note">基本面和财报指标依赖与行情快照绑定的财务数据版本，可在数据中心导入。</p>}
        {dataset && factors.length > 0 && <div className="research-evaluation">
          <label><input type="checkbox" checked={evaluate} onChange={e => setEvaluate(e.target.checked)}/> 计算远期收益与 IC / RankIC</label>
          {evaluate && <div className="backtest-fields"><label>远期跨度（交易日）<input type="number" min={1} max={252} required value={horizon || ''} onChange={e => setHorizon(Number(e.target.value))}/></label></div>}
        </div>}
      </fieldset>
      {factors.length > 0 && <div className="research-actions">
        {dataset && <Button type="primary" htmlType="submit" loading={busy}>计算因子组合</Button>}
        {createStrategy && <Button disabled={busy} onClick={() => {
          if (form.current?.reportValidity()) createStrategy({factors: cleanFactors, missing});
        }}>用组合创建策略</Button>}
      </div>}
      {busy && <p role="status" className="form-note">正在校验行情与财务版本并计算截面。</p>}
      {factors.some(factor => factor.kind === 'python') && <p className="form-note">Python 因子最多使用 100 只证券，收盘价以分计。</p>}
    </form>
    {history.error && <Alert type="warning" message={history.error}/>}
    {financeError && offersFinance && <Alert type="warning" message={financeError}/>}
    {error && <Alert type="error" message={error}/>}
    {result && result.signature === signature && <ResearchResults result={result.data} catalog={catalog} versions={versions}/>}
  </section>;
}

function ResearchResults({result, catalog, versions}: {result: ResearchResult; catalog: CatalogFactor[]; versions: FactorVersion[]}) {
  const {evaluation} = result;
  const name = (kind: string, id?: string) => kind === 'python'
    ? versions.find(item => item.id === id)?.name ?? 'Python 因子'
    : catalog.find(item => item.id === kind)?.name ?? kind;
  const columns = [
    {title: '证券', dataIndex: 'symbol', key: 'symbol', sorter: (a: ResearchResult['rows'][number], b: ResearchResult['rows'][number]) => a.symbol.localeCompare(b.symbol)},
    ...result.components.map((component, index) => {
      const unit = catalog.find(item => item.id === component.kind)?.unit;
      return {
        title: `${index + 1} · ${name(component.kind, component.version_id)}`, key: `factor-${index}`,
        render: (_: unknown, row: ResearchResult['rows'][number]) => {
          const value = row.values[index];
          return unit === 'inverse_million_cny' && value !== null ? value.toPrecision(5) : textValue(value, unit === 'percent');
        },
      };
    }),
    {title: '组合得分', key: 'score',
      sorter: (a: ResearchResult['rows'][number], b: ResearchResult['rows'][number]) => (a.score ?? -2) - (b.score ?? -2),
      render: (_: unknown, row: ResearchResult['rows'][number]) => textValue(row.score)},
    ...(evaluation ? [{title: '远期收益', key: 'forward_return',
      render: (_: unknown, row: ResearchResult['rows'][number]) => textValue(row.forward_return, true)}] : []),
  ];
  return <div className="research-results">
    <h3>截面结果</h3>
    <p role="status">组合覆盖率 <strong>{textValue(result.coverage, true)}</strong> · 已评分 {result.scored_count} / {result.requested_count} · {result.as_of}{result.price_basis === 'point-in-time-adjusted' ? ' · 时点复权' : ''}</p>
    <ul className="form-note">{result.components.map((component, index) => <li key={index}>
      {index + 1} · {name(component.kind, component.version_id)} · 权重 {textValue(component.normalized_weight, true)} · 覆盖 {component.available_count} / {result.requested_count}
    </li>)}</ul>
    {evaluation && <div className="result-summary" aria-label="截面评价">
      <div>IC<strong>{textValue(evaluation.ic)}</strong></div>
      <div>RankIC<strong>{textValue(evaluation.rank_ic)}</strong></div>
      <div>有效配对<strong>{evaluation.paired_count}</strong></div>
      <div>远期区间<strong>{evaluation.start_day ?? '—'} 至 {evaluation.end_day ?? '—'}</strong></div>
    </div>}
    <Table size="small" rowKey="symbol" dataSource={result.rows} columns={columns} scroll={{x: 'max-content'}}
      pagination={{pageSize: 10, showSizeChanger: false, hideOnSinglePage: true}}/>
  </div>;
}
