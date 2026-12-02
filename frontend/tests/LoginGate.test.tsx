import {fireEvent, render, screen, waitFor} from '@testing-library/react';
import {expect, it, vi} from 'vitest';
import LoginGate from '../src/features/auth/LoginGate';

it('validates the username and opens on first login, with optional password change and logout', async () => {
  const fetcher = vi.fn(async (url: string) => {
    const signedIn = url.endsWith('/login') || url.endsWith('/password');
    return new Response(JSON.stringify({
      username: signedIn ? 'admin' : null,
      expires_at: signedIn ? Math.floor(Date.now() / 1000) + 3600 : null,
    }));
  });
  vi.stubGlobal('fetch', fetcher);
  try {
    render(<LoginGate><div>工作台内容</div></LoginGate>);
    const username = await screen.findByLabelText('用户名');
    expect(screen.queryByText('工作台内容')).not.toBeInTheDocument();
    fireEvent.change(username, {target: {value: 'admin!'}});
    expect(username).toBeInvalid();
    fireEvent.change(username, {target: {value: 'admin'}});
    fireEvent.change(screen.getByLabelText('密码', {exact: true}), {target: {value: '123456'}});
    fireEvent.click(screen.getByRole('button', {name: '登录'}));

    expect(await screen.findByText('工作台内容')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', {name: '工作台账户 admin'}));
    fireEvent.click(await screen.findByRole('menuitem', {name: '修改密码'}));
    const current = await screen.findByLabelText('当前密码');
    expect(screen.queryByText('工作台内容')).not.toBeInTheDocument();
    fireEvent.change(current, {target: {value: '123456'}});
    const password = 'a';
    const next = screen.getByLabelText('新密码', {exact: true});
    expect(next).not.toHaveAttribute('minLength');
    expect(next).not.toHaveAttribute('maxLength');
    fireEvent.change(next, {target: {value: password}});
    fireEvent.change(screen.getByLabelText('确认新密码'), {target: {value: 'different-passphrase-2026'}});
    fireEvent.click(screen.getByRole('button', {name: '修改密码'}));
    expect(await screen.findByText('两次输入的新密码不一致。')).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledTimes(2);

    fireEvent.change(screen.getByLabelText('确认新密码'), {target: {value: password}});
    fireEvent.click(screen.getByRole('button', {name: '修改密码'}));
    expect(await screen.findByText('工作台内容')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', {name: '工作台账户 admin'}));
    fireEvent.click(await screen.findByRole('menuitem', {name: '退出登录'}));
    await waitFor(() => expect(screen.queryByText('工作台内容')).not.toBeInTheDocument());
    expect(await screen.findByLabelText('用户名')).toBeInTheDocument();
  } finally {
    vi.unstubAllGlobals();
  }
});
