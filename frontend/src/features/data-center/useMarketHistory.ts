import {useEffect, useState} from 'react';
import {listMarketHistory, type HistoryVersion} from '../../api/marketHistory';

export default function useMarketHistory(snapshot: string) {
  const [state, setState] = useState<{snapshot: string; items: HistoryVersion[]; error: string}>({snapshot: '', items: [], error: ''});
  useEffect(() => {
    if (!snapshot) return;
    let cancelled = false;
    listMarketHistory(snapshot).then(data => {
      if (!cancelled) setState({snapshot, items: data.items, error: ''});
    }).catch(failure => {
      if (!cancelled) setState({snapshot, items: [], error: failure.message});
    });
    return () => {cancelled = true;};
  }, [snapshot]);
  return state.snapshot === snapshot ? state : {snapshot, items: [], error: ''};
}
