import {useState} from 'react';
import {Alert, Button} from 'antd';
import {request} from '../../api/backtests';
import type {DatasetSummary} from '../../api/datasets';
import type {FinancialVersion} from '../../api/financial';

type DatasetKind = 'daily' | 'daily_basic' | 'fina_indicator';
type ImportResult = {kind: 'quotes'; snapshot: DatasetSummary} | {kind: 'financial'; version: FinancialVersion};

export default function PaidData({snapshot, onImported}: {
  snapshot?: DatasetSummary; onImported: (result: ImportResult) => void;
}) {
  const [open, setOpen] = useState(false);
  const [kind, setKind] = useState<DatasetKind>('daily');
  const [token, setToken] = useState('');
  const [symbols, setSymbols] = useState('');
  const [start, setStart] = useState('');
  const [end, setEnd] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  return <section className="backtest-form">
    <div className="section-heading"><h2>付费数据接口</h2>
      <Button onClick={() => {setOpen(!open); setToken('');}} disabled={busy} aria-expanded={open}>{open ? '收起数据接口' : '数据接口'}</Button>
    </div>
    {open && <form onSubmit={async event => {
      event.preventDefault();
      const credential = token.trim();
      setToken('');
      setBusy(true);
      setError('');
      setNotice('');
      try {
        const selected = symbols.toUpperCase().split(/[\s,，、]+/).filter(Boolean);
        const codes = selected.map(code => code.replace(/^(\d{6})\.(SH|SZ|BJ)$/, '$2.$1'));
        const result = await request<ImportResult>('/data-providers/tushare/import', {
          dataset: kind, token: credential, symbols: codes, start, end,
          snapshot: kind === 'daily' ? undefined : snapshot?.id,
        }, 90000);
        onImported(result);
        setNotice(result.kind === 'quotes' ? `已保存日线快照 ${result.snapshot.id.slice(0, 12)} · ${result.snapshot.quality.rows} 行`
          : `已保存财务版本 ${result.version.id.slice(0, 12)} · ${result.version.rows} 条观测`);
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : '数据接口导入失败');
      } finally {
        setBusy(false);
      }
    }}>
      <p className="form-note">使用自己的 Tushare Pro Token，明确提交后下载所选证券及日期。Token 仅用于本次 HTTPS 请求。</p>
      <fieldset className="backtest-fields research-fields" disabled={busy}>
        <label>接口数据<select value={kind} onChange={event => {
          setKind(event.target.value as DatasetKind);
          if (!symbols && snapshot?.symbols) setSymbols(snapshot.symbols.slice(0, 10).join(', '));
        }}>
          <option value="daily">Tushare Pro · 未复权日线</option>
          <option value="daily_basic">Tushare Pro · 每日估值与基本面</option>
          <option value="fina_indicator">Tushare Pro · 财务指标</option>
        </select></label>
        <label>Tushare Pro Token<input type="password" required value={token} maxLength={512} autoComplete="off" onChange={e => setToken(e.target.value)}/></label>
        <label>接口证券代码<input value={symbols} required maxLength={200} placeholder="SH.600000, SZ.000001（最多 10 只）" onChange={e => setSymbols(e.target.value)}/></label>
        <label>{kind === 'fina_indicator' ? '报告期开始日期' : '接口开始日期'}<input type="date" required value={start} onChange={e => setStart(e.target.value)}/></label>
        <label>{kind === 'fina_indicator' ? '报告期结束日期' : '接口结束日期'}<input type="date" min={start || undefined} required value={end} onChange={e => setEnd(e.target.value)}/></label>
      </fieldset>
      {kind !== 'daily' && <p className="form-note">{snapshot ? `财务数据绑定当前选中的行情快照 ${snapshot.id.slice(0, 12)}` : '请先在下面选择一个行情快照。'}</p>}
      {kind === 'fina_indicator' && <p className="form-note">日期筛选报告期。财报入库时，以来源公告日结束作为保守的可用时点。</p>}
      <Button htmlType="submit" type="primary" loading={busy} disabled={kind !== 'daily' && !snapshot}>获取并导入数据</Button>
    </form>}
    {error && <Alert type="error" message={error}/>}
    {notice && <Alert type="success" message={notice}/>}
  </section>;
}
