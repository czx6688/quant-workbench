import {lazy, Suspense, useCallback, useState, type ReactNode} from 'react';
import {AppstoreOutlined, HomeOutlined} from '@ant-design/icons';
import type {DatasetSummary} from './api/datasets';
import type {FactorSelection} from './api/factors';
import type {EditableFactor} from './features/factors/FactorConfiguration';
import LoginGate from './features/auth/LoginGate';
import IntegrationStatus from './features/IntegrationStatus';
import Overview, {modules, type Workspace} from './features/Overview';

const AIWorkbench = lazy(() => import('./features/ai/AIWorkbench'));
const FactorMining = lazy(() => import('./features/ai/FactorMining'));
const FactorCenter = lazy(() => import('./features/factors/FactorCenter'));
const BacktestCenter = lazy(() => import('./features/backtests/BacktestCenter'));
const StrategyCenter = lazy(() => import('./features/strategies/StrategyCenter'));
const DataCenter = lazy(() => import('./features/data-center/DataCenter'));
const BrokerCenter = lazy(() => import('./features/paper/BrokerCenter'));

export default function App() {
  return <LoginGate>{account => <Workbench account={account}/>}</LoginGate>;
}

export function Workbench({account}: {account?: ReactNode} = {}) {
  const [researchData, setResearchData] = useState<DatasetSummary>();
  const [draftFactors, setDraftFactors] = useState<EditableFactor[]>([]);
  const [strategySelection, setStrategySelection] = useState<FactorSelection>();
  const [backtestStrategy, setBacktestStrategy] = useState<string>();
  const [backtestDataset, setBacktestDataset] = useState<DatasetSummary>();
  const [active, setActive] = useState<Workspace>('overview');
  const [integrationRevision, setIntegrationRevision] = useState(0);
  const refreshIntegrations = useCallback(() => setIntegrationRevision(value => value + 1), []);
  const openWorkspace = useCallback((workspace: Workspace) => {
    setActive(workspace);
    document.documentElement.scrollTop = 0;
  }, []);
  const selected = modules.find(module => module.id === active);
  const PageIcon = selected?.icon;

  return <div className="workbench">
    <header className="navigation-header">
      <div className="navigation-inner">
        <button className="brand" aria-label="QUANT WORKBENCH 首页" onClick={() => openWorkspace('overview')}>
          <span className="brand-mark" aria-hidden="true">Q<span/></span>
          <span>QUANT<small>WORKBENCH</small></span>
        </button>
        <nav aria-label="主导航">
          <button className="nav-item" aria-current={active === 'overview' ? 'page' : undefined} onClick={() => openWorkspace('overview')}>
            <HomeOutlined aria-hidden="true"/>工作台概览
          </button>
          {modules.map(({id, name, icon: Icon}) => <button key={id} className="nav-item"
            aria-current={active === id ? 'page' : undefined} onClick={() => openWorkspace(id)}>
            <Icon aria-hidden="true"/>{name}
          </button>)}
        </nav>
        {account}
      </div>
    </header>
    <main className="main-shell">
      <div className="workspace-context">
        <div className="breadcrumb"><AppstoreOutlined aria-hidden="true"/>研究空间<span>/</span>{selected?.name ?? '工作台概览'}</div>
        <div className="workspace-mode"><span className="local-dot"/>本地研究 · 模拟交易</div>
      </div>
      {selected && PageIcon ? <>
        <header className="page-intro">
            <span className="module-icon"><PageIcon aria-hidden="true"/></span>
            <div><h1>{selected.name}</h1><p>{selected.description}</p></div>
        </header>
        <IntegrationStatus revision={integrationRevision}/>
        <div className="page-content"><Suspense fallback={<p className="workspace-loading" role="status">正在打开{selected.name}…</p>}>
            {active === 'factors' && <FactorCenter dataset={researchData} draftFactors={draftFactors} onDraftFactorsChange={setDraftFactors}
              choose={() => openWorkspace('data')} createStrategy={selection => {
                setStrategySelection(selection);
                openWorkspace('strategies');
              }}/>}
            {active === 'strategies' && <StrategyCenter initialSelection={strategySelection} onBacktest={identity => {
              setBacktestDataset(strategySelection ? researchData : undefined);
              setStrategySelection(undefined);
              setBacktestStrategy(identity);
              openWorkspace('backtests');
            }}/>}
            {active === 'backtests' && <BacktestCenter initialStrategy={backtestStrategy} initialDataset={backtestDataset}/>}
            {active === 'data' && <DataCenter onIntegrationChange={refreshIntegrations} onResearch={data => {
              setResearchData(data);
              openWorkspace('factors');
            }}/>}
            {active === 'mining' && <FactorMining strategy={selection => {
              setStrategySelection(selection);
              setResearchData(undefined);
              openWorkspace('strategies');
            }}/>}
            {active === 'ai' && <AIWorkbench snapshot={researchData}/>}
            {active === 'paper' && <BrokerCenter onIntegrationChange={refreshIntegrations}/>}
        </Suspense></div>
      </> : <Overview open={openWorkspace} integrationRevision={integrationRevision}/>}
      <footer className="workspace-footer"><span>QUANT WORKBENCH</span><span>本地研究 · 模拟优先 · 结果可追溯</span></footer>
    </main>
  </div>;
}
