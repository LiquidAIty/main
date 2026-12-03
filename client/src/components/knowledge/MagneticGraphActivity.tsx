/**
 * Entity: Magnetic Tasks
 * Relationship: Positions the saved workers around Magnetic and opens each worker’s existing Inspector.
 * Entity: Project Knowledge Graph
 * Relationship: Projects stationary workers and the exact published Work of their latest completed turn into the knowledge view.
 */

import { useEffect, useId, useRef } from 'react';
import { ProfessionalGlyph } from '../../features/agentbuilder/core/AgentBuilderRail';
import type { ProfessionalIcon } from '../../features/agentbuilder/rail/railVisibility';
import type { MagneticTask } from '../../features/agentbuilder/tasks/MagneticTasksTab';

export type KnowledgeGraphAgent = {
  cardId: string;
  title: string;
  profile: string;
  hasTaskHistory: boolean;
  icon?: ProfessionalIcon; color?: string; working?: boolean; outputting?: boolean;
};

export type KnowledgeGraphAgents = {
  cards: KnowledgeGraphAgent[];
  magneticCardId: string | null;
  blueWorkers: string[];
  cardTitlesByProfile: Record<string, string>;
};

export type GraphActivityPoint = { x: number; y: number; scale?: number; radius?: number; sceneCore?: boolean };
export type GraphActivityPositions = (ids: readonly string[]) => ReadonlyMap<string, GraphActivityPoint>;
export type GraphLayoutAnchor = { x: number; y: number; radius: number; collisionRadius?: number; curveRadius?: number };
export type GraphActivityHome = { id: string; label: string; anchor: GraphLayoutAnchor };
export type SubjectWorkLink = { key: string; from: string; to: string; cardId: string; author: string; workIds: string[] };
type Worker = { id: string; title: string; diameter: number; task: MagneticTask | undefined; icon?: ProfessionalIcon; color?: string; working?: boolean; outputting?: boolean };
export function magneticWireCurvature(from: GraphActivityPoint, to: GraphActivityPoint, center: GraphLayoutAnchor): number | undefined {
  if (!from || !to) return undefined;
  const dx = to.x - from.x, dy = to.y - from.y;
  const length = Math.hypot(dx, dy);
  if (!length || Math.hypot(from.x - center.x, from.y - center.y) < center.radius
    || Math.hypot(to.x - center.x, to.y - center.y) < center.radius) return undefined;
  const t = ((center.x - from.x) * dx + (center.y - from.y) * dy) / (length * length);
  if (t <= 0 || t >= 1) return undefined;
  const distance = ((center.x - from.x) * dy - (center.y - from.y) * dx) / length;
  const clearance = center.radius - Math.abs(distance);
  if (clearance <= 0) return undefined;
  const side = distance > 0 || (distance === 0 && (dx < 0 || (dx === 0 && dy < 0))) ? -1 : 1;
  return side * Math.min(1.8, clearance / (Math.max(0.1, 2 * t * (1 - t)) * length));
}

export function agentContributionDiameter(thinks: number, knows: number, code: number, works: number, subjects: number): number {
  const mass = (thinks + knows + code + works + subjects) / 2;
  return 22 + Math.round(4 * Math.sqrt(Math.min(25, mass)));
}

const CORE_RADIUS = 44;
export const MAGNETIC_HORIZON_RATIO = 0.46;
export const MAGNETIC_HORIZON_COLOR = '#020308';
const workerRadius = (diameter: number) => diameter * 0.3;
const workerBodyRadius = (diameter: number) => 6 + 2 * Math.min(1, Math.max(0, (diameter - 22) / 20));

export function magneticLayoutAnchors(coreId: string, workers: readonly (Pick<Worker, 'id' | 'diameter'> & { relevance?: number })[]) {
  const anchors = new Map<string, GraphLayoutAnchor>();
  const sector = 2 * Math.PI / workers.length;
  const homes = workers.map((worker, index) => {
    const hash = [...worker.id].reduce((value, character) => Math.imul(value ^ character.charCodeAt(0), 16777619), 2166136261) >>> 0;
    const angle = -1.2 + sector * (index + ((hash % 100) / 100 - 0.5) * 0.78);
    const relevance = Math.min(1, Math.max(0, worker.relevance ?? 0));
    const radius = workerRadius(worker.diameter);
    const distance = CORE_RADIUS + radius + 15 + ((hash >>> 8) % 100) * 0.14 + 23 * (1 - relevance);
    return { id: worker.id, x: Math.cos(angle) * distance, y: Math.sin(angle) * distance, radius };
  });
  let clearanceScale = 1;
  homes.forEach((home, index) => {
    for (const other of homes.slice(0, index)) {
      clearanceScale = Math.max(clearanceScale,
        (home.radius + other.radius + 12) / Math.hypot(home.x - other.x, home.y - other.y));
    }
  });
  anchors.set(coreId, { x: 0, y: 0, radius: CORE_RADIUS, collisionRadius: CORE_RADIUS + 7, curveRadius: CORE_RADIUS * 0.62 });
  for (const home of homes) anchors.set(home.id, { x: home.x * clearanceScale, y: home.y * clearanceScale, radius: home.radius,
    collisionRadius: home.radius + 6 });
  return anchors;
}

