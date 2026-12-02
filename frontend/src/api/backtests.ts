import type {FactorSelection} from './factors';

export interface RunParameters {
  snapshot: string; strategy: string; start: string; end: string; universe: string;
  symbols: string[]; strategy_id?: string; data_source?: string; lookback?: number; top?: number; timeout_seconds?: number;
  market_history_id?: string; historical_universe?: string; financial_version_id?: string;
  benchmark_index?: IndexBenchmark;
  config: Record<string, string | number>;
}
export interface IndexBenchmark {
  code: string; name: string; prices: Record<string, [string, string]>;
}
export interface BacktestReport {
  metrics: Record<string, number | null>;
  benchmark_name: string; benchmark_nav: number | null; excess_return: number | null;
}
export interface JobSummary { id: string; status: string; progress: number; created_at: string; error: string | null }
export interface Job extends JobSummary {
  manifest_hash: string; result_hash: string | null;
  manifest: {data_loading?:string;request: RunParameters; symbols: string[]; effective_start: string; effective_end: string; rules: string[]; is_synthetic: boolean};
  result: null | {
    summary?:{final_equity_cents:number;benchmark_nav?:number|null;excess_return?:number|null;curve_count:number;order_count:number;filled:number;rejected:number};
    metrics?:Record<string,number|null>;
    config: {initial_cash_cents: number};
    orders: {signal_date: string; trade_date: string; symbol: string; side: string; quantity: number; status: string; reason: string | null; price_cents: number | null; fees: {commission:number;sell_tax:number;transfer:number}}[];
    curve: {trade_date: string; cash_cents: number; market_value_cents: number; equity_cents: number; positions: [string,number][]; sellable:[string,number][]; benchmark_nav?:number; excess_return?:number}[];
  };
}
export async function request<T>(path: string, body?: unknown, timeoutMs = 15000): Promise<T> {
  const headers: Record<string,string> = {};
  if (body !== undefined) {
    const session = await fetch('/api/v1/session');
    if (!session.ok) throw new Error('无法建立本地会话，请刷新页面');
    headers['X-Workbench-Token'] = (await session.json()).token;
    headers['Content-Type'] = 'application/json';
  }
  const response = await fetch('/api/v1' + path, {method: body === undefined ? 'GET' : 'POST', headers,
    body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(timeoutMs)});
  const result = await response.json();
  if (!response.ok) throw new Error(result.detail?.message ?? (typeof result.detail==='string' ? result.detail : undefined) ?? (Array.isArray(result.detail) ? result.detail.map((item: {msg:string}) => item.msg).join('；') : '请求失败，请检查服务与数据库迁移'));
  return result;
}
export const getOptions = () => request<{universes: {id:string;name:string;available:boolean}[];real_universe_reason:string;min_date?:string;max_date?:string}>('/backtests/options');
export interface SavedStrategy extends Partial<FactorSelection> {
  id:string;name:string;version:number;template:string;target_weight:string;lookback:number;top:number;
  parent?:string|null;code?:string
}
export const getStrategies = () => request<{items:SavedStrategy[]}>('/strategies');
export const saveStrategy = (draft:Omit<SavedStrategy,'id'|'version'>) => request<SavedStrategy>('/strategies',draft);
export const importDataset = (data:unknown) => request<import('./datasets').DatasetSummary>('/datasets/import',data);
export const getJobs = () => request<{items:JobSummary[]}>('/backtests');
export const getJob = (id:string) => request<Job>('/backtests/' + id+'?view=summary');
export interface DailyResultRow {trade_date:string;cash_cents:number;market_value_cents:number;equity_cents:number;receivables_cents?:number;benchmark_nav?:number;held_symbols:string[];filled_symbols:string[]}
export const getResultPage=(id:string,page:number)=>request<{items:DailyResultRow[];names?:Record<string,string>;total:number;result_hash:string|null}>(`/backtests/${id}/results/daily?offset=${(page-1)*20}&limit=20`);
export const getBacktestReport = (id:string) => request<BacktestReport>(`/backtests/${id}/report`);

async function uploadReportCsv<T>(path:string,file:File):Promise<T> {
  if (file.size > 10 * 1024 * 1024) throw new Error('CSV 文件不能超过 10 MB');
  const session = await fetch('/api/v1/session');
  if (!session.ok) throw new Error('无法建立本地会话，请刷新页面');
  const response = await fetch('/api/v1' + path, {method:'POST', body:file,
    headers:{'Content-Type':'text/csv','X-Workbench-Token':(await session.json()).token,
             'X-File-Name':encodeURIComponent(file.name)},signal:AbortSignal.timeout(30000)});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail?.message ?? '无法导入 CSV');
  return data;
}
export const importSecurityNames = (file:File) => uploadReportCsv<{count:number}>('/datasets/security-names',file);
export const importIndexBenchmark = (file:File) => uploadReportCsv<IndexBenchmark>('/backtests/index-benchmark',file);
export const submitJob = (parameters:RunParameters, request_key:string) => request<Job>('/backtests', {parameters, request_key});
export const cancelJob = (id:string) => request<Job>('/backtests/' + id + '/cancel', {});
export const replayJob = (id:string) => request<Job>('/backtests/' + id + '/replay', {request_key:crypto.randomUUID()});
