import {useEffect, useState} from 'react';
import {Alert, Button, Table} from 'antd';
import {getResultPage, importSecurityNames, type DailyResultRow} from '../../api/backtests';

const money = (value: number | null | undefined) => value == null ? '—' : (value / 100).toLocaleString('zh-CN', {
  minimumFractionDigits: 2, maximumFractionDigits: 2,
});

export default function ResultPages({id, receivables}: {id: string; receivables?: boolean}) {
  const [page, setPage] = useState(1);
  const [data, setData] = useState<{items: DailyResultRow[]; total: number; names?: Record<string, string>}>({items: [], total: 0});
  const [busy, setBusy] = useState(true);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState('');
  const [importMessage, setImportMessage] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setBusy(true);
    setError('');
    getResultPage(id, page).then(result => {
      if (active) setData(result);
    }).catch(failure => {
      if (active) {
        setData(current => ({...current, items: []}));
        setError(failure.message);
      }
    }).finally(() => {if (active) setBusy(false);});
    return () => {active = false;};
  }, [id, page, retry]);

  async function upload(file: File) {
    setImporting(true);
    setImportMessage('');
    try {
      const result = await importSecurityNames(file);
      setImportMessage(`已导入 ${result.count} 只证券的简称`);
      setRetry(value => value + 1);
    } catch (failure) {
      setImportMessage(failure instanceof Error ? failure.message : '证券简称导入失败');
    } finally {
      setImporting(false);
    }
  }

  function securities(symbols: string[]) {
    if (!symbols.length) return '—';
    return <ul className="daily-security-list">{symbols.map(symbol => {
      const name = data.names?.[symbol];
      return <li key={symbol}>{name ? `${name}（${symbol.split('.').at(-1)}）` : symbol}</li>;
    })}</ul>;
  }

  return <>
    <div className="section-heading daily-result-heading">
      <h3>每日权益与证券</h3>
      <Button href={`/api/v1/backtests/${id}/results/daily.csv`}>导出 CSV</Button>
      <label>导入证券简称 CSV <input type="file" accept=".csv,.tsv" disabled={importing} onChange={event => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (file) void upload(file);
      }}/></label>
    </div>
    {importMessage && <p role="status">{importMessage}</p>}
    {error && <Alert type="error" message={error} action={<Button onClick={() => setRetry(value => value + 1)}>重试读取</Button>}/>}
    <Table<DailyResultRow> columns={[
      {title: '日期', dataIndex: 'trade_date', width: 115},
      {title: '权益（元）', dataIndex: 'equity_cents', render: money, align: 'right', width: 125},
      {title: '现金（元）', dataIndex: 'cash_cents', render: money, align: 'right', width: 115},
      {title: '市值（元）', dataIndex: 'market_value_cents', render: money, align: 'right', width: 115},
      ...(receivables ? [{title: '应收分红（元）', dataIndex: 'receivables_cents', render: (value?: number) => money(value ?? 0)}] : []),
      {title: '基准净值', dataIndex: 'benchmark_nav', render: (value?: number) => value == null ? '—' : value.toFixed(4), align: 'right', width: 105},
      {title: '收盘持有证券', dataIndex: 'held_symbols', render: securities, width: 180},
      {title: '当日成交证券', dataIndex: 'filled_symbols', render: securities, width: 180},
    ]} dataSource={data.items} loading={busy} size="small" rowKey="trade_date" scroll={{x: 1000}}
       pagination={{current: page, pageSize: 20, total: data.total, showSizeChanger: false, onChange: setPage}}/>
  </>;
}
