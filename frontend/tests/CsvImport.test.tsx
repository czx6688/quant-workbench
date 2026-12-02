import {render,screen,fireEvent,waitFor} from '@testing-library/react';
import {beforeEach,it,expect,vi} from 'vitest';
import CsvImport from '../src/features/data-center/CsvImport';
import {importCsvBatch} from '../src/api/datasets';
vi.mock('../src/api/datasets',()=>({importCsvBatch:vi.fn()}));
beforeEach(()=>{vi.clearAllMocks();localStorage.clear();});
it('shows column rules and imports CSV as the local backtest selection',async()=>{
 const item={id:'a'.repeat(64),is_synthetic:false,quality:{rows:2},spec:{instruments:1}};
 vi.mocked(importCsvBatch).mockResolvedValue(item as Awaited<ReturnType<typeof importCsvBatch>>);
 const callback=vi.fn();render(<CsvImport onImported={callback}/>);
 expect(screen.getByText('按列名识别行情字段，列顺序不限')).toBeInTheDocument();
 expect(screen.getByRole('button',{name:/下载 CSV 模板/})).toBeInTheDocument();
 expect(screen.getByText('open')).toBeInTheDocument();expect(screen.getByText('close')).toBeInTheDocument();
 expect(screen.getByLabelText('本地 CSV 文件')).toHaveAttribute('multiple');
 const file=new File(['date,symbol'], 'prices.csv',{type:'text/csv'});
 fireEvent.change(screen.getByLabelText('本地 CSV 文件'),{target:{files:[file]}});
 await waitFor(()=>expect(callback).toHaveBeenCalledWith(item));
 expect(localStorage.getItem('qw-data-local')).toBe(item.id);
 expect(await screen.findByText(/汇总成功/)).toBeInTheDocument();
});
it('shows row errors without selecting rejected data',async()=>{
 vi.mocked(importCsvBatch).mockRejectedValue(new Error('第 3 行：价格错误'));
 const callback=vi.fn();render(<CsvImport onImported={callback}/>);
 fireEvent.change(screen.getByLabelText('本地 CSV 文件'),{target:{files:[new File(['bad'],'bad.csv')]}});
 expect(await screen.findByText('第 3 行：价格错误')).toBeInTheDocument();
 expect(callback).not.toHaveBeenCalled();expect(localStorage.getItem('qw-data-local')).toBeNull();
});
