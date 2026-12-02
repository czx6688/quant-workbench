export type HealthReport = { api: boolean; database: boolean; detail: string };

export async function getHealth(): Promise<HealthReport> {
  try {
    const [live, ready] = await Promise.all([
      fetch('/api/v1/health/live', { signal: AbortSignal.timeout(5000) }),
      fetch('/api/v1/health/ready', { signal: AbortSignal.timeout(5000) }),
    ]);
    if (!live.ok) throw new Error('API unavailable');
    const liveBody = await live.json();
    if (liveBody.status !== 'ok') throw new Error('Invalid health response');
    if (!ready.ok) return { api: true, database: false, detail: '数据库未就绪，请完成迁移并检查后端配置。' };
    const readyBody = await ready.json();
    if (readyBody.status !== 'ready') throw new Error('Invalid readiness response');
    return { api: true, database: true, detail: '本地服务与数据库已就绪。研究功能将按阶段开放。' };
  } catch {
    return { api: false, database: false, detail: '无法连接本地服务，请确认后端已启动后重新检查。' };
  }
}
