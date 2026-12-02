import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import BacktestCenter from '../src/features/backtests/BacktestCenter';
import { getDataset, listDatasets } from '../src/api/datasets';
import { getStrategies, cancelJob, getJob, getJobs, getOptions, submitJob, type Job } from '../src/api/backtests';
import { getFactorCatalog } from '../src/api/factors';
import { listFinancial } from '../src/api/financial';

vi.mock('../src/api/datasets',()=>({getDataset:vi.fn(),listDatasets:vi.fn()}));
vi.mock('../src/api/backtests',()=>({getStrategies:vi.fn(),importDataset:vi.fn(),getOptions:vi.fn(),getJobs:vi.fn(),getJob:vi.fn(),submitJob:vi.fn(),cancelJob:vi.fn(),replayJob:vi.fn()}));
vi.mock('../src/api/marketHistory',()=>({listMarketHistory:vi.fn().mockResolvedValue({items:[]})}));
vi.mock('../src/api/financial',()=>({listFinancial:vi.fn()}));
vi.mock('../src/api/factors',()=>({getFactorCatalog:vi.fn()}));
const snapshot='a'.repeat(64);
const job = {id:'run-1',status:'succeeded',progress:100,created_at:'2026-11-17T00:00:00Z',error:null,
  manifest_hash:'b'.repeat(64),result_hash:null,
  manifest:{request:{snapshot,strategy:'equal_weight',start:'2024-01-05',end:'2024-01-26',universe:'synthetic_custom',symbols:['SYN0002'],lookback:5,top:2,timeout_seconds:60,config:{slippage_bps:15}},symbols:['SYN0002'],effective_start:'2024-01-05',effective_end:'2024-01-26',rules:[],is_synthetic:true},result:null} satisfies Job;

beforeEach(()=>{
  vi.clearAllMocks();
  localStorage.clear();
  vi.mocked(getStrategies).mockResolvedValue({items:[{id:'c'.repeat(64),name:'我的策略',version:1,template:'equal_weight',target_weight:'.95',lookback:5,top:2}]});
  vi.mocked(listDatasets).mockResolvedValue({items:[{id:snapshot,symbols:['SYN0001','SYN0002'],created_at:'2026-11-17T00:00:00Z',is_synthetic:true,schema_version:'v1',generator_version:'v1',start:'2024-01-02',end:'2024-02-01',spec:{seed:42,sessions:23,instruments:2,start:'2024-01-02'},quality:{status:'passed',rows:46,suspended_rows:0,checks:[],limitations:[]}}]});
  vi.mocked(getOptions).mockResolvedValue({universes:[{id:'synthetic_all',name:'全部模拟股票',available:true},{id:'synthetic_custom',name:'自选模拟股票',available:true},{id:'csi500',name:'中证 500 成分股',available:false}],real_universe_reason:'缺少数据'});
  vi.mocked(getJobs).mockResolvedValue({items:[]});
  vi.mocked(submitJob).mockResolvedValue(job);
  vi.mocked(getJob).mockResolvedValue(job);
});

