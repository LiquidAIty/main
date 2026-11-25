/**
 * Entity: Project Knowledge Graph
 * Relationship: Renders the message-ticked Knowledge Range newest at the top with two independently accessible handles.
 */

import type { ReactNode } from 'react';
import type { KnowledgeTick } from './knowledgeRange';

type Props = {
  ticks: KnowledgeTick[];
  start: number;
  end: number;
  onChange: (start: number, end: number) => void;
  unlinked: { thinks: number; knows: number };
};

export default function KnowledgeRangeSlider({ ticks, start, end, onChange, unlinked }: Props) {
  if (!ticks.length) return null;
  const max = ticks.length;
  const top = (index: number) => (max - index) * 100 / max;
  const describe = (index: number) => index === max ? 'Latest acquisition' : new Date(ticks[index].time).toLocaleString();
  const stride = Math.max(1, Math.ceil(ticks.length / 180));
  const marks: ReactNode[] = [];
  for (let index = 0; index < ticks.length; index += stride) {
    const group = ticks.slice(index, index + stride);
    const thinks = group.reduce((total, tick) => total + tick.thinks, 0);
    const knows = group.reduce((total, tick) => total + tick.knows, 0);
    const color = thinks && knows ? 'both' : thinks ? 'think' : knows ? 'know' : 'ordinary';
    marks.push(<i key={ticks[index].id} data-activity={color} className={thinks + knows > 1 ? 'active-tick' : undefined}
      style={{ top: `${top(index)}%` }}
      title={`${describe(index)}${group.length > 1 ? ` · ${group.length} messages` : ''}${thinks || knows ? ` · ${thinks} Think / ${knows} Know` : ''}`} />);
  }
  return <div className="knowledge-range" role="group" aria-label="Knowledge Range"
    title={`${ticks.length} loaded messages. Cyan Think, amber Know. ${unlinked.thinks} Think and ${unlinked.knows} Know saves lack a message association.`}>
    <div className="knowledge-range-track">
      <span className="knowledge-range-band" style={{ top: `${top(end)}%`, bottom: `${100 - top(start)}%` }} />
      <div className="knowledge-range-ticks" aria-hidden="true">{marks}</div>
      <input type="range" min={0} max={max} value={start} aria-label="Knowledge range start" aria-orientation="vertical" aria-valuetext={describe(start)}
        onChange={event => onChange(Math.min(max - 1, end, Number(event.target.value)), end)} />
      <input type="range" min={0} max={max} value={end} aria-label="Knowledge range end" aria-orientation="vertical" aria-valuetext={describe(end)}
        onChange={event => onChange(start, Math.max(start, Number(event.target.value)))} />
    </div>
  </div>;
}
