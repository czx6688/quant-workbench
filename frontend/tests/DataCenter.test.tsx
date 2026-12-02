import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import DataCenter from '../src/features/data-center/DataCenter';
import { getBars, listDatasets, type DatasetSummary } from '../src/api/datasets';

vi.mock('../src/api/datasets', () => ({ getBars: vi.fn(), listDatasets: vi.fn() }));
const sample: DatasetSummary = {
  id: 'a'.repeat(64), created_at: '2026-11-17T02:00:00Z', is_synthetic: true,
  schema_version: 'synthetic-daily-v1', generator_version: 'sha256-integer-v1',
  spec: { seed: 42, instruments: 1, sessions: 20, start: '2024-01-02' },
  start: '2024-01-02', end: '2024-01-29',
  quality: { status: 'passed', rows: 20, suspended_rows: 0, checks: [], limitations: [] },
};
beforeEach(() => vi.clearAllMocks());

describe('synthetic data browsing', () => {
  it('shows where to import market data when the repository is empty', async () => {
    vi.mocked(listDatasets).mockResolvedValue({items: []});
    render(<DataCenter />);
    expect(await screen.findByText(/尚无数据快照/)).toBeInTheDocument();
    expect(screen.getByText('行情与历史资料')).toBeInTheDocument();
    expect(getBars).not.toHaveBeenCalled();
  });
  it('loads a verified snapshot and paginates bars', async () => {
    vi.mocked(listDatasets).mockResolvedValue({items: [sample]});
    vi.mocked(getBars).mockResolvedValue({total: 20, items: [{symbol: 'SYN0001', trade_date: '2024-01-02', available_at:'2024-01-02T16:00:00+08:00', open_cents:1000, high_cents:1020, low_cents:990, close_cents:1010, volume_shares:100, suspended:false}]});
    render(<DataCenter />);
    fireEvent.click(await screen.findByRole('button', {name: /模拟股票池/}));
    expect(await screen.findByText('SYN0001')).toBeInTheDocument();
    expect(screen.getByText('10.10')).toBeInTheDocument();
    fireEvent.click(screen.getByTitle('2'));
    await waitFor(() => expect(getBars).toHaveBeenLastCalledWith(sample.id, 10));
    expect(screen.getByText(sample.id)).toBeInTheDocument();
  });
  it('shows repository errors instead of an empty-success state', async () => {
    vi.mocked(listDatasets).mockRejectedValue(new Error('数据库未就绪，请检查迁移。'));
    render(<DataCenter />);
    expect(await screen.findByText('数据库未就绪，请检查迁移。')).toBeInTheDocument();
    expect(screen.queryByText(/尚无数据快照/)).not.toBeInTheDocument();
  });
});
