import { useEffect, useState } from 'react';
import { Button, Card, Empty, Input, InputNumber, Modal, Space, Tag } from 'antd';
import { request } from '../../api/backtests';
import {miningSourceLabel, strategyComponent} from '../../api/mining';
import MiningReport, {hasReport} from './MiningReport';
import type { FactorSelection } from '../../api/factors';

type Source = {id:string;name:string;source:string};
type Proposal = {name:string;reason:string;category:string;expression:{op:string;window:number;field?:string;transform?:string}};
type Job = {id:string;state:string;stage:string;attempt:number;error?:string;spec:{goal:string;mode:string;dataset:string;horizon:number}};
type Item = {id:string;job_id:string;state:string;version:number;proposal:Proposal;report:{context:{dataset:string;source:string;horizon:number};metrics:{ic:number|null;rank_ic:number|null;icir:number|null;coverage:number}}};
const base = '/mining';
const states:Record<string,string> = {queued:'待计算',running:'计算中',pending:'待审核',approved:'已通过',invalid:'未通过质量筛选',rejected:'未通过',disabled:'已停用',paused:'已暂停',cancelled:'已取消',failed:'失败',succeeded:'已完成'};
const fmt = (x:number|null) => x == null ? '—' : x.toFixed(4);
const sourceName = ({name}:Source) => /^[0-9a-f]{64}\.csv$/.test(name) ? '行情快照 ' + name.slice(0, 8) : name;
const manual:Proposal = {name:'五日反转',reason:'检验短期下跌后是否出现均值回归',category:'价量',expression:{op:'reversal',window:5}};
const pretty = (obj:unknown) => JSON.stringify(obj,null,2);

function mapping(item:Item):FactorSelection {
  return {missing:'exclude',factors:[strategyComponent(item)]};
}

