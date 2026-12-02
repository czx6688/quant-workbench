import {useEffect, useState, type FormEvent, type ReactNode} from 'react';
import {Alert, Button, Dropdown} from 'antd';
import {DownOutlined, LogoutOutlined, SafetyOutlined, UserOutlined} from '@ant-design/icons';
import './login.css';

type Session = {username: string | null; expires_at: number | null};
const anonymous: Session = {username: null, expires_at: null};
const passwordControls = /[\x00-\x1f\x7f-\x9f]/;

class AuthError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function auth(action: string, body?: object) {
  const response = await fetch('/api/v1/auth/' + action, {
    method: body === undefined ? 'GET' : 'POST',
    headers: body === undefined ? undefined : {'Content-Type': 'application/json'},
    body: body === undefined ? undefined : JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
    cache: 'no-store',
  });
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new AuthError(data?.detail?.message ?? '登录服务暂不可用，请重试。', response.status);
  if (!data || (typeof data.username !== 'string' && data.username !== null)) {
    throw new Error('无法读取登录状态，请重启工作台后重试。');
  }
  return data as Session;
}

export default function LoginGate({children}: {children: ReactNode | ((account: ReactNode) => ReactNode)}) {
  const [session, setSession] = useState<Session>();
  const [changing, setChanging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    auth('status').then(current => {
      if (active) setSession(current);
    }).catch(failure => {
      if (active) {
        setSession(anonymous);
        setError(failure instanceof Error ? failure.message : '登录服务暂不可用，请重试。');
      }
    });
    return () => {active = false;};
  }, []);

  useEffect(() => {
    if (session?.expires_at == null || busy) return;
    let active = true;
    const check = () => {
      void auth('status').then(current => {
        if (active) setSession(current);
      }).catch(() => {});
    };
    const expiryTimer = setTimeout(() => {
      if (!active) return;
      setSession(anonymous);
      setChanging(false);
      setError('登录会话已到期，请重新登录。');
    }, Math.max(0, session.expires_at * 1000 - Date.now()));
    window.addEventListener('focus', check);
    return () => {
      active = false;
      clearTimeout(expiryTimer);
      window.removeEventListener('focus', check);
    };
  }, [session?.expires_at, busy]);

  async function operate(action: string, body: object) {
    setBusy(true);
    setError('');
    try {
      setSession(await auth(action, body));
      setChanging(false);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '操作失败，请重试。');
      if (action === 'password' && failure instanceof AuthError && failure.status === 401) {
        const current = await auth('status').catch(() => undefined);
        if (current) setSession(current);
      }
    } finally {
      setBusy(false);
    }
  }

  if (session?.username && !changing) {
    const account = <div className="auth-account-bar">
      <Dropdown trigger={['click']} placement="bottomRight" menu={{items: [
        {key: 'password', label: '修改密码', icon: <SafetyOutlined aria-hidden="true"/>, onClick: () => {setChanging(true); setError('');}},
        {key: 'logout', label: '退出登录', icon: <LogoutOutlined aria-hidden="true"/>, onClick: () => void operate('logout', {})},
      ]}}>
        <Button className="account-trigger" disabled={busy} aria-label={`工作台账户 ${session.username}`} aria-haspopup="menu">
          <UserOutlined aria-hidden="true"/><span className="account-name">{session.username}</span><DownOutlined aria-hidden="true"/>
        </Button>
      </Dropdown>
    </div>;
    return <>
      {error && <Alert type="error" showIcon message={error}/>}
      {typeof children === 'function' ? children(account) : <>{account}{children}</>}
    </>;
  }

  const passwordScreen = Boolean(session?.username && changing);
  const title = passwordScreen ? '修改工作台密码' : '登录量化工作台';
  return <main className="auth-screen">
    <section className="auth-card" aria-labelledby="auth-title">
      <span className="auth-mark" aria-hidden="true">Q</span>
      <h1 id="auth-title">{title}</h1>
      {error && <Alert type="error" showIcon message={error}/>}
      {session === undefined ? <p role="status">正在验证登录状态…</p> : passwordScreen
        ? <PasswordForm busy={busy} submit={(current, next) =>
          void operate('password', {current_password: current, new_password: next})
        } cancel={() => {setChanging(false); setError('');}} />
        : <LoginForm busy={busy} submit={(username, password) => void operate('login', {username, password})}/>}
    </section>
  </main>;
}

function LoginForm({busy, submit}: {busy: boolean; submit: (username: string, password: string) => void}) {
  function enter(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    submit(String(fields.get('username')), String(fields.get('password')));
  }
  return <form onSubmit={enter}>
    <fieldset disabled={busy} className="auth-fields">
      <label>用户名<input name="username" autoComplete="username" required pattern="[A-Za-z0-9]+" maxLength={32} title="仅输入英文字母和数字"/></label>
      <label>密码<input name="password" type="password" autoComplete="current-password" required/></label>
    </fieldset>
    <Button type="primary" htmlType="submit" loading={busy} aria-label="登录" block>登录</Button>
  </form>;
}

function PasswordForm({busy, submit, cancel}: {
  busy: boolean; submit: (current: string, next: string) => void; cancel: () => void;
}) {
  const [error, setError] = useState('');
  function change(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const next = String(fields.get('new_password'));
    if (next !== fields.get('confirmation')) {
      setError('两次输入的新密码不一致。');
      return;
    }
    if (!next.trim() || passwordControls.test(next)) {
      setError('请输入非空白且不含控制字符的新密码。');
      return;
    }
    setError('');
    submit(String(fields.get('current_password')), next);
  }
  return <form onSubmit={change}>
    {error && <Alert type="error" showIcon message={error}/>}
    <fieldset disabled={busy} className="auth-fields">
      <label>当前密码<input name="current_password" type="password" autoComplete="current-password" required/></label>
      <label>新密码<input name="new_password" type="password" autoComplete="new-password" required/></label>
      <label>确认新密码<input name="confirmation" type="password" autoComplete="new-password" required/></label>
    </fieldset>
    <div className="auth-actions">
      <Button type="primary" htmlType="submit" loading={busy}>修改密码</Button>
      <Button onClick={cancel} disabled={busy}>返回工作台</Button>
    </div>
  </form>;
}
