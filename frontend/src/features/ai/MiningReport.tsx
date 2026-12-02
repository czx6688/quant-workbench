import { Descriptions, Table, Tag } from 'antd';
import {miningSourceLabel} from '../../api/mining';

interface Report {
  expression:string;
  context:{start:string;end:string;source:string;symbols:string[];target:string;horizon:number;cost:string;version:string;commit:string};
  metrics:{ic_mean:number|null;ic_std:number|null;icir:number|null;rank_ic:number|null;samples:number;coverage:number;
    long_short:number|null;turnover:number|null;group_returns:(number|null)[];correlations:Record<string,number|null>;
    daily:{date:string;ic:number|null;rank_ic:number|null;samples:number}[]};
}
type Peers = Record<string,{name:string}>;
const show=(x:number|null)=>x===null?'—':x.toFixed(4);
const percent=(x:number|null)=>x===null?'—':(x*100).toFixed(2)+'%';

export default function MiningReport({report,peers}:{report:Report;peers?:Peers}){
  const m=report.metrics,c=report.context;
  return <><Tag>{miningSourceLabel(c.source)}</Tag><p><code style={{overflowWrap:'anywhere'}}>{report.expression}</code></p><Descriptions bordered size="small" column={{xs:1,sm:2,md:2,lg:2,xl:2,xxl:2}}
    items={([
      ['区间',<><time style={{whiteSpace:'nowrap'}}>{c.start.slice(0,10)}</time> — <time style={{whiteSpace:'nowrap'}}>{c.end.slice(0,10)}</time></>],['股票池',c.symbols.length+' 只'],
      ['收益标签','未来 '+c.horizon+' 个交易日收盘收益'],['研究成本','费用与滑点均为零'],
      ['平均 IC',show(m.ic_mean)],['IC 标准差',show(m.ic_std)],['Rank IC',show(m.rank_ic)],['ICIR',show(m.icir)],
      ['覆盖率',percent(m.coverage)],['有效证券日',String(m.samples)],
      ['平均分组收益（低至高）',m.group_returns.map(percent).join(' / ')],
      ['高低组平均收益差',m.long_short===null?'—':(m.long_short*100).toFixed(2)+' 个百分点'],
      ['高分组平均换手率',percent(m.turnover)],['计算版本',c.version+' · '+c.commit.slice(0,10)]
    ] as const).map(([label,children])=>({key:label,label,children}))}/>
    {Object.entries(m.correlations).map(([id,r])=><p key={id}>与同批候选「{peers?.[id]?.name ?? id.slice(0,8)}」的平均截面相关性 {show(r)}</p>)}
    <h3>逐日预测评价</h3><Table size="small" rowKey="date" dataSource={m.daily} pagination={{pageSize:8,showSizeChanger:false}}
      columns={[{title:'日期',dataIndex:'date'},{title:'IC',dataIndex:'ic',render:show},{title:'Rank IC',dataIndex:'rank_ic',render:show},{title:'有效样本',dataIndex:'samples'}]}/>
  </>;
}

export function hasReport(value:unknown):value is {report:Report;experiment?:{trace?:{accepted?:Peers}}}{
  return typeof value==='object' && value!==null && 'report' in value;
}