export default function FactorMining({strategy}:{strategy:(s:FactorSelection)=>void}) {
  const [tab,setTab]=useState('挖掘任务'), [goal,setGoal]=useState(''), [mode,setMode]=useState('template');
  const [sources,setSources]=useState<Source[]>([]), [source,setSource]=useState('synthetic-v1'), [classification,setClass]=useState('USER MARKET DATA');
  const [agents,setAgents]=useState<{id:string;name:string}[]>([]),[agentId,setAgentId]=useState('rdagent');
  useEffect(()=>{request<{agents:{id:string;name:string}[]}>('/ai/services').then(r=>setAgents(r.agents)).catch(()=>setAgents([]));},[]);
  const [snapshot,setSnapshot]=useState('');
  const [count,setCount]=useState(1),[horizon,setHorizon]=useState(5),[coverage,setCoverage]=useState(.5);
  const [jobs,setJobs]=useState<Job[]>([]),[items,setItems]=useState<Item[]>([]),[job,setJob]=useState('');
  const [detail,setDetail]=useState<unknown>(),[title,setTitle]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
  const [query,setQuery]=useState(''),[edit,setEdit]=useState(''),[draft,setDraft]=useState(pretty(manual));
  const [minIC,setMinIC]=useState<number|null>(null);
  const [revision,setRevision]=useState(0);

  useEffect(()=>{
    let alive=true, timer:ReturnType<typeof setTimeout>;
    async function refresh(){
      try{
        const [j,f,s]=await Promise.all([request<Job[]>(base+'/jobs'),request<Item[]>(base+'/factors'),request<Source[]>(base+'/sources')]);
        if(alive){setJobs(j);setItems(f);setSources(s);}
      }catch(e){if(alive)setMessage(String(e));}
      if(alive)timer=setTimeout(refresh,2000);
    }
    void refresh(); return ()=>{alive=false;clearTimeout(timer);};
  },[revision]);

  async function act(fn:()=>Promise<void>){
    setBusy(true);setMessage('');
    try{await fn();setRevision(x=>x+1);}catch(e){setMessage(String(e));}finally{setBusy(false);}
  }
  function post(path:string){return act(async()=>{await request(base+path,{});});}
  async function inspect(path:string,label:string){await act(async()=>{setDetail(await request(base+path));setTitle(label);});}
  async function submit(){
    await act(async()=>{
      const payload={goal,mode,...(mode==='rdagent'?{agent_id:agentId}:{}),dataset:source,horizon,count:mode==='manual'?1:count,min_coverage:coverage,
        ...(mode==='manual'?{proposal:JSON.parse(draft)}:{})};
      const result=await request<{id:string}>(base+'/jobs',payload);
      setJob(result.id);setMessage('研究任务已入队');
    });
  }
  async function upload(file:File){
    await act(async()=>{
      const token=await request<{token:string}>('/session');
      const res=await fetch('/api/v1/mining/sources/upload?'+new URLSearchParams({name:file.name,source:classification}),{
        method:'POST',headers:{'X-Workbench-Token':token.token},body:file});
      if(!res.ok)throw new Error('文件导入失败，请检查格式和大小');
      setSource((await res.json()).id);
    });
  }
  const filtered=items.filter(i=>(tab==='因子库'?['approved','disabled'].includes(i.state):(!job||i.job_id===job))
    && (i.proposal.name+i.proposal.category).includes(query) && (minIC===null || (i.report.metrics.ic??-Infinity)>=minIC));
  return <Space direction="vertical" size="middle" style={{width:'100%'}}>
    <Space wrap>{['挖掘任务','候选因子','因子库','Agent 任务'].map(t=><Button type={tab===t?'primary':'default'} key={t} onClick={()=>setTab(t)}>{t}</Button>)}</Space>
    {message && <p role="status">{message}</p>}
    {(tab==='挖掘任务'||tab==='Agent 任务') && <>
      <Card title="新建研究任务"><div className="backtest-fields">
        <label>研究方向<Input.TextArea value={goal} maxLength={2000} onChange={e=>setGoal(e.target.value)}/></label>
        <label>生成方式<select value={tab==='Agent 任务'?'rdagent':mode} onChange={e=>setMode(e.target.value)} disabled={tab==='Agent 任务'}>
          <option value="template">本地模板演示</option><option value="model">AI 模型（向配置的模型发送研究方向）</option><option value="manual">人工表达式</option><option value="rdagent">独立 Agent 服务</option></select></label>
        {(mode==='rdagent'||tab==='Agent 任务')&&<label>Agent 实例<select value={agentId} onChange={e=>setAgentId(e.target.value)}><option value="rdagent">内置 RD-Agent</option>{agents.map(a=><option key={a.id} value={a.id}>{a.name}</option>)}</select></label>}
        <label>研究数据<select value={source} onChange={e=>setSource(e.target.value)}>{sources.map(s=><option key={s.id} value={s.id}>{sourceName(s)} · {miningSourceLabel(s.source)}</option>)}</select></label>
        <label>预测周期（交易日）<InputNumber min={1} max={60} value={horizon} onChange={v=>setHorizon(v??5)}/></label>
        <label>生成数量<InputNumber min={1} max={6} value={count} onChange={v=>setCount(v??1)}/></label>
        <label>最低覆盖率<InputNumber min={0} max={1} step={.05} value={coverage} onChange={v=>setCoverage(v??.5)}/></label>
      </div>
      {tab!=='Agent 任务' && mode==='manual' && <Input.TextArea aria-label="人工表达式" rows={6} value={draft} onChange={e=>setDraft(e.target.value)}/>}
      <Button type="primary" disabled={!goal.trim()||busy} onClick={()=>tab==='Agent 任务'?act(async()=>{
        const j=await request<{id:string}>(base+'/jobs',{goal,count,horizon,min_coverage:coverage,dataset:source,mode:'rdagent',agent_id:agentId});setJob(j.id);
      }):submit()}>启动挖掘任务</Button>
      <details><summary>导入研究数据</summary><p>CSV 或 Parquet，必填 date、symbol、close、volume，可选 amount，最大 16 MB。</p>
      <label>数据性质<select value={classification} onChange={e=>setClass(e.target.value)}>{['USER MARKET DATA','SYNTHETIC DATA','EXAMPLE DATA'].map(x=><option key={x}>{x}</option>)}</select></label>
      <input aria-label="上传行情" type="file" accept=".csv,.parquet" onChange={e=>{if(e.target.files?.[0])void upload(e.target.files[0]);}}/>
      <label>数据中心快照 ID<Input value={snapshot} onChange={e=>setSnapshot(e.target.value)}/></label>
      <Button disabled={!/^[0-9a-f]{64}$/.test(snapshot)} onClick={()=>act(async()=>{
        const s=await request<Source>(base+'/sources/snapshot?identity='+snapshot,{});setSource(s.id);
      })}>导入快照</Button></details></Card>
      <Card title="研究进度">{jobs.filter(j=>tab!=='Agent 任务'||['agent','rdagent'].includes(j.spec.mode)).map(j=><p key={j.id}><Space wrap>
        <strong>{j.spec.goal}</strong><Tag>{states[j.state]}</Tag>{j.stage} · 第 {j.attempt} 次 {j.error}
        <Button onClick={()=>inspect('/jobs/'+j.id,'实验记录')}>实验记录</Button>
        {j.state==='succeeded' && <Button onClick={()=>{setJob(j.id);setTab('候选因子');setMessage('');}}>查看候选</Button>}
        {(j.state==='running'||j.state==='queued')&&<Button onClick={()=>post('/jobs/'+j.id+'/pause')}>暂停</Button>}
        {j.state==='paused'&&<Button onClick={()=>post('/jobs/'+j.id+'/resume')}>恢复</Button>}
        {['queued','running','paused'].includes(j.state)&&<Button onClick={()=>post('/jobs/'+j.id+'/cancel')}>取消</Button>}
        {['failed','cancelled'].includes(j.state)&&<Button onClick={()=>post('/jobs/'+j.id+'/retry')}>重试</Button>}
      </Space></p>)}</Card></>}
    {(tab==='候选因子'||tab==='因子库') && <Card title={tab}><div className="backtest-fields">
      <label>搜索名称或类别<Input value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <label>最低平均 IC <InputNumber value={minIC} min={-1} max={1} step={.01} onChange={setMinIC}/></label>
      {tab==='候选因子' && <label>筛选实验<select value={job} onChange={e=>setJob(e.target.value)}><option value="">全部实验</option>{jobs.map(j=><option key={j.id} value={j.id}>{j.spec.goal} · {j.id.slice(0,8)}</option>)}</select></label>}</div>
      {!filtered.length&&<Empty description="暂无符合条件的因子"/>}
      {filtered.map(i=><Card key={i.id} type="inner" title={i.proposal.name+' · v'+i.version} extra={<Tag>{states[i.state]}</Tag>}>
        <p>{i.proposal.reason}</p><p>{miningSourceLabel(i.report.context.source)} · 未来 {i.report.context.horizon} 个交易日收益</p>
        <p>IC {fmt(i.report.metrics.ic)}　Rank IC {fmt(i.report.metrics.rank_ic)}　ICIR {fmt(i.report.metrics.icir)}　覆盖率 {(i.report.metrics.coverage*100).toFixed(2)}%</p>
        <Space wrap><Button onClick={()=>inspect('/factors/'+i.id,i.proposal.name+' · 评价报告')}>评价报告</Button>
        {i.state==='pending'&&<><Button onClick={()=>post('/factors/'+i.id+'/approve')}>审核通过并入库</Button><Button onClick={()=>post('/factors/'+i.id+'/reject')}>拒绝</Button></>}
        {i.state==='approved'&&<><Button onClick={()=>post('/factors/'+i.id+'/disable')}>停用</Button><Button onClick={()=>strategy(mapping(i))}>带入策略编辑器</Button></>}
        <Button onClick={()=>{setEdit(i.id);setDraft(pretty(i.proposal));}}>编辑或复制</Button>
        {['disabled','invalid','rejected'].includes(i.state)&&<Button danger onClick={()=>post('/factors/'+i.id+'/delete')}>删除版本</Button>}
        <a href={'/api/v1/mining/factors/'+i.id} download={i.id+'.json'}>导出 JSON</a></Space></Card>)}
    </Card>}
    <Modal title={title} open={detail!==undefined} onCancel={()=>setDetail(undefined)} footer={null} width={780}>{hasReport(detail)&&<MiningReport report={detail.report} peers={detail.experiment?.trace?.accepted}/>}<details open={!hasReport(detail)}><summary>完整实验与参数</summary><pre style={{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}}>{pretty(detail)}</pre></details></Modal>
    <Modal title="编辑因子定义" open={!!edit} onCancel={()=>setEdit('')} footer={<Space>{[false,true].map(copy=><Button key={String(copy)} onClick={()=>act(async()=>{
      const j=await request<{id:string}>(base+'/factors/'+edit+'/revise?copy='+copy,JSON.parse(draft));setJob(j.id);setEdit('');setTab('挖掘任务');
    })}>{copy?'复制并复算':'创建版本并复算'}</Button>)}</Space>}>{message&&<p role="status">{message}</p>}<Input.TextArea rows={12} value={draft} onChange={e=>setDraft(e.target.value)}/></Modal>
  </Space>;
}
