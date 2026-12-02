import {useEffect, useState} from 'react';
import {
  ApartmentOutlined, AppstoreOutlined, ArrowRightOutlined, BarChartOutlined, BranchesOutlined, ClockCircleOutlined,
  DatabaseOutlined, ExperimentOutlined, LineChartOutlined, RobotOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import {Progress, Tag} from 'antd';
import {getJobs, getStrategies, type JobSummary} from '../api/backtests';
import {listDatasets} from '../api/datasets';
import {getFactorCatalog} from '../api/factors';
import IntegrationStatus from './IntegrationStatus';
import {jobStatusLabels} from './backtests/jobStatus';

export const modules = [
  {id: 'factors', name: '因子研究', icon: ExperimentOutlined, description: '从行情、基本面和财报中选取因子，评价组合并创建策略。', action: '打开因子研究'},
  {id: 'strategies', name: '策略研究', icon: ApartmentOutlined, description: '保存多因子、等权、动量和受限 Python 策略版本。', action: '打开策略研究'},
  {id: 'backtests', name: '回测中心', icon: LineChartOutlined, description: '运行策略版本，查看净值、成交、持仓与运行清单。', action: '配置并运行回测'},
  {id: 'data', name: '数据中心', icon: DatabaseOutlined, description: '管理行情快照，导入财务和历史成分，连接付费数据接口。', action: '浏览数据快照'},
  {id: 'mining', name: 'AI 因子挖掘', icon: BranchesOutlined, description: '生成研究假设，使用 Qlib 评价候选因子并审核入库。', action: '打开因子挖掘'},
  {id: 'ai', name: 'AI 工作台', icon: RobotOutlined, description: '生成研究提示词、使用研究助手，配置模型服务与 Agent。', action: '进入 AI 工作台'},
  {id: 'paper', name: '模拟交易', icon: ThunderboltOutlined, description: '连接券商模拟账户，查看资金、持仓和订单。', action: '打开模拟交易'},
] as const;

type Module = typeof modules[number]['id'];
export type Workspace = 'overview' | Module;
type Counts = Partial<Record<Module, string>>;
const metrics = [
  {id: 'factors', label: '内置因子', icon: ExperimentOutlined, load: async () => String((await getFactorCatalog()).items.length)},
  {id: 'strategies', label: '策略版本', icon: ApartmentOutlined, load: async () => String((await getStrategies()).items.length)},
  {id: 'backtests', label: '近期回测任务', icon: BarChartOutlined},
  {id: 'data', label: '行情快照', icon: DatabaseOutlined, load: async () => {
    const {items} = await listDatasets(0);
    return items.length === 20 ? '≥20' : String(items.length);
  }},
] as const;

const jobDate = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
});

export default function Overview({open, integrationRevision}: {open: (id: Module) => void; integrationRevision: number}) {
  const [counts, setCounts] = useState<Counts>({});
  const [jobs, setJobs] = useState<JobSummary[]>();
  const [jobError, setJobError] = useState(false);

  useEffect(() => {
    let disposed = false;
    for (const metric of metrics) {
      if ('load' in metric) {
        void metric.load().then(count => {
          if (!disposed) setCounts(current => ({...current, [metric.id]: count}));
        }).catch(() => {});
      }
    }
    return () => {disposed = true;};
  }, []);

  useEffect(() => {
    let disposed = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function loadJobs() {
      try {
        const {items} = await getJobs();
        if (disposed) return;
        setJobs(items);
        setJobError(false);
        if (items.some(job => job.status === 'queued' || job.status === 'running')) {
          timer = setTimeout(() => void loadJobs(), 4000);
        }
      } catch {
        if (!disposed) {
          setJobs(undefined);
          setJobError(true);
        }
      }
    }
    void loadJobs();
    return () => {disposed = true; clearTimeout(timer);};
  }, []);

  return <>
    <header className="overview-hero">
      <div className="hero-copy">
        <span className="eyebrow">QUANTITATIVE RESEARCH WORKBENCH</span>
        <h1 aria-label="量化研究，从这里开始">量化研究，<span>从这里开始</span></h1>
        <p>管理行情、因子和策略，运行并复现回测。<br className="hero-break"/> 结合 AI 研究与模拟交易，验证从数据到策略的全过程。</p>
      </div>
    </header>
    <section className="overview-metrics" aria-label="研究数据概览">
      {metrics.map(({id, label, icon: Icon}) => {
        const count = id === 'backtests' ? jobs?.length : counts[id];
        return <button className="metric" key={id} onClick={() => open(id)}>
          <span className="metric-icon"><Icon aria-hidden="true"/></span>
          <span className="metric-copy"><span>{label}</span><strong>{count ?? '—'}</strong></span>
          <ArrowRightOutlined className="metric-arrow" aria-hidden="true"/>
        </button>;
      })}
    </section>
    <IntegrationStatus revision={integrationRevision}/>
    <section className="overview-modules" aria-labelledby="modules-title">
      <div className="overview-section-heading">
        <h2 id="modules-title"><AppstoreOutlined aria-hidden="true"/>研究功能模块</h2>
      </div>
      <div className="module-grid">
        {modules.map(({id, name, description, icon: Icon, action}) => <button className={`module-card module-${id}`} key={id} onClick={() => open(id)}>
          <span className="module-copy">
            <span className="module-icon"><Icon aria-hidden="true"/></span>
            <span><span className="module-name">{name}</span><span className="module-description">{description}</span></span>
          </span>
          <span className="module-art" aria-hidden="true"><i/><i/><i/><i/><i/></span>
          <span className="card-link">{action}<ArrowRightOutlined aria-hidden="true"/></span>
        </button>)}
      </div>
    </section>
    <section className="activity-panel" aria-labelledby="activity-title">
      <div className="overview-section-heading">
        <h2 id="activity-title"><ClockCircleOutlined aria-hidden="true"/>最近回测任务</h2>
        <button className="inline-link" onClick={() => open('backtests')}>查看全部任务<ArrowRightOutlined aria-hidden="true"/></button>
      </div>
      {jobs?.length ? <ul className="activity-list">{jobs.slice(0, 3).map(job => <li key={job.id}>
        <span className="activity-id"><code>{job.id.slice(0, 8)}</code><time dateTime={job.created_at}>{jobDate.format(new Date(job.created_at))}</time></span>
        <Progress aria-label="回测进度" percent={job.progress} size="small" status={job.status === 'failed' ? 'exception' : job.status === 'succeeded' ? 'success' : 'normal'}/>
        <Tag color={job.status === 'succeeded' ? 'success' : job.status === 'running' ? 'processing' : undefined}>{jobStatusLabels[job.status] ?? job.status}</Tag>
      </li>)}</ul> : <p className="activity-note">{jobError ? '暂时无法读取回测任务。' : jobs ? '还没有回测任务，可前往回测中心运行策略。' : '正在读取回测任务…'}</p>}
    </section>
  </>;
}
