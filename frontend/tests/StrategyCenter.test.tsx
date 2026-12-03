import {render,screen,fireEvent,waitFor,within} from '@testing-library/react';
import {it,expect,vi} from 'vitest';
import StrategyCenter from '../src/features/strategies/StrategyCenter';
import {getStrategies,saveStrategy} from '../src/api/backtests';
import {getFactorCatalog,getFactors} from '../src/api/factors';
vi.mock('../src/api/backtests',()=>({getStrategies:vi.fn(),saveStrategy:vi.fn()}));
vi.mock('../src/api/mining', async importOriginal => ({
  ...await importOriginal<typeof import('../src/api/mining')>(),
  reviewedVersions:vi.fn().mockResolvedValue([]),
}));
vi.mock('../src/api/factors',()=>({getFactorCatalog:vi.fn(),getFactors:vi.fn()}));
it('saves user parameters and creates a new version from a saved strategy',async()=>{
  const saved={id:'a'.repeat(64),name:'我的动量',version:1,template:'momentum',target_weight:'.8',lookback:10,top:3};
  vi.mocked(getStrategies).mockResolvedValueOnce({items:[]}).mockResolvedValue({items:[saved]});
  vi.mocked(saveStrategy).mockResolvedValue(saved);
  render(<StrategyCenter/>);
  await screen.findByText('暂无策略，请先创建。');
  fireEvent.change(screen.getByLabelText('策略名称'),{target:{value:'我的动量'}});
  fireEvent.change(screen.getByLabelText('选股规则'),{target:{value:'momentum'}});
  fireEvent.change(screen.getByLabelText('目标仓位（%）'),{target:{value:'80'}});
  fireEvent.change(screen.getByLabelText('回看交易日'),{target:{value:'10'}});
  fireEvent.change(screen.getByLabelText('持股数量'),{target:{value:'3'}});
  fireEvent.click(screen.getByRole('button',{name:'保存策略'}));
  await waitFor(()=>expect(saveStrategy).toHaveBeenCalledWith({name:'我的动量',template:'momentum',target_weight:'0.8',lookback:10,top:3,parent:null}));
  fireEvent.click(await screen.findByRole('button',{name:'修改为新版本'}));
  fireEvent.change(screen.getByLabelText('策略名称'),{target:{value:'修改后的动量'}});
  fireEvent.click(screen.getByRole('button',{name:'保存策略'}));
  await waitFor(()=>expect(saveStrategy).toHaveBeenLastCalledWith(expect.objectContaining({name:'修改后的动量',parent:saved.id})));
});

it('saves Python source as an explicitly non-executable strategy draft',async()=>{
 vi.mocked(getStrategies).mockResolvedValue({items:[]});
 vi.mocked(saveStrategy).mockResolvedValue({id:'b'.repeat(64),name:'Python 研究',version:1,template:'python_draft',code:'# research',target_weight:'.95',lookback:5,top:2});
 render(<StrategyCenter/>);
 await screen.findByText('暂无策略，请先创建。');
 fireEvent.change(screen.getByLabelText('策略名称'),{target:{value:'Python 研究'}});
 fireEvent.change(screen.getByLabelText('选股规则'),{target:{value:'python_draft'}});
 fireEvent.change(screen.getByLabelText('Python 策略代码'),{target:{value:'# research'}});
 fireEvent.click(screen.getByRole('button',{name:'保存策略'}));
 await waitFor(()=>expect(saveStrategy).toHaveBeenLastCalledWith(expect.objectContaining({template:'python_draft',code:'# research'})));
});

it('carries a research combination into a saved and selectable backtest strategy',async()=>{
  const volume = {kind:'volume', direction:'low' as const, weight:2};
  const eps = {kind:'eps', direction:'high' as const, weight:1};
  const saved = {id:'c'.repeat(64),name:'财报成交组合',version:1,template:'factor_combo',target_weight:'.4',
    lookback:5,top:1,missing:'neutral' as const,factors:[volume,eps]};
  vi.mocked(getStrategies).mockResolvedValue({items:[]});
  vi.mocked(saveStrategy).mockResolvedValue(saved);
  vi.mocked(getFactors).mockResolvedValue({items:[]});
  vi.mocked(getFactorCatalog).mockResolvedValue({items:[
    {id:'volume',name:'成交量',group:'market',description:'成交量',unit:'shares',
      default_lookback:null,min_lookback:1,max_lookback:1,requires_financial:false},
    {id:'eps',name:'每股收益',group:'financial',description:'每股收益',unit:'cny',
      default_lookback:null,min_lookback:1,max_lookback:1,requires_financial:true},
  ]});
  const onBacktest = vi.fn();
  render(<StrategyCenter initialSelection={{factors:[volume],missing:'neutral'}} onBacktest={onBacktest}/>);
  expect(screen.getByLabelText('选股规则')).toHaveValue('factor_combo');
  await screen.findByText('1 · 成交量');
  fireEvent.click(screen.getByRole('button',{name:'选择打分因子'}));
  const picker = within(await screen.findByRole('dialog',{name:'选择打分因子'}));
  fireEvent.click(picker.getByRole('tab',{name:'财报与估值'}));
  fireEvent.click(picker.getByRole('button',{name:'每股收益'}));
  fireEvent.click(picker.getByRole('button',{name:'应用选择'}));
  fireEvent.change(screen.getByLabelText('策略名称'),{target:{value:saved.name}});
  fireEvent.change(screen.getByLabelText('目标仓位（%）'),{target:{value:'40'}});
  fireEvent.change(screen.getByLabelText('持股数量'),{target:{value:'1'}});
  fireEvent.click(screen.getByRole('button',{name:'保存策略'}));
  await waitFor(()=>expect(saveStrategy).toHaveBeenLastCalledWith(expect.objectContaining({
    name:saved.name,template:'factor_combo',target_weight:'0.4',top:1,missing:'neutral',factors:[volume,eps],
  })));
  fireEvent.click(await screen.findByRole('button',{name:'在回测中心使用'}));
  expect(onBacktest).toHaveBeenCalledWith(saved.id);
}, 15_000);
