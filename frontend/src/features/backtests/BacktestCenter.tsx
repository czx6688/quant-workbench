import BacktestReport from './BacktestReport';
import {jobStatusLabels as statuses} from './jobStatus';
import useMarketHistory from '../data-center/useMarketHistory';
import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Empty, Progress, Tag } from 'antd';
import { getDataset, listDatasets, type DatasetSummary } from '../../api/datasets';
import { getFactorCatalog } from '../../api/factors';
import { listFinancial, type FinancialVersion } from '../../api/financial';
import { getStrategies, type SavedStrategy, cancelJob, getJob, getJobs, getOptions, replayJob, submitJob,
  importIndexBenchmark, type IndexBenchmark, type Job, type JobSummary, type RunParameters } from '../../api/backtests';

const activeStatus = (status:string) => ['queued','running'].includes(status);
const defaults = {cash:'100000',slippage:'5',fee:'0.03',total:'100'};

export default function BacktestCenter({initialStrategy, initialDataset}: {
  initialStrategy?: string; initialDataset?: DatasetSummary;
} = {}) {
  const [strategies,setStrategies]=useState<SavedStrategy[]>([]);
  const [source,setSource]=useState<'builtin'|'local'>(initialDataset?.is_synthetic === false ? 'local' : 'builtin');
  const [decision,setDecision]=useState('close');
  const [benchmark,setBenchmark]=useState('synthetic_equal_weight');
  const [indexBenchmark, setIndexBenchmark] = useState<IndexBenchmark>();
  const [indexBusy, setIndexBusy] = useState(false);
  const [indexError, setIndexError] = useState('');
  const [today,setToday]=useState(()=>{const d=new Date();return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;});
  const [datasets,setDatasets] = useState<DatasetSummary[]>([]);
  const [options,setOptions] = useState<{id:string;name:string;available:boolean}[]>([]);
  const [snapshot,setSnapshot] = useState('');
  const [start,setStart] = useState(''); const [end,setEnd] = useState('');
  const [strategy,setStrategy] = useState(''); const [frequency,setFrequency] = useState('daily');
  const [universe,setUniverse] = useState('synthetic_all'); const [symbols,setSymbols] = useState<string[]>([]);
  const [historyId, setHistoryId] = useState('');
  const [historicalPool, setHistoricalPool] = useState('');
  const [financeId, setFinanceId] = useState('');
  const [finance, setFinance] = useState<{
    snapshot: string; items: FinancialVersion[]; requiredKinds: Set<string>; error?: string;
  }>();
  const [fields,setFields] = useState(defaults);
  const [jobs,setJobs] = useState<JobSummary[]>([]); const [selected,setSelected] = useState('');
  const [job,setJob] = useState<Job|null>(null); const [error,setError] = useState('');
  const [busy,setBusy] = useState(false); const [loading,setLoading] = useState(true); const [retry,setRetry] = useState(0);
  const submission = useRef({payload:'',key:''});
  const initialized = useRef(false);
  const dataset = datasets.find(item => item.id === snapshot);
  const selectedStrategy = strategies.find(item => item.id === strategy);
  const combination = selectedStrategy?.template === 'factor_combo';
  const matchingFinance = finance?.snapshot === snapshot ? finance : undefined;
  const financialRequired = combination && selectedStrategy.factors?.some(factor => matchingFinance?.requiredKinds.has(factor.kind));
  const history = useMarketHistory(snapshot);
  const marketVersion = history.items.find(item => item.id === historyId);
  const dateMinimum = marketVersion?.coverage_start ?? '1990-01-01';
  const dateMaximum = marketVersion && marketVersion.coverage_end < today ? marketVersion.coverage_end : today;
  function chooseSnapshot(id:string, choices=datasets) {
    setSnapshot(id); setSymbols([]);
    setHistoryId(''); setHistoricalPool('');
    setFinanceId('');
    setUniverse(current => current === 'historical' ? 'synthetic_all' : current);
    const chosen = choices.find(item => item.id === id);
    setStart(chosen?.start ?? ''); setEnd(chosen?.end ?? '');
  }
  useEffect(() => {
    let disposed=false;
    setLoading(true); setError('');
    Promise.all([listDatasets(0),getOptions(),getJobs(),getStrategies()]).then(([data,configuration,history,saved]) => {
      if (disposed) return;
      const runnable = saved.items.filter(item => item.template !== 'python_draft');
      const choices = initialDataset && !data.items.some(item => item.id === initialDataset.id) ? [initialDataset, ...data.items] : data.items;
      const firstLoad = !initialized.current;
      setStrategies(runnable);
      setStrategy(current => {
        const chosen = firstLoad ? initialStrategy : current;
        return runnable.find(item => item.id === chosen)?.id ?? runnable[0]?.id ?? '';
      });
      if (firstLoad && !initialDataset &&
        (initialStrategy && localStorage.getItem('qw-data-local') || !choices.some(item => item.is_synthetic) && choices.some(item => !item.is_synthetic))) {
        setSource('local');
      }
      if (configuration.max_date) setToday(configuration.max_date);
      setDatasets(choices); setOptions(configuration.universes); setJobs(history.items);
    }).catch(e => {if(!disposed)setError(String(e.message ?? e));}).finally(()=>{if(!disposed)setLoading(false);});
    return ()=>{disposed=true;};
  },[initialDataset, initialStrategy, retry]);

  useEffect(()=>{
    let disposed=false;
    if(loading)return;
    setBenchmark('synthetic_equal_weight');setSymbols([]);
    const candidates=datasets.filter(d=>d.is_synthetic === (source === 'builtin'));
    const preferred = !initialized.current ? initialDataset?.id : undefined;
    initialized.current = true;
    const id = preferred || localStorage.getItem('qw-data-'+source) || candidates[0]?.id || '';
    if(!id){chooseSnapshot('');return;}
    const known=candidates.find(d=>d.id===id);
    if(known){chooseSnapshot(id);return;}
    setSnapshot('');
    getDataset(id).then(item=>{
      if (disposed) return;
      if (item.is_synthetic !== (source === 'builtin')) throw new Error('行情快照类型不匹配');
      setDatasets(old=>[...old,item]);chooseSnapshot(id,[item]);
    }).catch(()=>{if(!disposed){chooseSnapshot(candidates[0]?.id ?? '');setError('原选定的行情快照已不可用，可在数据中心重新选择。');}});
    return ()=>{disposed=true;};
  },[source,loading]);

  useEffect(() => {
    if (!combination || !snapshot) return;
    let disposed = false;
    setFinance(undefined);
    Promise.all([listFinancial(snapshot), getFactorCatalog()]).then(([result, catalog]) => {
      if (!disposed) setFinance({snapshot, items: result.items,
        requiredKinds: new Set(catalog.items.filter(item => item.requires_financial).map(item => item.id))});
    }).catch(failure => {if (!disposed) setFinance({snapshot, items: [], requiredKinds: new Set(), error: failure.message});});
    return () => {disposed = true;};
  }, [combination, snapshot, retry]);

  useEffect(() => {
    if (!selected) return;
    let disposed=false; let timer:ReturnType<typeof setTimeout>;
    setJob(null);
    async function poll() {
      try {
        const current=await getJob(selected);
        if(disposed)return;
        setJob(current);
        const history=await getJobs(); if(!disposed)setJobs(history.items);
        if(activeStatus(current.status)&&!disposed)timer=setTimeout(poll,1000);
      } catch(e) {if(!disposed)setError(e instanceof Error?e.message:'任务状态读取失败，请点击任务重试');}
    }
    void poll(); return ()=>{disposed=true;clearTimeout(timer);};
  },[selected]);

  async function submit(event:React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const parameters:RunParameters={snapshot,strategy:'equal_weight',strategy_id:strategy,data_source:source,start,end,universe,symbols:universe==='synthetic_custom'?symbols:[],
        market_history_id: historyId || undefined, historical_universe: universe === 'historical' ? historicalPool : undefined,
        financial_version_id: combination && matchingFinance?.items.some(item => item.id === financeId) ? financeId : undefined,
        benchmark_index: benchmark === 'index' ? indexBenchmark : undefined,
        config:{initial_cash_cents:Math.round(+fields.cash*100),frequency,decision_time:decision,benchmark,slippage_bps:+fields.slippage,
          fee_rate:String(+fields.fee/100),position_limit:String(+fields.total/100),lot_size:100}};
      const payload=JSON.stringify(parameters);
      if(submission.current.payload!==payload)submission.current={payload,key:crypto.randomUUID()};
      const created=await submitJob(parameters,submission.current.key);
      submission.current={payload:'',key:''};
      setSelected(created.id); setJobs((await getJobs()).items);
    }catch(e){setError(e instanceof Error?e.message:'提交失败，请重试');}finally{setBusy(false);}
  }
  async function selectIndex(file: File) {
    setIndexBusy(true);
    setIndexError('');
    setIndexBenchmark(undefined);
    try {setIndexBenchmark(await importIndexBenchmark(file));}
    catch (failure) {setIndexError(failure instanceof Error ? failure.message : '指数行情导入失败');}
    finally {setIndexBusy(false);}
  }
  async function operate(action:'cancel'|'replay') {
    if(!job)return;setBusy(true);setError('');
    try {const updated=await (action==='cancel'?cancelJob(job.id):replayJob(job.id));setJob(updated);setSelected(updated.id);setJobs((await getJobs()).items);}
    catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}
  }
  function numberField(key:keyof typeof defaults,label:string,min:number,max:number,step=1) {
    return <label key={key}>{label}<input type="number" value={fields[key]} min={min} max={max} step={step} required onChange={e=>setFields(old=>({...old,[key]:e.target.value}))}/></label>;
  }
  const equalWeightName = '所选股票集合等权买入持有';
  const historicalBenchmarkName = '首日开盘成分等权买入持有';
  const indexLabel = indexBenchmark ? `${indexBenchmark.name}（${indexBenchmark.code}）` : '指数行情（导入 CSV）';
  return <section className="backtest-center">
    <Alert type="info" showIcon message="本地研究回测" description="从数据中心选择行情快照，可附加历史成分、公司行动和财务资料。"/>
    {error&&<Alert type="error" showIcon message={error} action={<Button onClick={()=>setRetry(value=>value+1)}>重新连接</Button>}/>}
    <form onSubmit={submit} className="backtest-form">
      <div className="section-heading"><h2>配置回测</h2><Tag>参数随任务保存</Tag></div>
      <div className="backtest-fields">
        <label>数据来源<select value={source} onChange={e=>setSource(e.target.value as 'builtin'|'local')}><option value="builtin">使用内置数据（模拟）</option><option value="local">本地行情快照（CSV 或接口）</option></select></label>
        {source==='local'&&<p>请在数据中心导入 CSV 或使用数据接口获取快照，再点击「设为回测数据」。</p>}
        {dataset&&<p>当前使用：{dataset.is_synthetic?'内置模拟数据':'本地 CSV／接口快照'}，{dataset.start} — {dataset.end}，{dataset.spec.instruments} 只证券。可在数据中心更换。</p>}
        <label>已保存策略<select value={strategy} onChange={e=>setStrategy(e.target.value)} required><option value="">请先在策略研究保存策略</option>{strategies.map(s=><option key={s.id} value={s.id}>{s.name} · v{s.version} · {s.id.slice(0,6)}</option>)}</select></label>
        <label>开始日期<input type="date" value={start} min={dateMinimum} max={end && end < dateMaximum ? end : dateMaximum} onChange={e=>setStart(e.target.value)} onInput={e=>setStart(e.currentTarget.value)} onBlur={e=>setStart(e.currentTarget.value)} required/></label>
        <label>结束日期<input type="date" value={end} min={start > dateMinimum ? start : dateMinimum} max={dateMaximum} onChange={e=>setEnd(e.target.value)} onInput={e=>setEnd(e.currentTarget.value)} onBlur={e=>setEnd(e.currentTarget.value)} required/></label>
        {history.items.length > 0 && <label>历史元数据版本<select value={historyId} onChange={e => {
          setHistoryId(e.target.value);
          setHistoricalPool('');
          const version = history.items.find(item => item.id === e.target.value);
          if (version) {
            const latest = version.coverage_end < today ? version.coverage_end : today;
            setStart(current => current >= version.coverage_start && current < latest ? current : version.coverage_start);
            setEnd(current => current > version.coverage_start && current <= latest ? current : latest);
          }
          if (!version?.universes.length && universe === 'historical') setUniverse('synthetic_all');
        }}><option value="">使用原始快照</option>
          {history.items.map(item => <option key={item.id} value={item.id}>{item.name} · {item.id.slice(0, 8)}</option>)}
        </select></label>}
        {combination && snapshot && <label>财务数据版本<select value={financeId} required={financialRequired}
          disabled={!matchingFinance?.items.length} onChange={e => setFinanceId(e.target.value)}>
          <option value="">{matchingFinance ? (financialRequired ? '请选择财务资料' : '不附加财务资料') : '正在读取资料版本'}</option>
          {matchingFinance?.items.map(item => <option key={item.id} value={item.id}>{item.source} · {item.start} 至 {item.end} · {item.id.slice(0, 8)}</option>)}
        </select></label>}
        <label>股票池范围<select value={universe} onChange={e=>setUniverse(e.target.value)}>{options.filter(item => item.id !== 'historical').map(item=><option key={item.id} value={item.id} disabled={!item.available}>{source==='local'&&item.id==='synthetic_all'?'导入文件全部证券':source==='local'&&item.id==='synthetic_custom'?'导入文件自选证券':item.name}{item.available?'':'（缺少真实数据）'}</option>)}
          {!!marketVersion?.universes.length && <option value="historical">按历史成分</option>}
        </select></label>
        {universe === 'historical' && <label>历史股票池<select required value={historicalPool} onChange={e => setHistoricalPool(e.target.value)}>
          <option value="">请选择股票池</option>
          {marketVersion?.universes.map(pool => <option key={pool.key} value={pool.key}>{pool.name}</option>)}
        </select></label>}
        <label>调仓频率<select value={frequency} onChange={e=>setFrequency(e.target.value)}><option value="daily">每日</option><option value="weekly">每周首个交易日</option></select></label>
        <label>决策时点<select value={decision} onChange={e=>setDecision(e.target.value)}><option value="close">收盘决策</option><option value="open">开盘决策</option><option value="both">开盘和收盘均决策</option></select></label>
        <label>比较基准<select value={benchmark} onChange={e=>setBenchmark(e.target.value)}><option value="synthetic_equal_weight">{universe === 'historical' ? historicalBenchmarkName : equalWeightName}</option><option value="cash">现金（零收益）</option><option value="index">{indexLabel}</option>{dataset?.symbols?.map(s=><option key={s} value={s}>{s} 买入持有</option>)}</select></label>
        {benchmark === 'index' && <label>指数行情 CSV<input type="file" accept=".csv" disabled={indexBusy} onChange={event => {
          const file = event.target.files?.[0];
          event.target.value = '';
          if (file) void selectIndex(file);
        }}/>{indexBenchmark ? indexLabel : '文件名为「代码 名称.csv」，含日期、开盘价和收盘价'}</label>}
        {universe==='synthetic_custom'&&<label>自选股票（可多选）<select multiple value={symbols} onChange={e=>setSymbols(Array.from(e.target.selectedOptions,option=>option.value))} required>{dataset?.symbols?.map(symbol=><option key={symbol}>{symbol}</option>)}</select></label>}
        {numberField('cash','初始资金（元）',100,1000000000,100)}
        {numberField('slippage','滑点（基点，1 基点 = 0.01%）',0,1000)}
        {numberField('fee','手续费（%，买卖双向）',0,10,.0001)}
        {numberField('total','仓位上限（%）',1,100,.1)}
      </div>
      {benchmark === 'index' && indexError && <Alert type="error" message={indexError}/>}
      {marketVersion && <p className="form-note">历史资料可用期间 {marketVersion.coverage_start} 至 {marketVersion.coverage_end}。</p>}
      {history.error && <Alert type="warning" message={`历史元数据读取失败：${history.error}`}/>}
      {combination && matchingFinance?.error && <Alert type="warning" message={`财务资料读取失败：${matchingFinance.error}`}/>}
      {financialRequired && !matchingFinance?.items.length && <Alert type="info" message="这套因子组合需要财务资料。请到数据中心为当前行情快照导入资料。"/>}
      <p className="form-note">日期可选 1990 年至系统今天；实际回测需要数据覆盖所选区间。收盘决策于下一开盘撮合；开盘决策使用前一日已公布数据、按前收盘价计算目标数量，当日开盘撮合。双时点模式下新开盘目标替换尚未执行的收盘目标。默认一手 100 股（交易数量规则仍为简化模型）；本地数据涨跌停由板块和日期规则自动推算，特殊状态缺失时采用普通交易日假设。任务无默认运行时限，可手动取消。</p>
      {!loading&&!datasets.length&&<Empty description="请先在数据中心导入 CSV 或通过数据接口获取行情"/>}
      <Button type="primary" htmlType="submit" size="large" loading={busy}
        disabled={loading || !snapshot || !strategy || (benchmark === 'index' && (!indexBenchmark || indexBusy)) || (combination && !matchingFinance) || (financialRequired && !financeId)}>开始回测</Button>
    </form>
    <div className="backtest-history"><h2>最近回测任务</h2>{jobs.length===0?<p>暂无回测任务，提交后会保留配置与结果。</p>:<div className="job-list">{jobs.map(item=><button key={item.id} className={selected===item.id?'selected':''} onClick={()=>{setSelected('');setTimeout(()=>setSelected(item.id),0);}}><strong>{statuses[item.status]}</strong><span>{new Date(item.created_at).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai'})}</span><code>{item.id.slice(0,8)}</code></button>)}</div>}</div>
    {job&&<section className="backtest-results"><div className="section-heading"><h2>运行详情 · {statuses[job.status]}</h2><div>{activeStatus(job.status)?<Button danger disabled={busy} onClick={()=>void operate('cancel')}>取消任务</Button>:<Button disabled={busy} onClick={()=>void operate('replay')}>按原配置重跑</Button>}</div></div>
      {job.manifest.data_loading==='daily-sqlite-stream'&&<p>{job.status==='queued'?'等待执行；将按交易日读取批量数据':job.status==='running'?(job.progress<20?'正在校验数据并准备逐日缓存…':'正在逐日计算回测…'):'本次使用逐日数据读取'}</p>}
      <Progress percent={job.progress} status={job.status==='failed'?'exception':job.status==='succeeded'?'success':'normal'}/>
      {job.error&&<Alert type="warning" message={job.error}/>}
      <p>实际区间：{job.manifest.effective_start} — {job.manifest.effective_end}；股票池：{job.manifest.symbols.join('、')}；滑点：{job.manifest.request.config.slippage_bps} 基点</p>
      <details><summary>查看本次冻结配置与版本校验值</summary><pre>{JSON.stringify(job.manifest.request,null,2)}</pre><p className="hash-value">清单 SHA-256：{job.manifest_hash}</p><p className="hash-value">结果 SHA-256：{job.result_hash??'尚未生成'}</p><a href={`/api/v1/backtests/${job.id}/manifest`} target="_blank" rel="noreferrer">查看完整运行清单（含代码和数据）</a></details>
      {job.result && <BacktestReport key={job.id} id={job.id} frequency={job.manifest.request.config.frequency}
        receivables={Boolean(job.manifest.request.market_history_id)}/>}
    </section>}
  </section>;
}
