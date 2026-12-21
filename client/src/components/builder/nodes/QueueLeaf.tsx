// Entity: Saved Cards
// Relationship: Opens the selected Card's queue in its existing Inspector without moving the Card or submitting work.

import { AGENT_CONTROL_COLORS as tones } from '../../graph/graphVisualTokens';

export type QueueLeafData = {
  label: string;
  count?: number;
  attention?: boolean;
  stale?: boolean;
  open: () => void;
};

export default function QueueLeaf({ item, bus = false }: {item?: QueueLeafData; bus?: boolean}) {
  if (!item) return null;
  const waiting = Boolean(item.attention || item.count);
  const color = waiting ? tones.waiting : tones.inactive;
  return <button type="button" className="nodrag nopan nowheel" title={item.label} aria-label={item.label}
    onPointerDown={event => event.stopPropagation()}
    onKeyDown={event => event.stopPropagation()}
    onClick={event => { event.stopPropagation(); item.open(); }}
    style={{ position:'absolute', zIndex:4, left:bus ? 1 : 5, bottom:bus ? 15 : 3,
      display:'inline-flex', justifyContent:'center', alignItems:'center', gap:3, minWidth:22, height:20,
      border:0, borderRadius:9, padding:'1px 4px', color, fontSize:10, fontWeight:650, cursor:'pointer',
      background: waiting ? 'rgba(186,164,219,.14)' : 'transparent', opacity: waiting ? 1 : 0.64 }}>
    {item.stale ? '…' : item.attention ? '!' : <svg width="12" height="12" viewBox="0 0 16 16" fill="none"
      stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" aria-hidden="true">
      <path d="M3 4h10M3 8h8M3 12h5" />
    </svg>}
    {!!item.count && !item.stale && <span>{item.count}</span>}
  </button>;
}
