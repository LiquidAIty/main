/**
 * Entity: Magnetic Tasks
 * Relationship: Assigns compact spiral homes and inclined elliptical paths around Magnetic, and opens each saved worker’s Inspector.
 * Entity: Project Knowledge Graph
 * Relationship: Projects planet artwork, curved captions and temporary coordination and evidence overlays independently of knowledge physics.
 */

import { useEffect, useId, useRef } from 'react';
import { ProfessionalGlyph } from '../../features/agentbuilder/core/AgentBuilderRail';
import type { ProfessionalIcon } from '../../features/agentbuilder/rail/railVisibility';
import type { MagneticTask } from '../../features/agentbuilder/tasks/MagneticTasksTab';
import worldsUrl from './celestial-worlds.png?url';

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

export type GraphActivityPoint = {
  x: number; y: number; scale?: number; radius?: number; sceneCore?: boolean;
  caption?: { path: string; visible: boolean; text: string };
};
export type GraphActivityPositions = (ids: readonly string[], angles?: ReadonlyMap<string, number>) => ReadonlyMap<string, GraphActivityPoint>;
export type GraphLayoutAnchor = { x: number; y: number; z?: number; radius: number; collisionRadius?: number; curveRadius?: number;
  planetRadius?: number; eccentricity?: number };
export type GraphActivityHome = { id: string; label: string; anchor: GraphLayoutAnchor };
type Worker = { id: string; cardId?: string; profile?: string; title: string; diameter: number; task: MagneticTask | undefined; icon?: ProfessionalIcon; color?: string; working?: boolean; outputting?: boolean; executing?: boolean };

function planetPosition(worker: Worker): string {
  if (worker.cardId === 'card_assist_gjt2ed') return '50% 0%';
  const positions: Record<string, string> = {
    builder: '0% 100%', thinkgraph: '100% 100%', knowgraph: '100% 50%',
    'signal-analyst': '50% 0%', worldview: '100% 0%', bear: '100% 50%',
    'quant-analyst': '50% 50%', trading: '50% 50%', 'agent-xvhztm': '0% 50%',
  };
  const hash = [...(worker.cardId || worker.id)].reduce((value, character) => Math.imul(value ^ character.charCodeAt(0), 16777619), 2166136261) >>> 0;
  return positions[worker.profile || ''] || ['50% 0%', '100% 0%', '100% 50%'][hash % 3];
}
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
export const horizonRadius = CORE_RADIUS * MAGNETIC_HORIZON_RATIO;
const magneticHeight = horizonRadius * 1.15;
const workerRadius = (diameter: number) => diameter * 0.3;
const workerBodyRadius = (diameter: number) => 8.75 + 1.25 * Math.min(1, Math.max(0, (diameter - 22) / 20));
export const planetPixels = (radius: number, scale: number) => radius * Math.max(2.25, scale);

type LabelBox = { left: number; right: number; top: number; bottom: number };

// The label canvas and the clickable SVG planets share one screen-space collision list.
export function fitPlanetCaption(point: GraphActivityPoint, radius: number, name: string,
  measure: (text: string) => number, width: number, height: number, reserved: LabelBox[], preferAbove = false) {
  const chars = Array.from(name);
  const limit = Math.min(120, width - 12);
  let text = name;
  while (chars.length > 1 && measure(text) > limit) {
    chars.pop();
    text = chars.join('') + '…';
  }
  const half = measure(text) / 2 + 5;
  // Clip the collision footprint at the viewport. The arc stays in the planet's local coordinates.
  const left = Math.max(0, point.x - half), right = Math.min(width, point.x + half);
  const clear = (y: number) => y >= 10 && y <= height - 10 && right > left
    && !reserved.some(box => left < box.right && right > box.left && y - 10 < box.bottom && y + 10 > box.top);
  const below = point.y + radius + 12, above = point.y - radius - 12;
  const first = preferAbove ? above : below;
  const alternate = preferAbove ? below : above;
  const y = clear(first) || !clear(alternate) ? first : alternate;
  const visible = clear(y);
  if (visible) reserved.push({ left, right, top: y - 10, bottom: y + 10 });
  const cx = radius, cy = radius + y - point.y + 4;
  const bow = y > point.y ? 7 : -7;
  return { text, visible, path: `M ${cx - half},${cy - bow} Q ${cx},${cy + bow} ${cx + half},${cy - bow}` };
}

