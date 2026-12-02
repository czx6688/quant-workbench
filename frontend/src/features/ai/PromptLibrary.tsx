import {useRef, useState} from 'react';
import {Alert, Button, Select} from 'antd';
import type {DatasetSummary} from '../../api/datasets';

const prompts = {
  factor: ['设计因子', '请设计一个可复现的 A 股日频因子。说明定义、所需字段、单位、观测时点和缺失值口径。给出一个可手算的例子，并检查财报公布、复权或历史成分是否引入未来信息。'],
  backtest: ['设计回测方案', '请把研究目标转换成可复现的回测配置。列出股票池、数据版本、因子方向和权重、调仓规则、费用、滑点、基准及样本外验证。说明下单决策时点、成交时点，并给出可手算的验收样本。'],
  data: ['整理行情或财务数据', '请检查我提供的数据样本，根据表头确定证券、日期、未复权 OHLC、成交量和财务字段。保留证券代码前导零。说明单位及换算、重复和缺失处理。财务数据请区分报告期与带时区的可用时间，并保留修订记录。输出可导入工作台的 CSV 表头及两行样例。'],
  check: ['审阅回测结果', '请根据我提供的结果核对净值、成交和持仓。优先检查前视信息、幸存者偏差、停牌缺行、费用、交易限制和样本外波动。区分已验证结论、假设和所需补充数据。'],
} as const;

export default function PromptLibrary({snapshot}: {snapshot?: DatasetSummary}) {
  const [kind, setKind] = useState<keyof typeof prompts>('factor');
  const [notes, setNotes] = useState('');
  const [includeData, setIncludeData] = useState(false);
  const [notice, setNotice] = useState('');
  const preview = useRef<HTMLTextAreaElement>(null);
  const context = includeData && snapshot
    ? `\n\n工作台快照：${snapshot.id}\n日期范围：${snapshot.start} 至 ${snapshot.end}\n数据类型：${snapshot.is_synthetic ? '合成样本' : '用户行情快照'}，${snapshot.spec.instruments} 只证券。`
    : '';
  const prompt = `${prompts[kind][1]}${context}${notes.trim() ? '\n\n我的补充信息：\n' + notes.trim() : ''}`;

  async function copy() {
    try {
      await navigator.clipboard.writeText(prompt);
      setNotice('提示词已复制');
    } catch {
      preview.current?.focus();
      preview.current?.select();
      setNotice('提示词已选中，可按 Ctrl+C 复制');
    }
  }

  return <section className="backtest-center">
    <section className="backtest-form">
      <div className="section-heading"><h2>研究提示词</h2><Button type="primary" onClick={() => void copy()}>复制提示词</Button></div>
      <p className="form-note">选择任务，把提示词复制到你使用的 Agent。按需补充研究目标或样本，避免粘贴账户凭据。</p>
      <div className="backtest-fields"><label>研究任务
        <Select aria-label="研究任务" value={kind} options={Object.entries(prompts).map(([value, item]) => ({value, label: item[0]}))}
          onChange={value => {setKind(value); setNotice('');}}/>
      </label></div>
      <label className="factor-editor">补充信息（可选）<textarea rows={3} value={notes} maxLength={4000} onChange={event => {
        setNotes(event.target.value); setNotice('');
      }}/></label>
      {snapshot && <label><input type="checkbox" checked={includeData} onChange={event => setIncludeData(event.target.checked)}/> 加入当前快照的标识与日期</label>}
      <label className="factor-editor">提示词预览<textarea ref={preview} value={prompt} rows={8} readOnly/></label>
      {notice && <Alert type="success" showIcon message={notice}/>}
    </section>
  </section>;
}
