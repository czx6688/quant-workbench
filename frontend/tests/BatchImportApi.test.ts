import {it,expect,vi,afterEach} from 'vitest';
import {importCsvBatch} from '../src/api/datasets';
afterEach(()=>vi.unstubAllGlobals());
it('caps concurrency, reuses uploads and publishes only after all files succeed',async()=>{
 const files=Array.from({length:8},(_,i)=>new File(['csv'],`SH.${600000+i}.csv`));
 const cache=new Map<File,string>();cache.set(files[0],'a'.repeat(64));
 let active=0,peak=0,uploaded=0;
 const fetcher=vi.fn(async (url:string)=>{
   if(url.endsWith('/session'))return new Response(JSON.stringify({token:'token'}));
   if(url.endsWith('/batch-files')){active++;peak=Math.max(peak,active);await new Promise(r=>setTimeout(r,5));active--;uploaded++;return new Response(JSON.stringify({id:String(uploaded).repeat(64)}));}
   expect(active).toBe(0);expect(uploaded).toBe(7);return new Response(JSON.stringify({id:'batch'}));
 });vi.stubGlobal('fetch',fetcher);
 expect((await importCsvBatch(files,cache,()=>{},new AbortController().signal)).id).toBe('batch');
 expect(peak).toBeLessThanOrEqual(4);expect(cache.size).toBe(8);
 expect(fetcher.mock.calls.at(-1)?.[0]).toBe('/api/v1/datasets/batch-finish');
});
it('does not publish a partial batch when a file fails',async()=>{
 const fetcher=vi.fn(async (url:string)=>url.endsWith('/session')?new Response(JSON.stringify({token:'token'})):new Response(JSON.stringify({detail:{message:'第 2 行错误'}}),{status:422}));
 vi.stubGlobal('fetch',fetcher);const progress=vi.fn();
 await expect(importCsvBatch([new File(['bad'],'bad.csv')],new Map(),progress,new AbortController().signal)).rejects.toThrow('未发布汇总数据');
 expect(fetcher.mock.calls.some(([url])=>url.endsWith('/batch-finish'))).toBe(false);
 expect(progress.mock.calls.at(-1)?.[0].failures[0]).toEqual({name:'bad.csv',message:'第 2 行错误'});
});
