/**
 * Entity: Magnetic Tasks
 * Relationship: Positions the saved workers around Magnetic and opens each worker’s existing Inspector.
 * Entity: Project Knowledge Graph
 * Relationship: Projects worker bodies, saved glyphs or curved names, and verified last-turn contribution arrows independently of knowledge physics.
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
  executingSessions?: readonly string[]; runtimeKnown?: boolean;
};

export type KnowledgeGraphAgents = {
  cards: KnowledgeGraphAgent[];
  magneticCardId: string | null;
  blueWorkers: string[];
  cardTitlesByProfile: Record<string, string>;
};

export type GraphActivityPoint = { x: number; y: number; scale?: number; radius?: number; sceneCore?: boolean };
export type GraphActivityPositions = (ids: readonly string[], angles?: ReadonlyMap<string, number>) => ReadonlyMap<string, GraphActivityPoint>;
export type GraphLayoutAnchor = { x: number; y: number; radius: number; collisionRadius?: number; curveRadius?: number };
export type GraphActivityHome = { id: string; label: string; anchor: GraphLayoutAnchor };
type Worker = { id: string; title: string; diameter: number; task: MagneticTask | undefined; icon?: ProfessionalIcon; color?: string; working?: boolean; outputting?: boolean; executing?: boolean };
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
const workerBodyRadius = (diameter: number) => 8.25 + 2.5 * Math.min(1, Math.max(0, (diameter - 22) / 20));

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

export default function MagneticGraphActivity({ magnetic, coordinating = false, workers, arrows, onSubject, selectedId, foregroundIds, getPositions, onMagnetic, onAgent, onWorker }: {
  magnetic?: { id: string; title: string };
  coordinating?: boolean;
  workers: Worker[];
  arrows: readonly { from: string; to: string; label: string }[];
  onSubject: (id: string) => void;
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
  const arrowId = useId();
  const paths = useRef(new Map<string, SVGPathElement>());
  const inputs = useRef({ magnetic, workers, arrows, foregroundIds, getPositions });
  inputs.current = { magnetic, workers, arrows, foregroundIds, getPositions };

  useEffect(() => {
    let timer = 0;
    let frame = 0;
    const orbitStarts = new Map<string, number>();
    const paint = () => {
      const host = layer.current;
      if (!host) return;
      const { magnetic, workers, arrows, foregroundIds, getPositions } = inputs.current;
      const width = host.clientWidth, height = host.clientHeight;
      const quiet = document.hidden || width === 0 || height === 0;
      const ids = workers.map(worker => worker.id);
      const angles = new Map<string, number>();
      const now = performance.now();
      for (const worker of workers) {
        if (!worker.executing) { orbitStarts.delete(worker.id); continue; }
        const start = orbitStarts.get(worker.id) ?? now;
        orbitStarts.set(worker.id, start);
        angles.set(worker.id, (now - start) * Math.PI * 2 / 60000);
      }
      for (const arrow of arrows) ids.push(arrow.to);
      if (magnetic) ids.push(magnetic.id);
      const points = quiet ? new Map<string, GraphActivityPoint>() : getPositions(ids, angles);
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
        const labelPath = button.querySelector('path[data-worker-label]');
        if (!labelPath) continue;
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
        labelPath.setAttribute('d',
          `M ${radius - halfWidth},${radius + best.distance - bow} Q ${radius},${radius + best.distance + bow} ${radius + halfWidth},${radius + best.distance - bow}`);
      }
      for (const arrow of arrows) {
        const path = paths.current.get(JSON.stringify([arrow.from, arrow.to]));
        const a = points.get(arrow.from), b = points.get(arrow.to);
        if (!path) continue;
        if (!a || !b) { path.removeAttribute('d'); continue; }
        const dx = b.x - a.x, dy = b.y - a.y, distance = Math.hypot(dx, dy);
        const start = bodies.find(body => body.point === a)?.radius ?? a.radius ?? 0;
        const end = (b.radius ?? 0) + 2;
        if (distance <= start + end) { path.removeAttribute('d'); continue; }
        const bend = center && magneticWireCurvature(a, b, { ...center, radius: CORE_RADIUS * 0.62 * (scale ?? 1) });
        const curve = bend ?? Math.min(0.07, 10 / distance);
        path.setAttribute('d', `M ${a.x + dx * start / distance},${a.y + dy * start / distance} Q ${(a.x+b.x)/2+curve*dy},${(a.y+b.y)/2-curve*dx} ${b.x-dx*end/distance},${b.y-dy*end/distance}`);
      }
      timer = window.setTimeout(() => { frame = requestAnimationFrame(paint); }, quiet ? 500 : 65);
    };
    frame = requestAnimationFrame(paint);
    return () => { window.clearTimeout(timer); cancelAnimationFrame(frame); };
  }, []);

  return <div className="magnetic-graph-activity" ref={layer}>
    {arrows.length > 0 && <svg className="graph-turn-contributions">
      <defs><marker id={arrowId} orient="auto" markerWidth="4" markerHeight="4" refX="4" refY="2">
        <path d="M0 0 L4 2 L0 4 Z" fill="currentColor" /></marker></defs>
      {arrows.map(arrow => {
        const key = JSON.stringify([arrow.from, arrow.to]);
        return <path key={key} ref={el => { if (el) paths.current.set(key, el); else paths.current.delete(key); }}
          markerEnd={`url(#${arrowId})`} role="button" tabIndex={0} aria-label={arrow.label} onClick={() => onSubject(arrow.to)}
          onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSubject(arrow.to); } }} />;
      })}</svg>}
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
      className="magnetic-graph-worker magnetic-graph-home" style={{ color: worker.color ?? '#8bd9ea' }}
      data-working={Boolean(worker.task || worker.working)} data-orbiting={Boolean(worker.executing)} data-outputting={worker.outputting || undefined}
      onDoubleClick={() => { if (worker.task) onWorker(worker.id, worker.task); }}
      data-home="magnetic"
      title={worker.title} aria-label={`Inspect ${worker.title}`} aria-pressed={selectedId === worker.id} onClick={() => onAgent(worker.id)}>
      {worker.icon ? <ProfessionalGlyph icon={worker.icon} size={Math.round(workerBodyRadius(worker.diameter) * 2.45)} active /> : (
        <svg className="graph-worker-title" aria-hidden="true">
        <defs><path id={`${arrowId}-worker-${index}`} data-worker-label="" /></defs>
        <text textAnchor="middle"><textPath href={`#${arrowId}-worker-${index}`} startOffset="50%">{worker.title}</textPath></text>
        </svg>
      )}
    </button>)}
  </div>;
}