describe('web backtest configuration',()=>{
  it('removes the data version selector and uses the CSV chosen in data center',async()=>{
    const id='d'.repeat(64);
    localStorage.setItem('qw-data-local',id);
    vi.mocked(getDataset).mockResolvedValue({id,is_synthetic:false,symbols:['SH.600000'],created_at:'2026-01-01',schema_version:'local-csv-v1',generator_version:'csv-import-v1',start:'2024-01-02',end:'2024-01-03',spec:{start:'2024-01-02',sessions:2,instruments:1},quality:{status:'passed',rows:2,suspended_rows:0,checks:[],limitations:[]}});
    render(<BacktestCenter/>);
    await screen.findByText(/当前使用：/);
    expect(screen.queryByLabelText('数据版本')).not.toBeInTheDocument();
    expect(screen.queryByText('导入模拟数据 JSON')).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('数据来源'),{target:{value:'local'}});
    await screen.findByText(/当前使用：本地 CSV/);
    fireEvent.click(screen.getByRole('button',{name:'开始回测'}));
    await waitFor(()=>expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({snapshot:id,data_source:'local'}),expect.any(String)));
  });
  it('submits user dates, costs and custom universe; disables real indices',async()=>{
    render(<BacktestCenter/>);
    await screen.findByText(/当前使用：/);
    expect(screen.getByRole('option',{name:/中证 500 成分股/})).toBeDisabled();
    fireEvent.input(screen.getByLabelText('开始日期'),{target:{value:'2024-01-05'}});
    fireEvent.input(screen.getByLabelText('结束日期'),{target:{value:'2024-01-26'}});
    fireEvent.change(screen.getByLabelText(/滑点/),{target:{value:'15'}});
    fireEvent.change(screen.getByLabelText('手续费（%，买卖双向）'),{target:{value:'0.05'}});
    fireEvent.change(screen.getByLabelText('股票池范围'),{target:{value:'synthetic_custom'}});
    const select=screen.getByLabelText('自选股票（可多选）') as HTMLSelectElement;
    select.options[1].selected=true; fireEvent.change(select);
    fireEvent.click(screen.getByRole('button',{name:'开始回测'}));
    await waitFor(()=>expect(submitJob).toHaveBeenCalled());
    const parameters=vi.mocked(submitJob).mock.calls[0][0];
    expect(parameters.strategy_id).toBe('c'.repeat(64));
    expect(parameters.timeout_seconds).toBeUndefined();
    expect(screen.getByLabelText('开始日期')).toHaveAttribute('min','1990-01-01');
    expect(screen.getByLabelText('初始资金（元）')).toHaveAttribute('step','100');
    expect(parameters).toMatchObject({start:'2024-01-05',end:'2024-01-26',symbols:['SYN0002'],universe:'synthetic_custom',config:{slippage_bps:15,fee_rate:'0.0005'}});
    expect(await screen.findByText(/运行详情 · 已完成/)).toBeInTheDocument();
  });
  it('shows server validation errors and preserves configuration',async()=>{
    vi.mocked(submitJob).mockRejectedValue(new Error('日期必须在快照覆盖范围内'));
    render(<BacktestCenter/>);
    await screen.findByText(/当前使用：/);
    fireEvent.click(screen.getByRole('button',{name:'开始回测'}));
    expect(await screen.findByText('日期必须在快照覆盖范围内')).toBeInTheDocument();
    expect(screen.getByLabelText('开始日期')).toHaveValue('2024-01-02');
  });
  it('cancels an active task',async()=>{
    const running={...job,status:'running',progress:20};
    vi.mocked(getJob).mockResolvedValue(running);
    vi.mocked(submitJob).mockResolvedValue(running);
    vi.mocked(cancelJob).mockResolvedValue({...job,status:'cancelled'});
    render(<BacktestCenter/>);
    await screen.findByText(/当前使用：/);
    fireEvent.click(screen.getByRole('button',{name:'开始回测'}));
    fireEvent.click(await screen.findByRole('button',{name:'取消任务'}));
    await waitFor(()=>expect(cancelJob).toHaveBeenCalledWith('run-1'));
    expect(await screen.findByText(/运行详情 · 已取消/)).toBeInTheDocument();
  });
  it('honors the selected combo and freezes its matching financial version',async()=>{
    const id='d'.repeat(64);
    const financial='e'.repeat(64);
    const combo='f'.repeat(64);
    const dataset={id,is_synthetic:false,symbols:['SH.600000'],created_at:'2026-01-01',schema_version:'local-csv-v2',
      generator_version:'csv-import-v2',start:'2024-01-02',end:'2024-01-05',spec:{start:'2024-01-02',sessions:4,instruments:1},
      quality:{status:'passed',rows:4,suspended_rows:0,checks:[],limitations:[]}};
    vi.mocked(getStrategies).mockResolvedValue({items:[
      {id:'c'.repeat(64),name:'另一策略',version:1,template:'equal_weight',target_weight:'.95',lookback:5,top:2},
      {id:combo,name:'多因子研究',version:1,template:'factor_combo',target_weight:'.4',lookback:5,top:1,missing:'exclude',
        factors:[{kind:'eps',direction:'high',weight:1}]},
    ]});
    vi.mocked(getFactorCatalog).mockResolvedValue({items:[
      {id:'eps',name:'每股收益',description:'EPS',group:'financial',unit:'cny',
        default_lookback:null,min_lookback:1,max_lookback:1,requires_financial:true},
    ]});
    vi.mocked(listFinancial).mockResolvedValue({items:[{id:financial,snapshot:id,source:'研究财务',
      rows:1,metrics:['eps'],symbol_count:1,start:'2023-12-31',end:'2023-12-31',created_at:'2026-01-01'}]});
    render(<BacktestCenter initialStrategy={combo} initialDataset={dataset}/>);
    await screen.findByRole('option',{name:/研究财务/});
    expect(screen.getByLabelText('已保存策略')).toHaveValue(combo);
    expect(listFinancial).toHaveBeenCalledWith(id);
    expect(screen.getByRole('button',{name:'开始回测'})).toBeDisabled();
    fireEvent.change(screen.getByLabelText('财务数据版本'),{target:{value:financial}});
    fireEvent.click(screen.getByRole('button',{name:'开始回测'}));
    await waitFor(()=>expect(submitJob).toHaveBeenCalledWith(expect.objectContaining({
      strategy_id:combo, snapshot:id, data_source:'local', financial_version_id:financial,
    }),expect.any(String)));
  });
});
