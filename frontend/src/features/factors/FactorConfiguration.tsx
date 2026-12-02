import {Button} from 'antd';
import type {CatalogFactor, FactorVersion, ResearchFactor} from '../../api/factors';

export type EditableFactor = ResearchFactor & {key: string};

export default function FactorConfiguration({items, catalog, versions = [], onChange}: {
  items: EditableFactor[]; catalog: CatalogFactor[]; versions?: FactorVersion[];
  onChange: (items: EditableFactor[]) => void;
}) {
  function edit(key: string, values: Partial<ResearchFactor>) {
    onChange(items.map(item => item.key === key ? {...item, ...values} : item));
  }
  return <>{items.map((item, index) => {
    const definition = catalog.find(factor => factor.id === item.kind);
    const custom = versions.find(factor => factor.id === item.version_id);
    return <fieldset className="research-component" key={item.key}>
      <legend>{index + 1} · {item.kind === 'python' ? custom?.name ?? 'Python 因子' : definition?.name ?? (item.expression ? item.expression.op+'('+item.expression.window+') · '+item.mining_id?.slice(0,8) : item.kind)}</legend>
      <div className="backtest-fields">
        {(item.kind === 'python' || definition?.default_lookback != null) && <label>因子回看期（交易日）
          <input type="number" required min={definition?.min_lookback ?? 1} max={definition?.max_lookback ?? 503}
            value={item.lookback ?? ''} onChange={e => edit(item.key, {lookback: Number(e.target.value) || undefined})}/></label>}
        <label>排序方向<select value={item.direction} onChange={e => edit(item.key, {direction: e.target.value as ResearchFactor['direction']})}>
          <option value="high">值高得分高</option><option value="low">值低得分高</option>
        </select></label>
        <label>相对权重<input type="number" required min={0.000001} max={1000000} step="any" value={item.weight || ''}
          onChange={e => edit(item.key, {weight: Number(e.target.value)})}/></label>
      </div>
      <Button size="small" onClick={() => onChange(items.filter(other => other.key !== item.key))}>移除此因子</Button>
    </fieldset>;
  })}</>;
}
