import {request} from './backtests';

export interface HistoryVersion {
  id: string;
  name: string;
  source: string;
  coverage_start: string;
  coverage_end: string;
  universes: {key: string; name: string; changes: number}[];
  actions: number;
}

export const listMarketHistory = (snapshot: string) =>
  request<{items: HistoryVersion[]}>(`/market-history?snapshot=${encodeURIComponent(snapshot)}&limit=100`);
export const importMarketHistory = (document: unknown) => request<HistoryVersion>('/market-history', document);
export const getHistoricalMembers = (version: string, universe: string, day: string, session: string) =>
  request<{members: string[]; as_of: string}>(`/market-history/${version}/members?` + new URLSearchParams({universe, day, session}));
