import CsvImport from './CsvImport';
import MarketHistory from './MarketHistory';
import FinancialData from './FinancialData';
import PaidData from './PaidData';
import { useEffect, useState } from 'react';
import { Alert, Button, Empty, Pagination, Spin, Table, Tag } from 'antd';
import { ReloadOutlined } from '@ant-design/icons';
import { getBars, listDatasets, type DailyBar, type DatasetSummary } from '../../api/datasets';

export default function DataCenter({onResearch, onIntegrationChange}: {
  onResearch?: (data: DatasetSummary) => void; onIntegrationChange?: () => void;
}) {
  const [items, setItems] = useState<DatasetSummary[]>([]);
  const [selected, setSelected] = useState<DatasetSummary | null>(null);
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [financialRevision, setFinancialRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [notice,setNotice]=useState('');
  const [error, setError] = useState('');
  const [page, setPage] = useState(1);
  const [bars, setBars] = useState<DailyBar[]>([]);
  const [total, setTotal] = useState(0);
  const [barsLoading, setBarsLoading] = useState(false);
  const [barsError, setBarsError] = useState('');

  useEffect(() => {
    let cancelled = false;
    setLoading(true); setError(''); setSelected(null);
    listDatasets(offset).then(data => { if (!cancelled) setItems(data.items); })
      .catch(e => { if (!cancelled) { setItems([]); setError(e instanceof Error ? e.message : '无法读取数据快照。'); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [offset, revision]);

  useEffect(() => {
    let cancelled = false;
    setBars([]); setBarsError(''); setTotal(0);
    if (!selected) return;
    setBarsLoading(true);
    getBars(selected.id, (page - 1) * 10).then(data => { if (!cancelled) { setBars(data.items); setTotal(data.total); } })
      .catch(e => { if (!cancelled) setBarsError(e instanceof Error ? e.message : '无法读取行情预览。'); })
      .finally(() => { if (!cancelled) setBarsLoading(false); });
    return () => { cancelled = true; };
  }, [selected, page]);

  const price = (value: number) => (value / 100).toFixed(2);
  return <section className="data-center" aria-label="行情快照">
    {notice&&<Alert type="success" message={notice}/>}
    <CsvImport onImported={()=>{setOffset(0);setRevision(v=>v+1);}}/>
    <PaidData snapshot={selected ?? undefined} onImported={result => {
      onIntegrationChange?.();
      if (result.kind === 'financial') {
        setFinancialRevision(value => value + 1);
      } else {
        localStorage.setItem('qw-data-local', result.snapshot.id);
        setOffset(0);
        setRevision(value => value + 1);
      }
    }}/>
    <div className="section-heading"><div><h2>本地数据管理</h2><p>每个行情快照都有内容标识，读取时校验完整性。</p></div><Button icon={<ReloadOutlined />} loading={loading} onClick={() => setRevision(value => value + 1)}>刷新快照</Button></div>
    <Alert type="info" showIcon message="行情与历史资料" description="CSV 交易日历来自文件。历史股票池与公司行动可单独导入并绑定快照，日线在北京时间 16:00 可见。" />
    {error ? <Alert type="error" showIcon message={error} /> : loading ? <Spin tip="读取快照"><div style={{ minHeight: 100 }} /></Spin> : items.length === 0 ? <Empty description="尚无数据快照，请导入本地行情 CSV 或通过数据接口获取行情。" /> : <div className="dataset-grid">{items.map(item => <button className={`dataset-card ${selected?.id === item.id ? 'selected' : ''}`} key={item.id} onClick={() => { setPage(1); setSelected(item); }}>
      <div><Tag color="gold">{item.is_synthetic?"模拟":item.source??"用户 CSV"}</Tag><Tag color="success">校验通过</Tag></div><h3>{item.is_synthetic?"模拟股票池":"本地股票集合"} · {item.spec.instruments} 只</h3><p>{item.start} — {item.end}</p><p>{item.spec.sessions} 个交易日 · {item.quality.rows} 条日线</p><span>{item.is_synthetic?`种子 ${item.spec.seed} · `:''}快照 {item.id.slice(0, 12)}</span>
    </button>)}</div>}
    <div className="dataset-paging"><Button disabled={offset === 0 || loading} onClick={() => setOffset(value => value - 20)}>上一页快照</Button><span>第 {offset / 20 + 1} 页</span><Button disabled={items.length < 20 || loading} onClick={() => setOffset(value => value + 20)}>下一页快照</Button></div>
    {selected && <section className="dataset-detail" aria-label="快照详情"><h2>快照详情与日线预览</h2>
      {selected.coverage&&<><p>整体范围：{selected.start} — {selected.end}；共同有记录的日期：{selected.common_start??'无'} — {selected.common_end??'无'}（{selected.common_sessions??0} 天，不保证连续）。</p><Alert type="warning" message={`元数据假设：${selected.quality.unknown_st_rows??0} 行缺少历史 ST 状态，${selected.quality.unknown_listing_rows??0} 行缺少上市序号；按普通交易日推算，不能据此确认历史特殊状态。`}/><h3>逐证券覆盖情况</h3><Table size="small" rowKey="symbol" dataSource={selected.coverage} pagination={{pageSize:10,showSizeChanger:false}} columns={[{title:'证券',dataIndex:'symbol'},{title:'起始日期',dataIndex:'start'},{title:'终止日期',dataIndex:'end'},{title:'记录数',dataIndex:'rows'}]}/></>}
{onResearch && <Button onClick={() => onResearch(selected)}>在因子研究中使用</Button>} <Button onClick={()=>{localStorage.setItem(selected.is_synthetic?"qw-data-builtin":"qw-data-local",selected.id);setNotice("已设为回测数据；到回测中心选择对应的数据来源即可使用。");}}>设为回测数据</Button><dl><dt>内容 SHA-256</dt><dd className="hash-value">{selected.id}</dd><dt>数据 / 生成器版本</dt><dd>{selected.schema_version} / {selected.generator_version}</dd><dt>质量检查</dt><dd>唯一键、日历顺序、价格关系、成交量、信息可得时间已校验；不同股票允许不同覆盖范围；停牌样本 {selected.quality.suspended_rows} 条。</dd></dl>
      {barsError ? <Alert type="error" message={barsError} /> : <Table<DailyBar> loading={barsLoading} dataSource={bars} rowKey={row => `${row.symbol}-${row.trade_date}`} pagination={false} scroll={{x:760}} size="small" columns={[
        {title:'证券',dataIndex:'symbol'}, {title:'交易日',dataIndex:'trade_date'},
        {title:'开盘（元）',dataIndex:'open_cents',render:price}, {title:'最高（元）',dataIndex:'high_cents',render:price},
        {title:'最低（元）',dataIndex:'low_cents',render:price}, {title:'收盘（元）',dataIndex:'close_cents',render:price},
        {title:'成交量（股）',dataIndex:'volume_shares'}, {title:'状态',dataIndex:'suspended',render:(value:boolean) => value ? '停牌' : '正常'},
      ]} />}
      <Pagination current={page} total={total} pageSize={10} showSizeChanger={false} onChange={setPage} disabled={barsLoading} />
      <MarketHistory key={`history-${selected.id}`} dataset={selected}/>
      <FinancialData key={`finance-${selected.id}`} dataset={selected} revision={financialRevision}/>
    </section>}
  </section>;
}
