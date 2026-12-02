import {useEffect, useState} from 'react';
import {Alert, Button, Table} from 'antd';
import type {DatasetSummary} from '../../api/datasets';
import {importFinancial, listFinancial, mergeFinancial, type FinancialVersion} from '../../api/financial';

export default function FinancialData({dataset, revision}: {dataset: DatasetSummary; revision: number}) {
  const [open, setOpen] = useState(false);
  return <details className="backtest-form" onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>财报与基本面数据</summary>
    {open && <FinancialImport dataset={dataset} revision={revision}/>}
  </details>;
}

function FinancialImport({dataset, revision}: {dataset: DatasetSummary; revision: number}) {
  const [source, setSource] = useState('');
  const [file, setFile] = useState<File>();
  const [items, setItems] = useState<FinancialVersion[]>([]);
  const [operation, setOperation] = useState<'upload' | 'merge'>();
  const [selected, setSelected] = useState<string[]>([]);
  const [mergedSource, setMergedSource] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    let cancelled = false;
    listFinancial(dataset.id).then(result => {
      if (!cancelled) setItems(result.items);
    }).catch(failure => {if (!cancelled) setError(failure.message);});
    return () => {cancelled = true;};
  }, [dataset.id, revision]);

  function showVersion(version: FinancialVersion, action: string) {
    setItems(previous => [version, ...previous.filter(item => item.id !== version.id)]);
    setNotice(`${action} ${version.rows} 条观测 · ${version.id.slice(0, 12)}`);
  }

  return <>
    <form className="financial-form" onSubmit={event => {
      event.preventDefault();
      const form = event.currentTarget;
      if (!file) return;
      setOperation('upload');
      setError('');
      setNotice('');
      void importFinancial(dataset.id, file, source).then(version => {
        showVersion(version, '已导入');
        setFile(undefined);
        form.reset();
      }).catch(failure => setError(failure.message)).finally(() => setOperation(undefined));
    }}>
      <p className="form-note">列的位置不限。每行包含证券代码、报告期或数据日期、带时区的可用时间，以及一个或多个财务指标。按可用时间读取，允许后续修订。</p>
      <fieldset className="backtest-fields research-fields" disabled={!!operation}>
        <label>财务 CSV 文件<input type="file" accept=".csv,.tsv" required onChange={e => setFile(e.target.files?.[0])}/></label>
        <label>数据来源（可选）<input maxLength={80} value={source} onChange={e => setSource(e.target.value)} placeholder="例如交易所财报导出"/></label>
      </fieldset>
      <details><summary>查看表头</summary>
        <pre className="wrapped-text">证券代码,报告期,可用时间,净资产收益率,每股收益,营业收入</pre>
        <p className="form-note">收益率、毛利率、换手率以百分点填写，金额用元，每股指标用元／股。财务列有缺失时保持为空。</p>
      </details>
      <Button type="primary" htmlType="submit" loading={operation === 'upload'} disabled={!file || !!operation}>导入财务文件</Button>
    </form>
    {error && <Alert type="error" message={error}/>}
    {notice && <Alert type="success" message={notice}/>}
    <Table<FinancialVersion> rowKey="id" size="small" dataSource={items} pagination={items.length > 8 ? {pageSize: 8} : false}
      rowSelection={items.length > 1 ? {selectedRowKeys: selected, onChange: keys => setSelected(keys.map(String)),
        getCheckboxProps: () => ({disabled: !!operation})} : undefined}
      locale={{emptyText: '该快照尚无财务数据版本'}} scroll={{x: 620}} columns={[
        {title: '来源', dataIndex: 'source'}, {title: '范围', render: (_, item) => `${item.start} 至 ${item.end}`},
        {title: '证券／观测', render: (_, item) => `${item.symbol_count} ／ ${item.rows}`},
        {title: '字段', render: (_, item) => item.metrics.join('、')},
        {title: '版本', render: (_, item) => item.id.slice(0, 12)},
      ]}/>
    {items.length > 1 && <form className="financial-form" onSubmit={event => {
      event.preventDefault();
      if (selected.length < 2 || selected.length > 10) return;
      setOperation('merge');
      setError('');
      setNotice('');
      void mergeFinancial(dataset.id, selected, mergedSource).then(version => {
        showVersion(version, '已合并');
        setSelected([]);
        setMergedSource('');
      }).catch(failure => setError(failure.message)).finally(() => setOperation(undefined));
    }}>
      <p className="form-note">勾选 2 至 10 个版本，合并后可在同一策略中使用估值与财报字段。</p>
      <fieldset className="backtest-fields research-fields" disabled={!!operation}>
        <label>合并版本名称（可选）<input maxLength={100} value={mergedSource}
          onChange={event => setMergedSource(event.target.value)}/></label>
      </fieldset>
      <Button htmlType="submit" loading={operation === 'merge'}
        disabled={!!operation || selected.length < 2 || selected.length > 10}>合并所选财务版本</Button>
    </form>}
  </>;
}