export default function MagneticGraphActivity({ magnetic, coordinating = false, workers, workLinks, selectedId, foregroundIds, getPositions, onMagnetic, onAgent, onWorker, onWorkLink }: {
  magnetic?: { id: string; title: string };
  coordinating?: boolean;
  workers: Worker[];
  workLinks: readonly SubjectWorkLink[];
  onWorkLink: (link: SubjectWorkLink) => void;
  selectedId: string | null;
  foregroundIds: ReadonlySet<string> | null;
  getPositions: GraphActivityPositions;
  onMagnetic: () => void;
  onAgent: (id: string) => void;
  onWorker: (id: string, task: MagneticTask) => void;
}) {
  const layer = useRef<HTMLDivElement>(null);
  const core = useRef<HTMLButtonElement>(null);
  const anchors = useRef(new Map<string, HTMLButtonElement>());
  const paths = useRef(new Map<string, SVGPathElement>());
  const arrowId = useId();
  const inputs = useRef({ magnetic, workers, workLinks, foregroundIds, getPositions });
  inputs.current = { magnetic, workers, workLinks, foregroundIds, getPositions };

  useEffect(() => {
    let timer = 0;
    let frame = 0;
    const paint = () => {
      const host = layer.current;
      if (!host) return;
      const { magnetic, workers, workLinks, foregroundIds, getPositions } = inputs.current;
      const width = host.clientWidth, height = host.clientHeight;
      const quiet = document.hidden || width === 0 || height === 0;
      const ids = workers.map(worker => worker.id);
      for (const link of workLinks) ids.push(link.to);
      if (magnetic) ids.push(magnetic.id);
      const points = quiet ? new Map<string, GraphActivityPoint>() : getPositions(ids);
      const center = magnetic && points.get(magnetic.id);
      const visible = (point: GraphActivityPoint | undefined) => point && point.x >= -24
        && point.x <= width + 24 && point.y >= -24 && point.y <= height + 24;
      const place = (button: HTMLButtonElement | null | undefined, point?: GraphActivityPoint, opacity = 1, diameter?: number) => {
        if (!button) return;
        button.hidden = !visible(point);
        if (!point || button.hidden) return;
        button.style.transform = `translate3d(${point.x}px, ${point.y}px, 0) translate(-50%, -50%)`;
        button.style.opacity = String(opacity);
        if (diameter !== undefined) button.style.width = button.style.height = `${diameter}px`;
      };
      const fade = (id: string) => !foregroundIds || foregroundIds.has(id) ? 1 : 0.12;
      const scale = center?.scale;
      place(core.current, center, magnetic ? fade(magnetic.id) : 1, 2 * CORE_RADIUS * (scale ?? 1.6875));
      if (core.current) core.current.dataset.sceneCore = String(center?.sceneCore === true);
      const bodies: { button: HTMLButtonElement; point: GraphActivityPoint; radius: number; name: string }[] = [];
      for (const worker of workers) {
        const point = points.get(worker.id);
        const button = anchors.current.get(worker.id);
        const radius = workerBodyRadius(worker.diameter) * Math.max(2.25, point?.scale ?? 0);
        place(button, point, fade(worker.id), 2 * radius);
        if (point && button && !button.hidden) bodies.push({ button, point, radius, name: worker.title });
      }
      const labels: { x: number; y: number; halfWidth: number }[] = [];
      for (const body of bodies) {
        const { button, point, radius, name } = body;
        const halfWidth = Math.max(radius + 5, name.length * 3.5);
        let best = { distance: radius + 8, overlap: Infinity };
        for (const extra of [0, 14, 28]) for (const sign of [1, -1]) {
          const distance = sign * (radius + 8 + extra);
          const y = point.y + distance - 4;
          const overlap = labels.filter(label => Math.abs(label.x - point.x) < label.halfWidth + halfWidth
            && Math.abs(label.y - y) < 13).length
            + bodies.filter(other => other !== body && Math.abs(other.point.x - point.x) < other.radius + halfWidth
              && Math.abs(other.point.y - y) < other.radius + 6).length
            + (y < 8 || y > height - 8 ? 2 : 0);
          if (overlap < best.overlap) best = { distance, overlap };
        }
        labels.push({ x: point.x, y: point.y + best.distance - 4, halfWidth });
        const bow = Math.sign(best.distance) * 6;
        button.querySelector('path[data-worker-label]')?.setAttribute('d',
          `M ${radius - halfWidth},${radius + best.distance - bow} Q ${radius},${radius + best.distance + bow} ${radius + halfWidth},${radius + best.distance - bow}`);
      }
      for (const link of workLinks) {
        const line = paths.current.get(link.key), from = points.get(link.from), to = points.get(link.to);
        if (!line) continue;
        if (!from || !to || quiet) { line.removeAttribute('d'); continue; }
        const dx = to.x - from.x, dy = to.y - from.y, length = Math.hypot(dx, dy);
        const start = (from.radius ?? 0) + 2, end = (to.radius ?? 0) + 1;
        if (length <= start + end) { line.removeAttribute('d'); continue; }
        const a = { x: from.x + dx * start / length, y: from.y + dy * start / length };
        const b = { x: to.x - dx * end / length, y: to.y - dy * end / length };
        const bend = center && scale ? magneticWireCurvature(a, b, { ...center, radius: CORE_RADIUS * 0.62 * scale }) : undefined;
        const curvature = bend ?? Math.min(0.07, 10 / length);
        line.setAttribute('d', `M ${a.x},${a.y} Q ${(a.x + b.x) / 2 + curvature * (b.y - a.y)},${(a.y + b.y) / 2 - curvature * (b.x - a.x)} ${b.x},${b.y}`);
      }
      timer = window.setTimeout(() => { frame = requestAnimationFrame(paint); }, quiet ? 500 : 65);
    };
    frame = requestAnimationFrame(paint);
    return () => { window.clearTimeout(timer); cancelAnimationFrame(frame); };
  }, []);

  return <div className="magnetic-graph-activity" ref={layer}>
    {workLinks.length > 0 && <svg className="graph-published-work-links">
      <defs><marker id={arrowId} orient="auto" markerUnits="strokeWidth" markerWidth="3.1" markerHeight="1.8" viewBox="0 -0.9 3.1 1.8" refX="3.1" refY="0">
        <path d="M 0,-0.9 L 3.1,0 L 0,0.9 Z" fill="currentColor" />
      </marker></defs>
      {workLinks.map(link => <path key={link.key} ref={el => { if (el) paths.current.set(link.key, el); else paths.current.delete(link.key); }}
        role="button" tabIndex={0} aria-label={`Open ${link.author} Work for this subject`}
        markerEnd={`url(#${arrowId})`} strokeWidth={Math.min(3.3, 1.05 + 0.64 * Math.log2(link.workIds.length))}
        onClick={() => onWorkLink(link)} onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onWorkLink(link); } }} />)}
    </svg>}
    {magnetic ? <button type="button" hidden ref={core} className="magnetic-graph-core"
      data-coordinating={coordinating}
      aria-label={`Inspect ${magnetic.title}`} aria-pressed={selectedId === magnetic.id}
      onClick={onMagnetic}>
      <svg className="magnetic-core-art" viewBox="-100 -100 200 200" aria-hidden="true">
        <defs>
          <radialGradient id={`${arrowId}-halo`}>
            <stop offset={MAGNETIC_HORIZON_RATIO} stopColor="#9d7bff" stopOpacity="0" />
            <stop offset=".54" stopColor="#7750dc" stopOpacity=".17" />
            <stop offset="1" stopColor="#7750dc" stopOpacity="0" />
          </radialGradient>
        </defs>
        <circle r="99" fill={`url(#${arrowId}-halo)`} />
        <circle className="magnetic-core-horizon" r={MAGNETIC_HORIZON_RATIO * 100} fill={MAGNETIC_HORIZON_COLOR} stroke="#bba1ff" strokeOpacity=".3" />
      </svg>
      </button> : null}
    {workers.map((worker, index) => <button type="button" hidden key={worker.id}
      ref={element => { if (element) anchors.current.set(worker.id, element); else anchors.current.delete(worker.id); }}
      className="magnetic-graph-worker magnetic-graph-home" style={{ color: worker.color,
        ...(worker.color && { background: "radial-gradient(circle, currentColor, transparent 68%)" }) }}
      data-working={Boolean(worker.task || worker.working)} data-outputting={worker.outputting || undefined}
      onDoubleClick={() => { if (worker.task) onWorker(worker.id, worker.task); }}
      data-home="magnetic"
      aria-label={`Inspect ${worker.title}`} aria-pressed={selectedId === worker.id} onClick={() => onAgent(worker.id)}>
      {worker.icon && <ProfessionalGlyph icon={worker.icon} size={Math.max(12, worker.diameter / 2)} />}
      <svg className="graph-worker-title" aria-hidden="true">
        <defs><path id={`${arrowId}-worker-${index}`} data-worker-label="" /></defs>
        <text textAnchor="middle"><textPath href={`#${arrowId}-worker-${index}`} startOffset="50%">{worker.title}</textPath></text>
      </svg>
    </button>)}
  </div>;
}
