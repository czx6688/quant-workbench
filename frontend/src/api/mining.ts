import {request} from './backtests';
import type {ResearchFactor} from './factors';

export interface ReviewedVersion {
  id:string;
  version:number;
  proposal:{name:string;expression:NonNullable<ResearchFactor['expression']>};
}

export function strategyComponent(item:ReviewedVersion):ResearchFactor {
  const expression=item.proposal.expression;
  return {kind:'mining',mining_id:item.id,expression,lookback:expression.window,direction:'high',weight:1};
}

export const reviewedVersions=()=>request<ReviewedVersion[]>('/mining/library/options');

export function miningSourceLabel(source:string) {
  switch (source) {
    case 'USER MARKET DATA': return '用户行情';
    case 'SYNTHETIC DATA': return '合成行情';
    case 'EXAMPLE DATA': return '示例行情';
    default: return source;
  }
}