// Periapsis is the saved slot. Its inclined radius and a horizontal tangent
// span the orbital plane. Magnetic is the focus, not the ellipse's midpoint.
export function orbitalPosition(home: GraphLayoutAnchor, anomaly: number) {
  const { x, y, z = magneticHeight, eccentricity: e = 0 } = home;
  const dz = z - magneticHeight;
  const radial = (Math.cos(anomaly) - e) / (1 - e);
  const transverse = Math.sqrt(1 - e * e) * Math.sin(anomaly) / (1 - e)
    * Math.hypot(x, y, dz) / Math.hypot(x, y);
  return { x: x * radial - y * transverse, y: y * radial + x * transverse, z: magneticHeight + dz * radial };
}

export function magneticLayoutAnchors(coreId: string, workers: readonly (Pick<Worker, 'id' | 'diameter'> & { relevance?: number })[]) {
  const anchors = new Map<string, GraphLayoutAnchor>();
  // Reserve the same largest marble and caption even when contribution counts change.
  // One turn clears two neighbouring diameters and one caption line at minimum scale.
  const body = workerBodyRadius(42);
  const pitch = 4 * body + 16 / 2.25;
  const inner = CORE_RADIUS + workerRadius(42) + 1;
  const radialSpan = pitch * 1.25 * Math.sqrt(Math.max(0, workers.length - 1) / 6);
  const homes = workers.map((worker, index) => {
    // Same increasing polar angle and screen-Y convention as the knowledge spiral.
    const slot = workers.length === 1 ? 0.5 : index / (workers.length - 1);
    const angle = Math.PI * (1 / 3 + 2.16 * slot ** 1.1);
    const relevance = Math.min(1, Math.max(0, worker.relevance ?? 0));
    const radius = workerRadius(worker.diameter);
    const distance = inner + radialSpan * slot - 23 * relevance;
    // Clear the largest planet, even when its contribution count changes.
    const lower = Math.max(magneticHeight - horizonRadius, body + 1);
    const z = lower + slot * (magneticHeight + horizonRadius - lower);
    return { id: worker.id, x: Math.cos(angle) * distance, y: Math.sin(angle) * distance, z, radius,
      eccentricity: 0.1 + 0.08 * slot,
      planetRadius: workerBodyRadius(worker.diameter) };
  });
  let clearanceScale = 1;
  homes.forEach((home, index) => {
    for (const other of homes.slice(0, index)) {
      clearanceScale = Math.max(clearanceScale,
        (2 * body + 12) / Math.hypot(home.x - other.x, home.y - other.y));
    }
  });
  anchors.set(coreId, { x: 0, y: 0, z: magneticHeight, radius: CORE_RADIUS, collisionRadius: CORE_RADIUS + 7, curveRadius: CORE_RADIUS * 0.62 });
  for (const home of homes) anchors.set(home.id, { x: home.x * clearanceScale, y: home.y * clearanceScale, z: home.z, radius: home.radius,
    collisionRadius: home.radius + 6, planetRadius: home.planetRadius, eccentricity: home.eccentricity });
  return anchors;
}

