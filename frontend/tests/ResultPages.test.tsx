import {render, screen, fireEvent, within} from '@testing-library/react';
import {it, expect, vi} from 'vitest';
import ResultPages from '../src/features/backtests/ResultPages';
import {getResultPage} from '../src/api/backtests';

vi.mock('../src/api/backtests', () => ({getResultPage: vi.fn(), importSecurityNames: vi.fn()}));

it('paginates daily rows with equity, named holdings and fills together', async () => {
  vi.mocked(getResultPage).mockImplementation(async (_id, page) => ({
    result_hash: 'hash', total: 41, names: {'SH.600000': '浦发银行', 'SZ.000001': '平安银行'},
    items: [{trade_date: page === 1 ? '2024-01-02' : '2024-01-03', equity_cents: 100000,
      cash_cents: 0, market_value_cents: 100000, held_symbols: ['SH.600000'], filled_symbols: ['SZ.000001']}],
  }));
  render(<ResultPages id="job"/>);
  const row = await screen.findByRole('row', {name: /2024-01-02/});
  expect(within(row).getByText('浦发银行（600000）')).toBeInTheDocument();
  expect(within(row).getByText('平安银行（000001）')).toBeInTheDocument();
  expect(screen.queryByRole('columnheader', {name: /方向|股数|成交价|手续费/})).not.toBeInTheDocument();
  fireEvent.click(screen.getByTitle('2'));
  expect(await screen.findByRole('row', {name: /2024-01-03/})).toBeInTheDocument();
  expect(getResultPage).toHaveBeenCalledWith('job', 2);
  expect(screen.getByRole('link', {name: '导出 CSV'})).toHaveAttribute('href', '/api/v1/backtests/job/results/daily.csv');
});
