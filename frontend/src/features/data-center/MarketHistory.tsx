import {useEffect, useState} from 'react';
import {Alert, Button} from 'antd';
import type {DatasetSummary} from '../../api/datasets';
import {getHistoricalMembers, importMarketHistory, listMarketHistory, type HistoryVersion} from '../../api/marketHistory';

export default function MarketHistory({dataset}: {dataset: DatasetSummary}) {
  const [open, setOpen] = useState(false);
  return <details className="backtest-form" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>历史成分与公司行动</summary>
    {open && <HistoryEditor dataset={dataset}/>}
  </details>;
}

function HistoryEditor({dataset}: {dataset: DatasetSummary}) {
  const [versions, setVersions] = useState<HistoryVersion[]>([]);
  const [selected, setSelected] = useState('');
  const [universe, setUniverse] = useState('');
  const [day, setDay] = useState('');
  const [session, setSession] = useState('close');
  const [members, setMembers] = useState<{members: string[]; as_of: string}>();
  const [document, setDocument] = useState('');
  const [loadingVersions, setLoadingVersions] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const metadata = versions.find(version => version.id === selected);

  useEffect(() => {
    let cancelled = false;
    listMarketHistory(dataset.id).then(data => {
      if (!cancelled) {
        setVersions(data.items);
        selectVersion(data.items[0]);
      }
    }).catch(failure => {if (!cancelled) setError(failure.message);})
      .finally(() => {if (!cancelled) setLoadingVersions(false);});
    return () => {cancelled = true;};
  }, [dataset.id]);

  function selectVersion(version?: HistoryVersion) {
    setSelected(version?.id ?? '');
    setUniverse(version?.universes[0]?.key ?? '');
    setDay(version?.coverage_start ?? '');
    setMembers(undefined);
  }

  async function operate(action: () => Promise<void>) {
    setError('');
    setBusy(true);
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '历史元数据操作失败');
    } finally {
      setBusy(false);
    }
  }

  return <>
    <form onSubmit={event => {
      event.preventDefault();
      void operate(async () => {
        const body = JSON.parse(document);
        if (!body || typeof body !== 'object' || Array.isArray(body)) throw new Error('历史元数据须为 JSON 对象');
        if (body.snapshot !== undefined && body.snapshot !== dataset.id) throw new Error('历史元数据绑定的快照与当前快照不同');
        const version = await importMarketHistory({...body, snapshot: dataset.id});
        setVersions(current => [version, ...current.filter(item => item.id !== version.id)]);
        selectVersion(version);
        setDocument('');
        setNotice(`已保存历史版本 ${version.name} · ${version.id.slice(0, 12)}`);
      });
    }}>
      <p className="form-note">导入用户提供的 JSON，绑定当前行情快照。成分档案记录生效日与公布时间，公司行动使用原始价格和每股现金金额（分）。</p>
      <label className="factor-editor">选择本地 JSON 文件<input type="file" accept=".json,application/json" disabled={busy} onChange={event => {
        const file = event.currentTarget.files?.[0];
        if (file) void operate(async () => {
          if (file.size > 32 * 1024 * 1024) throw new Error('历史元数据文件不能超过 32 MiB');
          setDocument(await file.text());
        });
      }}/></label>
      <label className="factor-editor">历史元数据（JSON）<textarea rows={6} spellCheck={false} required value={document} disabled={busy}
        onChange={event => {setDocument(event.target.value); setNotice('');}}/></label>
      <div className="research-actions">
        <Button type="primary" htmlType="submit" loading={busy} disabled={loadingVersions}>上传历史元数据</Button>
      </div>
    </form>
    {notice && <Alert type="success" message={notice}/>}
    {error && <Alert type="error" showIcon message={error}/>}
    {!!versions.length && <form className="research-results" onSubmit={event => {
      event.preventDefault();
      void operate(async () => {setMembers(await getHistoricalMembers(selected, universe, day, session));});
    }}>
      <h3>查询历史成分</h3>
      <fieldset className="research-fields backtest-fields" disabled={busy}>
        <label>已导入版本<select value={selected} onChange={event => selectVersion(versions.find(version => version.id === event.target.value))}>
          {versions.map(version => <option key={version.id} value={version.id}>{version.name} · {version.id.slice(0, 12)}</option>)}
        </select></label>
        <label>查询股票池<select value={universe} onChange={event => {setUniverse(event.target.value); setMembers(undefined);}} required>
          <option value="">请选择股票池</option>
          {metadata?.universes.map(pool => <option key={pool.key} value={pool.key}>{pool.name} · {pool.changes} 次变更</option>)}
        </select></label>
        <label>查询日期<input type="date" value={day} required min={metadata?.coverage_start} max={metadata?.coverage_end}
          onChange={event => {setDay(event.target.value); setMembers(undefined);}}/></label>
        <label>查询时点<select value={session} onChange={event => {setSession(event.target.value); setMembers(undefined);}}>
          <option value="open">开盘前 09:25</option><option value="close">收盘后 16:00</option>
        </select></label>
      </fieldset>
      {metadata && <p className="form-note">来源 {metadata.source} · {metadata.coverage_start} 至 {metadata.coverage_end} · 公司行动 {metadata.actions} 项</p>}
      <Button htmlType="submit" loading={busy} disabled={!universe}>查询成分</Button>
      {members && <p role="status">{members.as_of} · 共 {members.members.length} 只 · {members.members.join('、')}</p>}
    </form>}
  </>;
}
