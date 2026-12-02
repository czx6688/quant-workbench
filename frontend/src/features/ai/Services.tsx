import {useEffect,useState} from 'react';
import {Button,Card,Input,Space} from 'antd';
import {request} from '../../api/backtests';

type Profile={id:string;name:string;protocol:string;base:string;models:string[];timeout:number;retries:number;
  key_env:string;params:Record<string,number>;has_key:boolean};
type Agent={id:string;name:string;framework:string};
type Route={task:string;provider:string;model:string};
type State={providers:Profile[];routes:Route[];agents:Agent[];frameworks:string[]};
const path='/ai/services';
const blank=():Profile=>({id:'',name:'',protocol:'',base:'',models:[],timeout:15,retries:0,key_env:'',params:{},has_key:false});
const protocols:Record<string,string>={openai:'OpenAI 兼容协议（含 DeepSeek）',anthropic:'Anthropic Messages',gemini:'Google Gemini',ollama:'本地 Ollama',custom:'自定义 JSON API'};
const empty:State={providers:[],routes:[],agents:[],frameworks:[]};

export default function Services(){
  const [state,setState]=useState<State>(empty),[p,setP]=useState<Profile>(blank),[models,setModels]=useState('');
  const [key,setKey]=useState(''),[clear,setClear]=useState(false),[params,setParams]=useState('{}');
  const [agent,setAgent]=useState(''),[framework,setFramework]=useState(''),[msg,setMsg]=useState(''),[busy,setBusy]=useState(false);
  const [probe,setProbe]=useState(''),[discovered,setDiscovered]=useState<string[]>([]);
  const refresh=async()=>setState(await request<State>(path));
  useEffect(()=>{refresh().catch(e=>setMsg(String(e)));},[]);
  const edit=(value:Profile)=>{setP(value);setModels(value.models.join('\n'));setKey('');setClear(false);setParams(JSON.stringify(value.params));setProbe(value.models[0]??'');setDiscovered([]);};
  async function act(fn:()=>Promise<string>){
    setBusy(true);
    try{const result=await fn();await refresh();setMsg(result);}catch(e){setMsg(String(e));}finally{setBusy(false);}
  }
  const prop=(v:Partial<Profile>)=>setP({...p,...v});
  const tasks=[['assistant','研究助手'],['mining','因子挖掘'],['agent:rdagent','内置 RD-Agent'],...state.agents.map(a=>['agent:'+a.id,a.name])];
  return <Space direction="vertical" size="middle" style={{width:'100%'}}>
    {msg&&<p role="status">{msg}</p>}
    <Card title="模型服务"><Space wrap><Button onClick={()=>edit(blank())}>新增服务</Button>{state.providers.map(v=><Button key={v.id} onClick={()=>edit(v)}>{v.name}</Button>)}</Space>
    <form onSubmit={e=>{e.preventDefault();void act(async()=>{
      const {id,has_key:_,...fields}=p;
      const payload={...fields,key_env:clear?'':fields.key_env,models:models.split(/[\n,]/).map(s=>s.trim()).filter(Boolean),params:JSON.parse(params),
        ...(key||clear?{api_key:key}:{})};
      const saved=await request<{id:string}>(path+'/providers'+(id?'/'+id:''),payload);
      const latest=await request<State>(path);edit(latest.providers.find(x=>x.id===saved.id)!);return '服务已保存';
    });}}><div className="backtest-fields">
      <label>服务名称<input required value={p.name} onChange={e=>prop({name:e.target.value})}/></label>
      <label>Provider 类型<select required value={p.protocol} onChange={e=>prop({protocol:e.target.value})}><option value="">选择协议</option>{Object.entries(protocols).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
      <label>API Base URL<input type="url" required value={p.base} onChange={e=>prop({base:e.target.value})}/></label>
      <label>Model ID（每行一个）<Input.TextArea value={models} onChange={e=>setModels(e.target.value)}/></label>
      <label>API Key<input type="password" autoComplete="new-password" placeholder={p.has_key?'已配置，留空保留':''} value={key} onChange={e=>setKey(e.target.value)}/></label>
      <label>后端密钥环境变量（可选）<input placeholder="QW_PROVIDER_KEY_…" value={p.key_env} onChange={e=>prop({key_env:e.target.value})}/></label>
      <label>请求参数 JSON<input value={params} onChange={e=>setParams(e.target.value)}/></label>
      <label>超时（秒）<input type="number" required min={1} max={60} value={p.timeout} onChange={e=>prop({timeout:Number(e.target.value)})}/></label>
      <label>最大重试次数<input type="number" required min={0} max={2} value={p.retries} onChange={e=>prop({retries:Number(e.target.value)})}/></label></div>
      {p.has_key&&<label><input type="checkbox" checked={clear} onChange={e=>{setClear(e.target.checked);if(e.target.checked)setKey('');}}/>清除已存密钥</label>}
      <Button htmlType="submit" type="primary" disabled={busy}>保存服务</Button></form>
      {p.id&&<Space wrap><select aria-label="测试模型" value={probe} onChange={e=>setProbe(e.target.value)}>{state.providers.find(x=>x.id===p.id)?.models.map(m=><option key={m}>{m}</option>)}</select>
      <Button disabled={busy||!probe} onClick={()=>act(async()=>{await request(path+'/providers/'+p.id+'/test',{provider:p.id,model:probe},190000);return '模型已响应测试请求';})}>测试已保存配置</Button>
      <Button disabled={busy} onClick={()=>act(async()=>{const r=await request<{models:string[]}>(path+'/providers/'+p.id+'/models',{provider:p.id,model:probe},190000);setDiscovered(r.models);return '可用模型 '+r.models.length+' 个';})}>查询可用模型</Button>
      <Button danger disabled={busy} onClick={()=>act(async()=>{await request(path+'/providers/'+p.id+'/delete',{});edit(blank());return '服务及其绑定已删除';})}>删除服务</Button></Space>}
      {discovered.length>0&&<Space wrap>{discovered.map(m=><Button key={m} size="small" disabled={models.split(/[\n,]/).some(v=>v.trim()===m)} onClick={()=>setModels(s=>[s.trim(),m].filter(Boolean).join('\n'))}>{m}</Button>)}</Space>}</Card>
    <Card title="Agent 注册"><div className="backtest-fields"><label>实例名称<input value={agent} onChange={e=>setAgent(e.target.value)}/></label>
      <label>框架适配器<select value={framework} onChange={e=>setFramework(e.target.value)}><option value="">选择适配器</option>{state.frameworks.map(f=><option key={f}>{f}</option>)}</select></label></div>
      <Button disabled={busy||!agent.trim()||!framework} onClick={()=>act(async()=>{await request(path+'/agents',{name:agent,framework});setAgent('');return '已注册';})}>注册 Agent</Button>
      {state.agents.map(a=><p key={a.id}>{a.name} · {a.framework} · <code>{a.id}</code> <Button size="small" onClick={()=>act(async()=>{await request(path+'/agents/'+a.id+'/delete',{});return '已移除实例';})}>移除</Button></p>)}</Card>
    <Card title="任务与模型绑定"><div className="backtest-fields">{tasks.map(([id,label])=>{
      const route=state.routes.find(r=>r.task===id);
      return <label key={id}>{label}<select aria-label={label+'模型绑定'} disabled={busy} value={route?JSON.stringify([route.provider,route.model]):''} onChange={e=>{
        const [provider,model]=e.target.value?JSON.parse(e.target.value):['',''];
        void act(async()=>{await request(path+'/routes/'+id,{provider,model});return '任务绑定已更新';});
      }}><option value="">未绑定</option>{state.providers.map(v=><optgroup key={v.id} label={v.name}>{v.models.map(m=><option key={m} value={JSON.stringify([v.id,m])}>{v.name} / {m}</option>)}</optgroup>)}</select></label>;
    })}</div></Card></Space>;
}
