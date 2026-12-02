import {useState} from 'react';
import {Alert, Button} from 'antd';
import {request} from '../../api/backtests';

export default function PythonPreview({kind, code, parameters}: {
  kind: 'factor' | 'strategy'; code: string; parameters: () => unknown;
}) {
  const [closes, setCloses] = useState('');
  const [output, setOutput] = useState<string>();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function verify() {
    setBusy(true);
    setOutput(undefined);
    setError('');
    try {
      const result = await request<{runner: string; value: unknown}>('/python/preview', {
        kind, code, closes: JSON.parse(closes), parameters: parameters(),
      });
      setOutput(result.value === null ? '无因子值（null）' : JSON.stringify(result.value));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Python 验证失败');
    } finally {
      setBusy(false);
    }
  }

  return <details className="research-results">
    <summary>用样本验证受限 Python</summary>
    <p className="form-note">{kind === 'factor' ? '入口为 factor(closes, params)。请填入收盘价数组。' : '入口为 strategy(closes, params)。请填入以证券代码为键、收盘价数组为值的 JSON 对象。'}收盘价按时间从早到晚排列，单位为分。</p>
    <label className="factor-editor">样本收盘价（JSON）<textarea rows={3} value={closes} onChange={e => {
      setCloses(e.target.value);
      setOutput(undefined);
      setError('');
    }} disabled={busy}/></label>
    <Button loading={busy} disabled={!code.trim() || !closes.trim()} onClick={() => void verify()}>运行样本验证</Button>
    {error && <Alert type="error" message={error}/>}
    {output !== undefined && <p role="status">样本输出 <code>{output}</code></p>}
  </details>;
}
