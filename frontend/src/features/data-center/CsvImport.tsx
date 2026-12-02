import {useRef,useState} from 'react';
import {Alert,Button,Table,Progress} from 'antd';
import {importCsvBatch,type ImportProgress,type DatasetSummary} from '../../api/datasets';

const columns=[
 ['date','交易日期','YYYY-MM-DD，例如 2024-01-02'],['symbol','证券代码','SH.600000 / SZ.000001 / BJ.920001，保留前导零'],
 ['open','开盘价','元，正数，最多两位小数'],['high','最高价','元，不得低于开盘价和收盘价'],['low','最低价','元，不得高于开盘价和收盘价'],['close','收盘价','元，正数，最多两位小数'],
 ['volume','成交量','单位股；带单位的列名可明确标为成交量（手）'],['amount','成交额（可选）','单位元'],['turnover_rate','换手率（可选）','单位为百分点'],['suspended','是否停牌（可选）','0 正常、1 停牌；不填此列默认为 0'],
 ['pre_close','参考前收盘价（可选）','元；普通交易日自动取上一条收盘价，首行或除权日可提供数据源参考价'],['is_st','历史风险警示状态（可选）','0/1，也可提供 name 列识别 ST；缺失时按普通股票假设'],['listing_session','上市交易日序号（可选）','上市以来第几个交易日，用于计算新股不限幅窗口；不把文件首行当作上市日'],['no_limit','特殊不限幅状态（可选）','0/1；用于已知的重新上市等特殊状态，不填写时默认 0']
];
const header='date,symbol,open,high,low,close,volume\r\n';
const adjustedFilename = /前复权|后复权|(?:^|[ ._-])(?:qfq|hfq)(?=$|[ ._-])/i;
export default function CsvImport({onImported}:{onImported:(item:DatasetSummary)=>void}){
 const cache=useRef(new Map<File,string>());const controller=useRef<AbortController|null>(null);const [files,setFiles]=useState<File[]>([]);const [progress,setProgress]=useState<ImportProgress|null>(null);
 const input=useRef<HTMLInputElement>(null);const [busy,setBusy]=useState(false);const [error,setError]=useState('');const [success,setSuccess]=useState('');
 const [skipped,setSkipped]=useState(0);
 async function run(chosen:File[]){setBusy(true);setError('');setSuccess('');controller.current=new AbortController();try{const item=await importCsvBatch(chosen,cache.current,setProgress,controller.current.signal);localStorage.setItem('qw-data-local',item.id);onImported(item);setSuccess(`汇总成功：${chosen.length} 个文件，${item.quality.rows} 行，${item.spec.instruments} 只证券；${item.start} — ${item.end}。已设为本地回测数据。`);}catch(e){setError(e instanceof Error?e.message:'导入失败');}finally{setBusy(false);}}
 function select(selected: FileList | null) {
   const csv = Array.from(selected ?? []).filter(file => /\.csv$/i.test(file.name));
   if (!csv.length) return;
   const chosen = csv.filter(file => !adjustedFilename.test(file.name));
   setSkipped(csv.length - chosen.length);
   setProgress(null);
   setSuccess('');
   setFiles(chosen);
   cache.current.clear();
   if (chosen.length) void run(chosen);
   else setError('所选文件均为前复权或后复权，请选择不复权行情。');
 }
 return <section className="backtest-form" aria-label="CSV 导入"><h2>批量导入本地 CSV（最多 6000 个行情文件）</h2>
 <Alert type="info" showIcon message="按列名识别行情字段，列顺序不限" description="支持常见中文和英文表头，以及 UTF-8、GB18030 和常见分隔符。价格用未复权元。本地批量支持单证券与多证券文件，每文件最多 10 MB。只有单证券文件才可用文件名代替代码列。"/>
 <Table pagination={false} size="small" rowKey="key" dataSource={columns.map(([key,name,rule])=>({key,name,rule}))} columns={[{title:'CSV 列名',dataIndex:'key'},{title:'含义',dataIndex:'name'},{title:'填写规范',dataIndex:'rule'}]}/>
 <p>每只股票可以有不同起止日期，系统会显示总体范围、共同覆盖日期和逐证券范围。跨文件相同记录自动去重，冲突记录会阻止汇总；单文件重复日期会报错。缺失行情不自动补齐；已持仓证券若缺数据，回测会停止提示。日线统一视为当日北京时间 16:00 可得。</p>
 <p>无需获取涨跌停价：程序按板块、交易日期和前收盘价推算。可选的 ST/上市序号帮助处理特殊规则；没有这些元数据时按普通、非上市初期交易日假设。除权、历史退市及公司行动尚非完整实现。支持批量导入多年日线，自动识别各股票的起止日期。批量回测按日读取，交易与持仓分块保存、按页查看；请为行情及临时缓存预留磁盘空间。较长的策略回看窗口仍会增加内存需求。</p>
 <p>选择整个目录时，文件名标明为前复权或后复权的 CSV 会跳过，6,000 个文件的上限按剩余行情文件计算。</p>
 <Button onClick={()=>{const url=URL.createObjectURL(new Blob(['\ufeff'+header],{type:'text/csv;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download='行情导入模板.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}}>下载 CSV 模板</Button>{' '}
 <Button type="primary" disabled={busy} onClick={()=>input.current?.click()}>选择多个 CSV 并导入</Button>{' '}
 <label><input type="file" accept=".csv" multiple disabled={busy} {...{webkitdirectory:'',directory:''}} aria-label="选择 CSV 目录" onChange={e=>{select(e.target.files);e.target.value='';}}/>选择整个目录（自动筛选 CSV）</label>
 <input ref={input} type="file" accept=".csv,text/csv" multiple aria-label="本地 CSV 文件" hidden onChange={e=>{select(e.target.files);e.target.value='';}}/>
 {busy&&<Button danger onClick={()=>controller.current?.abort()}>取消导入</Button>}
 {!busy&&error&&files.length>0&&<Button onClick={()=>void run(files)}>重试本批次（复用成功文件）</Button>}
 {progress&&<><p>{progress.phase==='merging'?'正在合并并生成汇总…':`已处理 ${progress.completed} / ${progress.total} 个文件`}</p><Progress percent={Math.round(progress.completed/Math.max(1,progress.total)*100)}/>{progress.failures.length>0&&<Table rowKey={(_,index)=>String(index)} size="small" dataSource={progress.failures} pagination={{pageSize:10}} columns={[{title:'文件',dataIndex:'name'},{title:'错误',dataIndex:'message'}]}/>}</>}
 {skipped > 0 && <p role="status">已跳过 {skipped} 份前复权或后复权文件。</p>}
 {error&&<Alert type="error" message={error}/>} {success&&<Alert type="success" message={success}/>}
 </section>;
}
