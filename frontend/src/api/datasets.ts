export interface DatasetSummary {
  source?: string;
  files?:number; common_start?:string|null; common_end?:string|null; common_sessions?:number;
  coverage?:{id:string;symbol:string;start:string;end:string;rows:number}[];
  symbols?: string[];
  id: string; created_at: string; is_synthetic: boolean;
  schema_version: string; generator_version: string;
  spec: { seed?: number; sessions: number; instruments: number; start: string };
  start: string; end: string;
  quality: { status: string; rows: number; suspended_rows: number; checks: string[]; limitations: string[];unknown_st_rows?:number;unknown_listing_rows?:number };
}

export interface ImportProgress {completed:number;total:number;failures:{name:string;message:string}[];phase:'uploading'|'merging'}
export async function importCsvBatch(files:File[],cache:Map<File,string>,onProgress:(p:ImportProgress)=>void,signal:AbortSignal):Promise<DatasetSummary>{
  if(!files.length||files.length>6000)throw new Error('每批请选择 1 至 6000 个 CSV 文件');
  const session=await fetch('/api/v1/session',{signal});
  if(!session.ok)throw new Error('无法建立本地会话，请刷新页面');
  const token=(await session.json()).token;
  const failures:ImportProgress['failures']=[];let next=0,completed=0;
  const progress=()=>onProgress({completed,total:files.length,failures:[...failures],phase:'uploading'});
  progress();
  async function worker(){
    while(next<files.length&&!signal.aborted){
      const file=files[next++];
      try{
        if(!cache.has(file)){
          if(file.size>10*1024*1024)throw new Error('单文件不能超过 10 MB');
          const response=await fetch('/api/v1/datasets/batch-files',{method:'POST',headers:{'Content-Type':'text/csv; charset=utf-8','X-Workbench-Token':token,'X-File-Name':encodeURIComponent(file.name)},body:file,signal});
          const result=await response.json();
          if(!response.ok)throw new Error(result.detail?.message??'文件导入失败');
          cache.set(file,result.id);
        }
      }catch(e){if(!signal.aborted)failures.push({name:file.name,message:e instanceof Error?e.message:'上传失败'});}
      completed++;progress();
    }
  }
  await Promise.all(Array.from({length:Math.min(4,files.length)},()=>worker()));
  if(signal.aborted)throw new Error('导入已取消，成功上传的文件可在本页重试时复用');
  if(failures.length)throw new Error(`${failures.length} 个文件失败，未发布汇总数据。请查看错误列表；网络失败可重试，格式错误请修正后重新选择。`);
  onProgress({completed,total:files.length,failures:[],phase:'merging'});
  const response=await fetch('/api/v1/datasets/batch-finish',{method:'POST',headers:{'Content-Type':'application/json','X-Workbench-Token':token},body:JSON.stringify({files:files.map(f=>cache.get(f))}),signal});
  const result=await response.json();
  if(!response.ok)throw new Error(result.detail?.message??'汇总失败');
  return result;
}
export interface DailyBar {
  symbol: string; trade_date: string; available_at: string;
  open_cents: number; high_cents: number; low_cents: number; close_cents: number;
  volume_shares: number; suspended: boolean;
}

async function get<T>(path: string): Promise<T> {
  const response = await fetch(path, { signal: AbortSignal.timeout(10000) });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.detail?.message ?? '数据读取失败，请检查本地服务和数据库迁移。');
  }
  return response.json() as Promise<T>;
}
export const listDatasets = (offset: number) => get<{items: DatasetSummary[]}>(`/api/v1/datasets?limit=20&offset=${offset}`);
export const getBars = (id: string, offset: number) => get<{items: DailyBar[]; total: number}>(`/api/v1/datasets/${id}/bars?limit=10&offset=${offset}`);
export const getDataset = (id:string) => get<DatasetSummary>(`/api/v1/datasets/${id}`);

export async function importCsv(file:File):Promise<DatasetSummary>{
  if(file.size>10*1024*1024)throw new Error('CSV 文件不能超过 10 MB');
  const session=await fetch('/api/v1/session');
  if(!session.ok)throw new Error('无法建立本地会话，请刷新页面');
  const response=await fetch('/api/v1/datasets/import-csv',{method:'POST',headers:{'Content-Type':'text/csv; charset=utf-8','X-Workbench-Token':(await session.json()).token},body:file});
  const result=await response.json();
  if(!response.ok)throw new Error(result.detail?.message??'导入失败，请检查 CSV 格式');
  return result;
}
