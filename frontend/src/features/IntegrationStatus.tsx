import {useEffect, useState} from 'react';
import {Button, Tag} from 'antd';
import {ApiOutlined, ReloadOutlined} from '@ant-design/icons';
import {request} from '../api/backtests';

type Status = {tushare_imported: boolean; broker_provider: 'futu' | 'alpaca' | null; futu_sdk: boolean};

export default function IntegrationStatus({revision}: {revision: number}) {
  const [status, setStatus] = useState<Status>();
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    setLoading(true);
    request<Status>('/integrations/status').then(value => {if (active) setStatus(value);})
      .catch(() => {if (active) setStatus(undefined);})
      .finally(() => {if (active) setLoading(false);});
    return () => {active = false;};
  }, [revision, retry]);

  const items = [
    {label: '数据接口 · Tushare Pro', ready: status?.tushare_imported,
      text: status?.tushare_imported ? '曾成功导入' : '待验证'},
    {label: '券商 · 富途 OpenD', ready: status?.broker_provider === 'futu',
      text: status?.broker_provider === 'futu' ? '会话已接入' : status?.futu_sdk ? '未连接' : '缺少 SDK'},
    {label: '券商 · Alpaca Paper', ready: status?.broker_provider === 'alpaca',
      text: status?.broker_provider === 'alpaca' ? '会话已接入' : '未连接'},
  ];

  return <section className="status-panel" aria-label="接口接入情况">
    <div className="status-heading">
      <span className="module-icon"><ApiOutlined aria-hidden="true"/></span>
      <div><h2>接口接入情况</h2>
        <p className="status-detail" role="status">{loading ? '正在读取接口接入情况…' : status
          ? 'Tushare Token 按次使用，券商状态按当前会话显示。'
          : '暂时无法读取接口接入情况，请刷新重试。'}</p>
      </div>
    </div>
    <div className="status-items">
      {items.map(item => <div key={item.label} className="status-item">
        <span>{item.label}</span>
        <Tag bordered={false} color={!loading && status && item.ready ? 'success' : 'default'}>
          {loading ? '读取中' : status ? item.text : '未知'}
        </Tag>
      </div>)}
    </div>
    <Button icon={<ReloadOutlined/>} loading={loading} onClick={() => setRetry(value => value + 1)}>刷新状态</Button>
  </section>;
}
