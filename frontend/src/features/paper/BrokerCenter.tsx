import {useEffect, useState} from 'react';
import {Alert, Button, Popconfirm, Table, Tag} from 'antd';
import {request} from '../../api/backtests';

type Provider = 'futu' | 'alpaca';
type Position = {symbol: string; quantity: string | null; market_value: string | null};
type BrokerOrder = {id: string; symbol: string; side: string; status: string; quantity: string | null;
  filled_quantity: string | null; price: string | null; can_cancel: boolean};
type Account = {provider: Provider; account_id: string; currency: string; status: string;
  equity: string | null; cash: string | null; positions: Position[]; orders: BrokerOrder[]};
type Approval = {approval_id: string; provider: Provider; symbol: string; side: 'buy' | 'sell'; quantity: number; price: string};
const labels = {futu: '富途 OpenD', alpaca: 'Alpaca Paper'};
const base = '/broker-paper';
const sideName = (side: string) => side === 'buy' ? '买入' : side === 'sell' ? '卖出' : side;

export default function BrokerCenter({onIntegrationChange}: {onIntegrationChange?: () => void} = {}) {
  const [provider, setProvider] = useState<Provider>('futu');
  const [futuSdk, setFutuSdk] = useState<boolean>();
  const [port, setPort] = useState(11111);
  const [keyId, setKeyId] = useState('');
  const [secret, setSecret] = useState('');
  const [account, setAccount] = useState<Account | null>(null);
  const [symbol, setSymbol] = useState('');
  const [side, setSide] = useState<'buy' | 'sell'>('buy');
  const [quantity, setQuantity] = useState(100);
  const [price, setPrice] = useState('');
  const [approval, setApproval] = useState<Approval>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let disposed = false;
    void request<{futu_sdk: boolean}>(base + '/options').then(value => {
      if (!disposed) setFutuSdk(value.futu_sdk);
    }).catch(failure => {if (!disposed) setError(failure.message);});
    void request<Account | null>(base + '/state', undefined, 45000).then(value => {
      if (!disposed) setAccount(value);
    }).catch(failure => {if (!disposed) setError(failure.message);});
    return () => {disposed = true;};
  }, []);

  async function operate(action: () => Promise<void>) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '券商接口操作失败');
    } finally {
      setBusy(false);
    }
  }

  async function refresh() {
    setAccount(await request<Account | null>(base + '/state', undefined, 45000));
  }

  return <section className="backtest-center">
    {error && <Alert type="error" showIcon message={error}/>}
    {notice && <Alert type="success" showIcon message={notice}/>}
    {!account ? <form className="backtest-form" onSubmit={event => {
      event.preventDefault();
      const body = provider === 'futu' ? {provider, port} : {provider, key_id: keyId, secret};
      setKeyId('');
      setSecret('');
      void operate(async () => {
        setAccount(await request<Account>(base + '/connect', body, 45000));
        onIntegrationChange?.();
        setSymbol('');
      });
    }}>
      <h2>连接券商模拟账户</h2>
      <fieldset className="backtest-fields research-fields" disabled={busy}>
        <label>模拟接口<select value={provider} onChange={e => {
          setProvider(e.target.value as Provider); setKeyId(''); setSecret('');
        }}>
          <option value="futu">富途 OpenD · A 股模拟</option><option value="alpaca">Alpaca Paper · 美股模拟</option>
        </select></label>
        {provider === 'futu' ? <label>本机 OpenD 端口<input value={port || ''} type="number" min={1024} max={65535} required
          onChange={e => setPort(Number(e.target.value))}/></label> : <>
          <label>Paper Key ID<input value={keyId} type="password" maxLength={100} required autoComplete="off" onChange={e => setKeyId(e.target.value)}/></label>
          <label>Paper Secret Key<input value={secret} type="password" maxLength={256} required autoComplete="off" onChange={e => setSecret(e.target.value)}/></label>
        </>}
      </fieldset>
      {provider === 'futu' ? <>
        <p className="form-note">在本机 OpenD 中完成富途登录，并启用 A 股模拟证券账户。工作台只连接本机 OpenD。</p>
        {futuSdk === false && <Alert type="info" message="请在 backend 目录运行 uv sync --locked --extra futu 安装富途官方 SDK"/>}
        <a href="https://openapi.futunn.com/futu-api-doc/quick/opend-base.html" target="_blank" rel="noopener noreferrer">打开富途 OpenD 官方说明</a>
      </> : <>
        <p className="form-note">在 Alpaca 模拟控制台生成 Paper 凭据。凭据仅在当前工作台登录会话内使用。</p>
        <a href="https://app.alpaca.markets/" target="_blank" rel="noopener noreferrer">打开 Alpaca 控制台</a>
      </>}
      <div className="research-actions broker-actions"><Button type="primary" htmlType="submit" loading={busy}
        disabled={provider === 'futu' && futuSdk === false}>连接模拟账户</Button></div>
    </form> : <>
      <section className="backtest-form">
        <div className="section-heading"><h2>{labels[account.provider]} <Tag color="processing">模拟</Tag></h2>
          <div className="research-actions">
            <Button disabled={busy} onClick={() => void operate(refresh)}>刷新券商账户</Button>
            <Button disabled={busy} onClick={() => void operate(async () => {
              await request(base + '/disconnect', {});
              setAccount(null);
              setApproval(undefined);
              onIntegrationChange?.();
            })}>断开券商</Button>
          </div>
        </div>
        <p className="form-note">账户尾号 {account.account_id} · {account.status} · {account.currency}</p>
        <div className="result-summary"><div>账户权益<strong>{account.equity ?? '—'}</strong></div><div>现金<strong>{account.cash ?? '—'}</strong></div></div>
      </section>
      <form className="backtest-form" onSubmit={event => {
        event.preventDefault();
        void operate(async () => {
          setApproval(await request<Approval>(base + '/orders/preview', {symbol: symbol.trim().toUpperCase(), side, quantity, price}));
        });
      }}>
        <h2>模拟限价订单</h2>
        <fieldset className="backtest-fields research-fields" disabled={busy || Boolean(approval)}>
          <label>模拟证券代码<input required value={symbol} maxLength={12} placeholder={account.provider === 'futu' ? 'SH.600000' : 'AAPL'}
            onChange={e => setSymbol(e.target.value)}/></label>
          <label>模拟订单方向<select value={side} onChange={e => setSide(e.target.value as 'buy' | 'sell')}>
            <option value="buy">买入</option><option value="sell">卖出</option>
          </select></label>
          <label>数量（股）<input required value={quantity || ''} type="number" min={1} max={100000} onChange={e => setQuantity(Number(e.target.value))}/></label>
          <label>限价（{account.currency}）<input required value={price} type="number" min="0.01" step="0.01" onChange={e => setPrice(e.target.value)}/></label>
        </fieldset>
        {approval ? <div className="broker-review" aria-label="确认模拟订单">
          <p>{labels[approval.provider]} · {sideName(approval.side)} {approval.symbol} {approval.quantity} 股 · {approval.price} {account.currency} · 当日有效</p>
          <div className="research-actions">
            <Button type="primary" loading={busy} onClick={() => void operate(async () => {
              try {
                const result = await request<{id: string}>(base + '/orders/submit', {approval_id: approval.approval_id}, 35000);
                setNotice(`券商已返回模拟订单 ${result.id}`);
                await refresh();
              } finally {
                setApproval(undefined);
              }
            })}>确认提交模拟订单</Button>
            <Button disabled={busy} onClick={() => setApproval(undefined)}>返回编辑</Button>
          </div>
        </div> : <Button type="primary" htmlType="submit" loading={busy}>核对模拟订单</Button>}
      </form>
      <section className="backtest-form">
        <h2>券商持仓</h2>
        <Table rowKey="symbol" size="small" dataSource={account.positions} columns={[
          {title: '证券', dataIndex: 'symbol'}, {title: '数量', dataIndex: 'quantity'}, {title: '市值', dataIndex: 'market_value'},
        ]}/>
        <h2>券商订单</h2>
        <Table<BrokerOrder> rowKey="id" size="small" dataSource={account.orders} scroll={{x: 700}} columns={[
          {title: '证券', dataIndex: 'symbol'}, {title: '方向', dataIndex: 'side', render: sideName},
          {title: '状态', dataIndex: 'status'}, {title: '数量', dataIndex: 'quantity'},
          {title: '已成交', dataIndex: 'filled_quantity'}, {title: '限价', dataIndex: 'price'},
          {title: '操作', key: 'action', render: (_, item) => item.can_cancel && <Popconfirm title="撤销此模拟订单？"
            onConfirm={() => void operate(async () => {
              await request(base + '/orders/cancel', {order_id: item.id});
              await refresh();
            })}><Button size="small" disabled={busy}>撤销模拟单</Button></Popconfirm>},
        ]}/>
      </section>
    </>}
  </section>;
}
