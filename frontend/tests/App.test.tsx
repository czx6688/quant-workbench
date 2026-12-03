import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import {Workbench} from '../src/App';

const disconnected = {tushare_imported: false, broker_provider: null, futu_sdk: true};

describe('integration dashboard', () => {
  it('shows the interface status and opens the strategy workspace', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation((url: string) => Promise.resolve(new Response(JSON.stringify(
      url.endsWith('/integrations/status') ? disconnected : {items: []}
    )))));
    render(<Workbench />);
    expect(await screen.findByText('待验证')).toBeInTheDocument();
    expect(screen.getAllByText('未连接')).toHaveLength(2);
    fireEvent.click(within(screen.getByRole('navigation')).getByRole('button', { name: /策略研究$/ }));
    expect(await screen.findByRole('heading', {name: '创建策略'})).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: /工作台概览/  }));
    expect(screen.getByRole('heading', { name: '量化研究，从这里开始' })).toBeInTheDocument();
  });

  it('reports unreadable status and supports retry', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new Error('offline'));
    vi.stubGlobal('fetch', fetchMock);
    render(<Workbench />);
    expect(await screen.findByText(/无法读取接口接入情况/)).toBeInTheDocument();
    expect(screen.getAllByText('未知')).toHaveLength(3);
    await waitFor(() => expect(screen.getByRole('button', { name: /刷新状态/ })).not.toHaveClass('ant-btn-loading'));
    fetchMock.mockImplementation(() => Promise.resolve(new Response(JSON.stringify(disconnected))));
    fireEvent.click(screen.getByRole('button', { name: /刷新状态/ }));
    expect(await screen.findByText('待验证')).toBeInTheDocument();
  });

  it('distinguishes a prior data import from the current paper connection', async () => {
    vi.stubGlobal('fetch', vi.fn().mockImplementation(() => Promise.resolve(new Response(JSON.stringify({
      tushare_imported: true, broker_provider: 'alpaca', futu_sdk: false,
    })))));
    render(<Workbench />);
    expect(await screen.findByText('曾成功导入')).toBeInTheDocument();
    expect(screen.getByText('会话已接入')).toBeInTheDocument();
    expect(screen.getByText('缺少 SDK')).toBeInTheDocument();
  });

  it('opens both AI workflows through one entry and keeps a prompt draft when switching tabs', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const payload = url.endsWith('/integrations/status') ? disconnected
        : url.endsWith('/ai/capability') ? {enabled: false, reason: '尚未绑定模型'}
        : url.endsWith('/ai/services') ? {providers: [], routes: [], agents: [], frameworks: []}
        : {items: []};
      return new Response(JSON.stringify(payload));
    }));
    render(<Workbench/>);
    const nav = within(screen.getByRole('navigation', {name: '主导航'}));
    expect(nav.getAllByRole('button')).toHaveLength(8);
    expect(nav.getByRole('button', {name: 'AI 因子挖掘'})).toBeInTheDocument();
    fireEvent.click(nav.getByRole('button', {name: 'AI 工作台'}));
    fireEvent.change(await screen.findByLabelText('补充信息（可选）'), {target: {value: '研究草稿'}});
    fireEvent.click(screen.getByRole('tab', {name: '研究助手'}));
    fireEvent.click(await screen.findByRole('button', {name: '配置模型'}));
    expect(screen.getByRole('tab', {name: '模型服务与 Agent'})).toHaveAttribute('aria-selected', 'true');
    expect(await screen.findByLabelText('服务名称')).toBeVisible();
    fireEvent.click(screen.getByRole('tab', {name: '研究提示词'}));
    expect(screen.getByLabelText('补充信息（可选）')).toHaveValue('研究草稿');
  }, 15_000);
});
