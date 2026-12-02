import {useState} from 'react';
import {CheckOutlined, CloseOutlined, PlusOutlined, SearchOutlined} from '@ant-design/icons';
import {Button, Empty, Input, Modal, Tabs, Tooltip} from 'antd';
import type {CatalogFactor, FactorVersion, ResearchFactor} from '../../api/factors';
import {strategyComponent, type ReviewedVersion} from '../../api/mining';
import type {EditableFactor} from './FactorConfiguration';

const limit = 16;
const tabs = {market: '基础因子', financial: '财报与估值', custom: '自定义因子'};
const units: Record<string, string> = {
  percent: '%', cny: '元', shares: '股', ratio: '倍', days: '日', inverse_million_cny: '每百万元',
};

type Tab = keyof typeof tabs;
type Choice = {
  id: string;
  name: string;
  tab: Tab;
  category: string;
  description: string;
  details?: string;
  factor: ResearchFactor;
};

function identity(factor: ResearchFactor) {
  return factor.version_id ?? factor.mining_id ?? factor.kind;
}

export default function FactorCatalog({items, custom, mined = [], selected, onChange}: {
  items: CatalogFactor[];
  custom: FactorVersion[];
  mined?: ReviewedVersion[];
  selected: EditableFactor[];
  onChange: (factors: EditableFactor[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<EditableFactor[]>([]);
  const [active, setActive] = useState<Tab>('market');
  const [category, setCategory] = useState('');
  const [query, setQuery] = useState('');
  const choices: Choice[] = [
    ...items.map((item): Choice => ({
      id: item.id,
      tab: item.group === 'market' || !item.requires_financial ? 'market' : 'financial',
      category: item.category ?? (item.group === 'market' ? '行情' : item.group === 'fundamental' ? '基本信息' : '财务指标'),
      name: item.name,
      description: item.description,
      details: [item.requires_financial && '财务数据', item.default_lookback && `${item.default_lookback} 日`, units[item.unit]]
        .filter(Boolean).join(' · '),
      factor: {kind: item.id, lookback: item.default_lookback ?? undefined, direction: 'high', weight: 1},
    })),
    ...custom.map((item): Choice => ({
      id: item.id, tab: 'custom', category: item.category, name: `${item.name} · v${item.version}`,
      description: item.description, details: 'Python',
      factor: {kind: 'python', version_id: item.id, lookback: 5, direction: 'high', weight: 1},
    })),
    ...mined.map((item): Choice => ({
      id: item.id, tab: 'custom', category: '已审核研究因子', name: `${item.proposal.name} · v${item.version}`,
      description: `${item.proposal.expression.op} · ${item.proposal.expression.window} 日`, details: '已审核版本',
      factor: strategyComponent(item),
    })),
  ];
  const byId = new Map(choices.map(choice => [choice.id, choice]));
  const selectedIds = new Set(draft.map(identity));
  const term = query.trim().toLocaleLowerCase();
  const tabChoices = choices.filter(choice => choice.tab === active);
  const categories = [...new Set(tabChoices.map(choice => choice.category))];
  const visible = term
    ? choices.filter(choice => [choice.name, choice.id, choice.category, choice.description]
      .some(text => text.toLocaleLowerCase().includes(term)))
    : tabChoices.filter(choice => !category || choice.category === category);
  const full = draft.length >= limit;

  function add(factor: ResearchFactor) {
    setDraft(current => current.length < limit ? [...current, {...factor, key: crypto.randomUUID()}] : current);
  }

  function toggle(choice: Choice) {
    if (selectedIds.has(choice.id)) {
      setDraft(current => current.filter(factor => identity(factor) !== choice.id));
    } else {
      add(choice.factor);
    }
  }

  return <>
    <Button icon={<PlusOutlined aria-hidden="true"/>} onClick={() => {
      setDraft(selected);
      setQuery('');
      setCategory('');
      setOpen(true);
    }}>选择打分因子</Button>
    <Modal className="factor-picker" title="选择打分因子" width={1120} open={open}
      onCancel={() => setOpen(false)} cancelText="取消" okText="应用选择"
      onOk={() => {onChange(draft); setOpen(false);}}>
      <div className="factor-picker-summary">
        <span>已选 <strong>{draft.length}</strong> / {limit}</span>
        <div className="factor-picker-tags" role="group" aria-label="已选因子">
          {!draft.length && <span className="factor-picker-hint">点击下方因子加入组合</span>}
          {draft.map(factor => {
            const name = byId.get(identity(factor))?.name ?? (factor.kind === 'python' ? 'Python 因子' : factor.kind);
            const label = factor.lookback && factor.kind !== 'mining' ? `${name}（${factor.lookback} 日）` : name;
            return <span className="factor-picker-chip" key={factor.key}>
              <span>{label}</span>
              {factor.lookback != null && factor.kind !== 'mining' && <button type="button" disabled={full}
                title="复制一组参数，应用后可设置不同回看期" aria-label={`复制${label}`} onClick={() => add(factor)}>
                <PlusOutlined aria-hidden="true"/>
              </button>}
              <button type="button" aria-label={`移除${label}`} onClick={() => setDraft(current => current.filter(item => item.key !== factor.key))}>
                <CloseOutlined aria-hidden="true"/>
              </button>
            </span>;
          })}
        </div>
      </div>
      <Input aria-label="搜索因子库" placeholder="搜索名称、分类、公式口径或因子 ID" value={query} allowClear
        prefix={<SearchOutlined aria-hidden="true"/>} onChange={event => setQuery(event.target.value)}/>
      <Tabs activeKey={active} onChange={key => {setActive(key as Tab); setCategory(''); setQuery('');}}
        items={Object.entries(tabs).map(([key, label]) => ({key, label, children: key === active &&
          <div className={term || !categories.length ? 'factor-picker-body factor-picker-results' : 'factor-picker-body'}>
            {!term && categories.length > 0 && <div className="factor-picker-categories" role="group" aria-label="因子子类">
              <button type="button" aria-pressed={!category} onClick={() => setCategory('')}>全部</button>
              {categories.map(name => <button type="button" key={name} aria-pressed={category === name}
                onClick={() => setCategory(name)}>{name}</button>)}
            </div>}
            <div className="factor-picker-matches">
              <p className="factor-picker-hint">{term ? '全库搜索 · ' : ''}{visible.length} 个因子</p>
              {visible.length ? <div className="factor-picker-grid">
                {visible.map(choice => <Tooltip key={choice.id} title={choice.description || undefined} trigger={['hover', 'focus']}>
                  <button type="button" className="factor-picker-tile" aria-label={choice.name} aria-pressed={selectedIds.has(choice.id)}
                    disabled={full && !selectedIds.has(choice.id)} onClick={() => toggle(choice)}>
                    <span className="factor-picker-name">{choice.name}</span>
                    {choice.details && <small>{choice.details}</small>}
                    {selectedIds.has(choice.id) && <CheckOutlined className="factor-picker-check" aria-hidden="true"/>}
                  </button>
                </Tooltip>)}
              </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={term ? '没有匹配的因子' : '此分类暂无可选因子'}/>}
            </div>
          </div>,
        }))}/>
      {full && <p className="factor-picker-hint" role="status">已达 {limit} 个因子的组合上限。</p>}
    </Modal>
  </>;
}
