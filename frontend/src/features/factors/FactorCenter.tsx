import FactorResearch from './FactorResearch';
import FactorCatalog from './FactorCatalog';
import type {EditableFactor} from './FactorConfiguration';
import PythonPreview from './PythonPreview';
import useMarketHistory from '../data-center/useMarketHistory';
import type {DatasetSummary} from '../../api/datasets';
import {useEffect,useState} from 'react';
import {Alert,Button,Tag} from 'antd';
import {getFactorCatalog,getFactors,saveFactor,type CatalogFactor,type FactorSelection,type FactorVersion} from '../../api/factors';

const initial={name:'',category:'未分类',description:'',code:'def factor(closes, params):\n    return closes[-1] / closes[0] - 1\n',parameters:'{}',parent:null as string|null};
export default function FactorCenter({dataset, choose, createStrategy, draftFactors, onDraftFactorsChange}: {
 dataset?: DatasetSummary; choose?: () => void; createStrategy?: (selection: FactorSelection) => void;
 draftFactors?: EditableFactor[]; onDraftFactorsChange?: (items: EditableFactor[]) => void;
}){
 const [items,setItems]=useState<FactorVersion[]>([]);const [draft,setDraft]=useState(initial);
 const [search,setSearch]=useState('');const [category,setCategory]=useState('');
 const [error,setError]=useState('');const [notice,setNotice]=useState('');const [busy,setBusy]=useState(false);const [loading,setLoading]=useState(true);
 const history = useMarketHistory(dataset?.id ?? '');
 const [catalog,setCatalog]=useState<CatalogFactor[]>([]);
 const [catalogError,setCatalogError]=useState('');
 const [localFactors,setLocalFactors]=useState<EditableFactor[]>([]);
 const factors = draftFactors ?? localFactors;
 const setFactors = onDraftFactorsChange ?? setLocalFactors;
 async function refresh(){setLoading(true);setError('');try{setItems((await getFactors()).items);}catch(e){setError(e instanceof Error?e.message:'读取失败');}finally{setLoading(false);}}
 useEffect(()=>{void refresh();},[]);
 useEffect(()=>{
  let disposed=false;
  void getFactorCatalog().then(value=>{if(!disposed)setCatalog(value.items);})
    .catch(failure=>{if(!disposed)setCatalogError(failure.message);});
  return ()=>{disposed=true;};
 },[]);
 const visible=items.filter(v=>(!category||v.category===category)&&`${v.name} ${v.description}`.toLowerCase().includes(search.toLowerCase()));
 return <section className="backtest-center">
 {catalogError && <Alert type="warning" message={catalogError}/>}
 <FactorResearch key={dataset?.id} dataset={dataset} versions={items} history={history} catalog={catalog} factors={factors}
  picker={<FactorCatalog items={catalog} custom={items} selected={factors} onChange={setFactors}/>}
  onChange={setFactors} choose={choose} createStrategy={createStrategy}/>
 <Alert type="info" showIcon message="因子草稿与版本管理" description="每次保存生成新版本。符合受限 Python 语法的版本可用于截面因子研究。"/>
 {error&&<Alert type="error" message={error}/>} {notice&&<Alert type="success" message={notice}/>}
 <form className="backtest-form" onSubmit={async e=>{e.preventDefault();setBusy(true);setError('');setNotice('');try{const parameters:unknown=JSON.parse(draft.parameters);if(!parameters||typeof parameters!=='object'||Array.isArray(parameters))throw new Error('因子参数必须是 JSON 对象，例如 {"window": 20}');const saved=await saveFactor({...draft,parameters:parameters as Record<string,unknown>});setItems(old=>[saved,...old]);setDraft(old=>({...old,parent:saved.id}));setNotice(`已保存 ${saved.name} · v${saved.version}`);}catch(e){setError(e instanceof Error?e.message:'保存失败');}finally{setBusy(false);}}}>
 <div className="section-heading"><h2>{draft.parent?'编辑并保存新版本':'新建因子草稿'}</h2></div>
 <div className="backtest-fields"><label>因子名称<input required maxLength={80} value={draft.name} onChange={e=>setDraft({...draft,name:e.target.value})}/></label><label>因子分类<input required maxLength={40} value={draft.category} onChange={e=>setDraft({...draft,category:e.target.value})}/></label><label>因子说明<input maxLength={2000} value={draft.description} onChange={e=>setDraft({...draft,description:e.target.value})}/></label></div>
 <label className="factor-editor">Python 草稿<textarea required spellCheck={false} rows={14} maxLength={50000} value={draft.code} onChange={e=>setDraft({...draft,code:e.target.value})}/></label>
 <label className="factor-editor">因子参数（JSON 对象）<textarea required spellCheck={false} rows={4} maxLength={10000} value={draft.parameters} onChange={e=>setDraft({...draft,parameters:e.target.value})}/></label>
 <Button type="primary" htmlType="submit" loading={busy}>保存因子草稿</Button>{' '}<Button disabled={busy} onClick={()=>{setDraft(initial);setNotice('');}}>清空并新建</Button>
 <PythonPreview key={draft.code + draft.parameters} kind="factor" code={draft.code} parameters={() => JSON.parse(draft.parameters)}/>
 </form>
 <div className="section-heading"><h2>已保存版本</h2><Button loading={loading} onClick={()=>void refresh()}>刷新因子列表</Button></div>
 <div className="backtest-fields"><label>搜索因子<input value={search} onChange={e=>setSearch(e.target.value)} placeholder="名称或说明"/></label><label>按分类筛选<select value={category} onChange={e=>setCategory(e.target.value)}><option value="">全部分类</option>{[...new Set(items.map(v=>v.category))].sort().map(v=><option key={v}>{v}</option>)}</select></label></div>
 {!loading&&!visible.length&&<p>暂无匹配的因子版本。</p>}
 {visible.map(v=><article className="backtest-form" key={v.id}><div className="section-heading"><h3>{v.name} · v{v.version} <Tag>{v.category}</Tag></h3><Button disabled={busy} onClick={()=>{setDraft({name:v.name,category:v.category,description:v.description,code:v.code,parameters:JSON.stringify(v.parameters,null,2),parent:v.id});setNotice('已加载历史版本，保存将生成新版本，原版本保持不变。');}}>载入编辑</Button></div><p>{v.description}</p><small>{new Date(v.created_at).toLocaleString('zh-CN')} · {v.id.slice(0,12)}</small><details><summary>查看保存的代码与参数</summary><pre>{v.code}</pre><pre>{JSON.stringify(v.parameters,null,2)}</pre></details></article>)}
 </section>;
}
