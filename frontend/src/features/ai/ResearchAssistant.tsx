import {useEffect, useState} from 'react';
import {Alert, Button, Tag} from 'antd';
import {request} from '../../api/backtests';

type Capability = {enabled: false; reason: string} | {enabled: true; provider: string; model: string};
type Audit = {id: string; status: string; created_at: string; model: string; provider: string; message_hash: string};
type Pending = Audit & {message: string};
const statusLabels: Record<string, string> = {
  pending: '等待确认', cancelled: '已取消', sending: '已批准 · 结果待确认',
  succeeded: '已完成', failed: '调用失败',
};

export default function ResearchAssistant({active, openServices}: {active: boolean; openServices: () => void}) {
  const [capability, setCapability] = useState<Capability>();
  const [audit, setAudit] = useState<Audit[]>([]);
  const [message, setMessage] = useState('');
  const [pending, setPending] = useState<Pending>();
  const [answer, setAnswer] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const [model, history] = await Promise.all([
      request<Capability>('/ai/capability'), request<{items: Audit[]}>('/ai/audit'),
    ]);
    setCapability(model);
    setAudit(history.items);
  }

  useEffect(() => {
    if (active) void refresh().catch(failure => setError(failure.message));
  }, [active]);

  async function operate(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '操作失败');
    } finally {
      await refresh().catch(failure => setError(current => current || failure.message));
      setBusy(false);
    }
  }

  function cancel(id: string) {
    void operate(async () => {
      await request(`/ai/requests/${id}/cancel`, {});
      if (pending?.id === id) setPending(undefined);
    });
  }

  return <section className="backtest-center">
    {capability?.enabled === false && <Alert type="info" showIcon message="模型尚未启用"
      description={`${capability.reason}。请添加服务，并为研究助手选择模型。`}
      action={<Button size="small" onClick={openServices}>配置模型</Button>}/>}
    {error && <Alert type="error" showIcon message={error}/>}
    {capability?.enabled && <form className="backtest-form" onSubmit={event => {
      event.preventDefault();
      void operate(async () => {
        setAnswer('');
        setPending(await request<Pending>('/ai/requests', {message}));
      });
    }}>
      <h2>研究问题</h2>
      <p className="form-note">确认后会将下方文字发送给 {capability.provider} 上的 {capability.model}。只发送你输入的研究问题和固定助手说明。</p>
      <label className="factor-editor">问题<textarea rows={5} maxLength={6000} required value={message}
        disabled={busy || Boolean(pending)} onChange={e => setMessage(e.target.value)}/></label>
      <Button type="primary" htmlType="submit" disabled={Boolean(pending) || !message.trim()} loading={busy && !pending}>预览发送内容</Button>
    </form>}
    {pending && <section className="backtest-form" aria-label="发送确认">
      <h2>确认发送</h2>
      <p className="form-note">{pending.provider} · {pending.model}</p>
      <pre className="wrapped-text">{pending.message}</pre>
      <div className="research-actions">
        <Button type="primary" loading={busy} onClick={() => {
          void operate(async () => {
            try {
              const result = await request<{answer: string}>(`/ai/requests/${pending.id}/approve`, {}, 190000);
              setAnswer(result.answer);
              setMessage('');
            } finally {
              setPending(undefined);
            }
          });
        }}>确认并发送</Button>
        <Button disabled={busy} onClick={() => cancel(pending.id)}>取消发送</Button>
      </div>
    </section>}
    {answer && <section className="backtest-form"><h2>模型回答</h2><div className="wrapped-text">{answer}</div></section>}
    <section className="backtest-history">
      <div className="section-heading"><h2>最近的模型请求</h2>
        <Button disabled={busy} onClick={() => void operate(async () => undefined)}>刷新审计</Button></div>
      {!audit.length && <p>暂无请求记录。</p>}
      {audit.map(item => <div className="audit-row" key={item.id}>
        <Tag>{statusLabels[item.status] ?? item.status}</Tag>
        <span>{new Date(item.created_at).toLocaleString('zh-CN')}</span>
        <span>{item.model}</span><span>{item.provider}</span>
        <code title={item.message_hash}>{item.message_hash.slice(0, 12)}</code>
        {item.status === 'pending' && item.id !== pending?.id && <Button size="small" disabled={busy} onClick={() => cancel(item.id)}>取消待发请求</Button>}
      </div>)}
    </section>
  </section>;
}
