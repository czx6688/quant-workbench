import {request} from './backtests';

export interface FinancialVersion {
  id: string;
  snapshot: string;
  source: string;
  rows: number;
  metrics: string[];
  symbol_count: number;
  start: string;
  end: string;
  created_at: string;
  merged_from?: string[];
}

export const listFinancial = (snapshot: string) =>
  request<{items: FinancialVersion[]}>(`/datasets/${snapshot}/financial?limit=100`);

export const mergeFinancial = (snapshot: string, versions: string[], source: string) =>
  request<FinancialVersion>(`/datasets/${snapshot}/financial/merge`, {versions, source}, 60000);

export async function importFinancial(snapshot: string, file: File, source: string) {
  if (file.size > 10 * 1024 * 1024) throw new Error('财务 CSV 文件不能超过 10 MB');
  const session = await fetch('/api/v1/session');
  if (!session.ok) throw new Error('当前会话不可用，请刷新页面');
  const response = await fetch(`/api/v1/datasets/${snapshot}/financial/import-csv`, {
    method: 'POST',
    headers: {'Content-Type': 'text/csv', 'X-Workbench-Token': (await session.json()).token,
      'X-File-Name': encodeURIComponent(file.name), 'X-Data-Source': encodeURIComponent(source)},
    body: file, signal: AbortSignal.timeout(60000),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail?.message ?? '财务数据导入失败');
  return result as FinancialVersion;
}
