import {request} from './backtests';

export interface FactorDraft {name:string;category:string;description:string;code:string;parameters:Record<string,unknown>;parent:string|null}
export interface FactorVersion extends FactorDraft {id:string;factor_id:string;version:number;created_at:string}
export const getFactors=()=>request<{items:FactorVersion[]}>('/factors');
export const saveFactor=(draft:FactorDraft)=>request<FactorVersion>('/factors',draft);

export interface CatalogFactor {
  id: string;
  name: string;
  group: 'market' | 'fundamental' | 'financial';
  category?: string;
  description: string;
  unit: string;
  default_lookback: number | null;
  min_lookback: number;
  max_lookback: number;
  requires_financial: boolean;
  financial_fields?: string[];
}
export const getFactorCatalog = () => request<{items: CatalogFactor[]}>('/factors/catalog');

export interface ResearchFactor {
  mining_id?:string;
  expression?:{op:string;window:number;field?:string;transform?:string};
  kind: string;
  lookback?: number | null;
  direction: 'high' | 'low';
  weight: number;
  version_id?: string;
}
export type FactorSelection = {factors: ResearchFactor[]; missing: ResearchParameters['missing']};
export interface ResearchParameters {
  snapshot: string;
  day: string;
  session: 'open' | 'close';
  symbols?: string[];
  factors: ResearchFactor[];
  missing: 'exclude' | 'neutral';
  forward_horizon?: number;
  market_history_id?: string;
  historical_universe?: string;
  financial_version_id?: string;
}
export interface ResearchResult {
  snapshot: string;
  day: string;
  as_of: string;
  requested_count: number;
  scored_count: number;
  coverage: number;
  price_basis?: string;
  components: (ResearchFactor & {normalized_weight: number; available_count: number; coverage: number})[];
  rows: {symbol: string; values: (number | null)[]; normalized: (number | null)[]; score: number | null; forward_return: number | null}[];
  evaluation: null | {horizon: number; start_day: string | null; end_day: string | null; paired_count: number; ic: number | null; rank_ic: number | null};
}
export const researchFactors = (parameters: ResearchParameters) => request<ResearchResult>('/factors/research', parameters, 300000);