export default function MagneticGraphActivity({ magnetic, coordinating = false, workers, arrows, onSubject, selectedId, foregroundIds, getPositions, onMagnetic, onAgent, onWorker }: {
  magnetic?: { id: string; title: string };
  coordinating?: boolean;
  workers: Worker[];
  arrows: readonly { from: string; to: string; label: string; kind: 'roster' | 'coordination' | 'contribution' | 'consumption' }[];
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
  const inputs = useRef({ magnetic, coordinating, workers, arrows, foregroundIds, getPositions });
  inputs.current = { magnetic, coordinating, workers, arrows, foregroundIds, getPositions };

  useEffect(() => {
    let timer = 0;
    let frame = 0;
    const orbitStarts = new Map<string, number>();
    const returning = new Map<string, number>();
    const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const paint = () => {
      const host = layer.current;
      if (!host) return;
      const { magnetic, coordinating, workers, arrows, foregroundIds, getPositions } = inputs.current;
      const width = host.clientWidth, height = host.clientHeight;
      const quiet = document.hidden || width === 0 || height === 0;
      const ids = workers.map(worker => worker.id);
      const angles = new Map<string, number>();
      const now = performance.now();
      if (coordinating && magnetic) angles.set(magnetic.id, reducedMotion?.matches ? 0 : now / 9000);
      for (const worker of workers) {
        if (worker.executing && !reducedMotion?.matches) {
          const start = orbitStarts.get(worker.id) ?? now;
          orbitStarts.set(worker.id, start);
          const anomaly = 0.24 * Math.sin((now - start) / 7000);
          angles.set(worker.id, anomaly);
          returning.set(worker.id, anomaly);
        } else {
          orbitStarts.delete(worker.id);
          const offset = (returning.get(worker.id) ?? 0) * 0.62;
          if (Math.abs(offset) < 0.0002 || reducedMotion?.matches) returning.delete(worker.id);
          else { angles.set(worker.id, offset); returning.set(worker.id, offset); }
        }
      }
      for (const arrow of arrows) ids.push(arrow.from, arrow.to);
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
      for (const worker of workers) {
        const point = points.get(worker.id);
        const button = anchors.current.get(worker.id);
        const radius = point?.radius ?? planetPixels(workerBodyRadius(worker.diameter), point?.scale ?? 0);
        place(button, point, fade(worker.id), 2 * radius);
        if (point?.caption && button && !button.hidden) {
          button.dataset.caption = String(point.caption.visible);
          button.querySelector('path[data-worker-label]')?.setAttribute('d', point.caption.path);
          const text = button.querySelector('textPath');
          if (text && text.textContent !== point.caption.text) text.textContent = point.caption.text;
        }
      }
      for (const arrow of arrows) {
        const path = paths.current.get(JSON.stringify([arrow.from, arrow.to]));
        const a = points.get(arrow.from), b = points.get(arrow.to);
        if (!path) continue;
        if (!a || !b) { path.removeAttribute('d'); continue; }
        const dx = b.x - a.x, dy = b.y - a.y, distance = Math.hypot(dx, dy);
        const start = a.sceneCore ? (a.radius ?? 0) * MAGNETIC_HORIZON_RATIO : a.radius ?? 0;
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
        const subject = arrow.kind === 'consumption' ? arrow.from : arrow.to;
        return <path key={key} data-relationship={arrow.kind} ref={el => { if (el) paths.current.set(key, el); else paths.current.delete(key); }}
          markerEnd={arrow.kind === 'roster' ? undefined : `url(#${arrowId})`} role="button" tabIndex={0} aria-label={arrow.label} onClick={() => onSubject(subject)}
          onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); onSubject(subject); } }} />;
      })}</svg>}
    {magnetic ? <button type="button" hidden ref={core} className="magnetic-graph-core"
      data-coordinating={coordinating}
      aria-label={`Inspect ${magnetic.title}`} aria-pressed={selectedId === magnetic.id}
      onClick={onMagnetic}>
      <svg className="magnetic-core-art" viewBox="-100 -100 200 200" aria-hidden="true">
        <circle className="magnetic-core-horizon" r={MAGNETIC_HORIZON_RATIO * 100} fill={MAGNETIC_HORIZON_COLOR} stroke="#bba1ff" strokeOpacity=".3" />
      </svg>
      </button> : null}
    {workers.map((worker, index) => <button type="button" hidden key={worker.id}
      ref={element => { if (element) anchors.current.set(worker.id, element); else anchors.current.delete(worker.id); }}
      className="magnetic-graph-worker magnetic-graph-home" style={{ color: worker.color }}
      data-working={Boolean(worker.task || worker.working)} data-orbiting={Boolean(worker.executing)} data-outputting={worker.outputting || undefined}
      onDoubleClick={() => { if (worker.task) onWorker(worker.id, worker.task); }}
      data-home="magnetic"
      aria-label={`Inspect ${worker.title}`} aria-pressed={selectedId === worker.id} onClick={() => onAgent(worker.id)}>
      <span className="graph-worker-planet" aria-hidden="true" style={{ backgroundImage: `url("${worldsUrl}")`, backgroundPosition: planetPosition(worker) }} />
      {worker.icon && <span className="graph-worker-glyph"><ProfessionalGlyph icon={worker.icon} size={Math.max(12, worker.diameter / 2)} /></span>}
      <svg className="graph-worker-title" aria-hidden="true">
        <defs><path id={`${arrowId}-worker-${index}`} data-worker-label="" /></defs>
        <text textAnchor="middle"><textPath href={`#${arrowId}-worker-${index}`} startOffset="50%">{worker.title}</textPath></text>
      </svg>
    </button>)}
  </div>;
}
