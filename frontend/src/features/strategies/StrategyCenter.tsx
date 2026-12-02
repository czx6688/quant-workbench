import {useEffect, useState} from 'react';
import {Alert, Button} from 'antd';
import {reviewedVersions,type ReviewedVersion} from '../../api/mining';
import {getStrategies, saveStrategy, type SavedStrategy} from '../../api/backtests';
import {getFactorCatalog, getFactors, type CatalogFactor, type FactorSelection, type FactorVersion} from '../../api/factors';
import FactorCatalog from '../factors/FactorCatalog';
import FactorConfiguration, {type EditableFactor} from '../factors/FactorConfiguration';
import PythonPreview from '../factors/PythonPreview';

const runnableExample = "def strategy(closes, params):\n    return {} if not closes else {symbol: params['target_weight'] / len(closes) for symbol in closes}\n";
const draftExample = '# Python 策略草稿：仅保存，不执行\n';
const editable = (selection?: FactorSelection['factors']): EditableFactor[] =>
  (selection ?? []).map((item, index) => ({...item, key: String(index)}));

export default function StrategyCenter({initialSelection, onBacktest}: {
  initialSelection?: FactorSelection;
  onBacktest?: (id: string) => void;
} = {}) {
  const [items, setItems] = useState<SavedStrategy[]>([]);
  const [name, setName] = useState('');
  const [template, setTemplate] = useState(initialSelection ? 'factor_combo' : 'equal_weight');
  const [target, setTarget] = useState('95');
  const [lookback, setLookback] = useState(5);
  const [top, setTop] = useState(2);
  const [code, setCode] = useState(draftExample);
  const [parent, setParent] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [factors, setFactors] = useState(() => editable(initialSelection?.factors));
  const [missing, setMissing] = useState<FactorSelection['missing']>(initialSelection?.missing ?? 'exclude');
  const [catalog, setCatalog] = useState<CatalogFactor[]>([]);
  const [versions, setVersions] = useState<FactorVersion[]>([]);
  const [mined,setMined]=useState<ReviewedVersion[]>([]);
  const [catalogError, setCatalogError] = useState('');
  const [catalogRetry, setCatalogRetry] = useState(0);
  const python = template === 'python_draft' || template === 'python_subset';
  const combination = template === 'factor_combo';

  useEffect(() => {
    let disposed = false;
    getStrategies().then(result => {
      if (!disposed) setItems(current => [...current, ...result.items.filter(item => !current.some(saved => saved.id === item.id))]);
    }).catch(failure => {if (!disposed) setError(failure.message);});
    return () => {disposed = true;};
  }, []);

  useEffect(() => {
    if (!combination) return;
    let disposed = false;
    setCatalogError('');
    reviewedVersions().then(rows=>{if(!disposed && Array.isArray(rows))setMined(rows);}).catch(()=>{if(!disposed)setMined([]);});
    Promise.all([getFactorCatalog(), getFactors()]).then(([builtins, custom]) => {
      if (!disposed) {setCatalog(builtins.items); setVersions(custom.items);}
    }).catch(failure => {if (!disposed) setCatalogError(failure.message);});
    return () => {disposed = true;};
  }, [combination, catalogRetry]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (combination && !factors.length) return;
    setBusy(true);
    setError('');
    try {
      const saved = await saveStrategy({
        name, template, target_weight: String(Number(target) / 100), lookback, top, parent,
        ...(python ? {code} : {}),
        ...(combination ? {factors: factors.map(({key: _key, ...item}) => item), missing} : {}),
      });
      setItems(current => [saved, ...current.filter(item => item.id !== saved.id)]);
      setParent(null);
      setName('');
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : '保存失败');
    } finally {
      setBusy(false);
    }
  }

  function revise(item: SavedStrategy) {
    setParent(item.id);
    setName(item.name);
    setTemplate(item.template);
    setTarget(String(Number(item.target_weight) * 100));
    setLookback(item.lookback);
    setTop(item.top);
    setCode(item.code ?? draftExample);
    setFactors(editable(item.factors));
    setMissing(item.missing ?? 'exclude');
  }

  return <section className="backtest-center">
    <Alert type="info" message="保存策略版本后可运行回测"
      description="支持等权、动量和受限 Python 策略，也可保存多因子组合。"/>
    {error && <Alert type="error" message={error}/>}
    <form className="backtest-form" onSubmit={submit}>
      <h2>{parent ? '保存策略新版本' : '创建策略'}</h2>
      <div className="backtest-fields">
        <label>策略名称<input value={name} maxLength={80} required onChange={event => setName(event.target.value)}/></label>
        <label>选股规则<select value={template} onChange={event => {
          setTemplate(event.target.value);
          if (event.target.value === 'python_subset' && code === draftExample) setCode(runnableExample);
        }}>
          <option value="equal_weight">股票池等权分配</option>
          <option value="momentum">动量排名选股</option>
          <option value="factor_combo">多因子组合</option>
          <option value="python_subset">受限 Python 策略</option>
          <option value="python_draft">Python 策略草稿（文本）</option>
        </select></label>
        {template !== 'python_draft' && <label>{template === 'python_subset' ? '仓位参数（%）' : '目标仓位（%）'}
          <input type="number" min="1" max="100" value={target} required onChange={event => setTarget(event.target.value)}/></label>}
        {(template === 'momentum' || template === 'python_subset') &&
          <label>回看交易日<input type="number" min="1" max="503" value={lookback} required
            onChange={event => setLookback(Number(event.target.value))}/></label>}
        {(combination || template === 'momentum' || template === 'python_subset') &&
          <label>{template === 'python_subset' ? '持股数量参数' : '持股数量'}
            <input type="number" min="1" max="20" value={top} required onChange={event => setTop(Number(event.target.value))}/></label>}
      </div>
      {combination && <>
        <div className="strategy-factor-toolbar">
          <h3>组合因子</h3>
          <FactorCatalog items={catalog} custom={versions} mined={mined} selected={factors} onChange={setFactors}/>
        </div>
        <FactorConfiguration items={factors} catalog={catalog} versions={versions} onChange={setFactors}/>
        {!!catalogError && <Alert type="error" message={catalogError}
          action={<Button onClick={() => setCatalogRetry(count => count + 1)}>重新加载因子</Button>}/>}
        <div className="backtest-fields">
          <label>缺失值处理<select value={missing} onChange={event => setMissing(event.target.value as FactorSelection['missing'])}>
            <option value="exclude">排除缺失证券</option>
            <option value="neutral">缺失因子给中性分</option>
          </select></label>
        </div>
      </>}
      {python && <label className="factor-editor">Python 策略代码<textarea required rows={14} maxLength={50000} spellCheck={false}
        value={code} onChange={event => setCode(event.target.value)}/></label>}
      <Button type="primary" htmlType="submit" loading={busy} disabled={combination && !factors.length}>保存策略</Button>
      {python && <PythonPreview key={code + lookback + target + top} kind="strategy" code={code}
        parameters={() => ({lookback, target_weight: Number(target) / 100, top})}/>}
    </form>
    <h2>已保存的策略版本</h2>
    {!items.length && <p>暂无策略，请先创建。</p>}
    {items.map(item => <p key={item.id}><strong>{item.name} · v{item.version}</strong>{'　'}
      {item.template === 'python_draft' ? 'Python 草稿 · 不可回测'
        : item.template === 'python_subset' ? '受限 Python · 可回测'
        : item.template === 'factor_combo' ? `${item.factors?.length ?? 0} 个因子 · 持股前 ${item.top} 只`
        : `目标仓位 ${Number(item.target_weight) * 100}%`}{'　'}
      <Button onClick={() => revise(item)}>修改为新版本</Button>{' '}
      {onBacktest && item.template !== 'python_draft' && <Button onClick={() => onBacktest(item.id)}>在回测中心使用</Button>}
    </p>)}
  </section>;
}
