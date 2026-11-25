/**
 * Entity: Magnetic Tasks
 * Relationship: Defines the spacing of saved worker homes and renders individually selectable agents and their confirmed execution transitions.
 * Entity: Project Knowledge Graph
 * Relationship: Draws observed contribution links and saved Magnetic membership around the current shared graph layout.
 */

import { useEffect, useId, useRef } from 'react';
import type { MagneticTask } from '../../features/agentbuilder/tasks/MagneticTasksTab';

export type KnowledgeGraphAgent = {
  cardId: string;
  title: string;
  profile: string;
  hasTaskHistory: boolean;
};

export type KnowledgeGraphAgents = {
  cards: KnowledgeGraphAgent[];
  magneticCardId: string | null;
  blueWorkers: string[];
  cardTitlesByProfile: Record<string, string>;
};

export type GraphActivityPoint = { x: number; y: number; scale?: number; radius?: number;
  sceneCore?: boolean;
  orbit?: (phase: number, radius: number) => { x: number; y: number } };
export type GraphActivityPositions = (ids: readonly string[]) => ReadonlyMap<string, GraphActivityPoint>;
export type GraphLayoutAnchor = { x: number; y: number; radius: number; collisionRadius?: number; curveRadius?: number };
type Worker = { id: string; title: string; diameter: number; task: MagneticTask | undefined; home?: GraphLayoutAnchor; knowledgeHome?: boolean };
export type GraphAgentWire = { from: string; to: string; kind: 'membership' | 'contribution'; contributionCount?: number };

export function agentContributionStroke(count = 1): number {
  return Math.min(3.3, 1.05 + 0.64 * Math.log2(Math.max(1, count)));
}

const CONTRIBUTION_ARROW_LENGTH = 3.1;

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
export const MAGNETIC_STREAM_STARTS = [0, 2.05, 4.18] as const;
export const MAGNETIC_STREAM_SWEEP = 3.9;
export const MAGNETIC_STREAM_INNER_RADIUS = 0.52;
export const MAGNETIC_STREAM_SPACING = 0.02;
export const MAGNETIC_STREAM_RADIAL_SPAN = 0.36;
const faceOnStreams = MAGNETIC_STREAM_STARTS.map((start, stream) =>
  Array.from({ length: 37 }, (_, step) => {
    const fraction = step / 36;
    const angle = start + fraction * MAGNETIC_STREAM_SWEEP;
    const radius = 100 * (MAGNETIC_STREAM_INNER_RADIUS + stream * MAGNETIC_STREAM_SPACING
      + fraction * MAGNETIC_STREAM_RADIAL_SPAN);
    return `${step ? 'L' : 'M'}${(Math.cos(angle) * radius).toFixed(1)},${(Math.sin(angle) * radius).toFixed(1)}`;
  }).join(' '));
const workerRadius = (diameter: number) => diameter * 0.3;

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

export function magneticKnowledgeHomes(coreId: string, orbits: ReadonlyMap<string, GraphLayoutAnchor>,
  positions: readonly { id: string; x?: number; y?: number; radius?: number }[], wires: readonly GraphAgentWire[],
  previous: ReadonlyMap<string, GraphActivityPoint>) {
  const subjects = new Map(positions.flatMap(({ id, x, y, radius }) =>
    !orbits.has(id) && x !== undefined && y !== undefined && Number.isFinite(x) && Number.isFinite(y)
      ? [[id, { x, y, radius: radius ?? 3 }] as const] : []));
  const homes = new Map<string, GraphActivityPoint>();
  const occupied: { x: number; y: number; radius: number }[] = [...subjects.values()];
  for (const [id, orbit] of orbits) {
    if (id === coreId) occupied.push({ ...orbit, radius: orbit.collisionRadius ?? orbit.radius });
    else occupied.push({ ...(previous.get(id) ?? orbit), radius: orbit.radius });
  }
  const firstAnchor = occupied.length - orbits.size;
  let anchorIndex = firstAnchor;
  for (const [id, orbit] of orbits) {
    const currentIndex = anchorIndex++;
    if (id === coreId) continue;
    const old = previous.get(id);
    const evidence = wires.filter(wire => wire.kind === 'contribution' && wire.from === id && subjects.has(wire.to))
      .sort((a, b) => (b.contributionCount ?? 1) - (a.contributionCount ?? 1) || a.to.localeCompare(b.to)).slice(0, 5);
    if (evidence.reduce((n, wire) => n + (wire.contributionCount ?? 1), 0) < 2) {
      if (old) homes.set(id, old);
      continue;
    }
    let weight = 0, x = 0, y = 0;
    for (const wire of evidence) {
      const subject = subjects.get(wire.to)!;
      const strength = 1 + Math.log2(wire.contributionCount ?? 1);
      weight += strength; x += subject.x * strength; y += subject.y * strength;
    }
    x /= weight; y /= weight;
    const fits = (p: GraphActivityPoint) => occupied.every((other, index) => index === currentIndex
      || Math.hypot(p.x - other.x, p.y - other.y) >= orbit.radius + other.radius + 5);
    const distance = old ? Math.hypot(x - old.x, y - old.y) : Infinity;
    if (old && distance < 29 && fits(old)) { homes.set(id, old); continue; }
    const start = Math.atan2(orbit.y, orbit.x);
    let goal: GraphActivityPoint | undefined;
    for (const reach of [0, 16, 25, 36, 48, 61, 74]) {
      for (let index = 0; index < (reach ? 12 : 1); index++) {
        const angle = start + index * Math.PI / 6;
        const candidate = { x: x + reach * Math.cos(angle), y: y + reach * Math.sin(angle) };
        if (fits(candidate)) { goal = candidate; break; }
      }
      if (goal) break;
    }
    if (goal && old) {
      const delta = Math.hypot(goal.x - old.x, goal.y - old.y);
      if (delta > 20) {
        const step = { x: old.x + (goal.x - old.x) * 20 / delta, y: old.y + (goal.y - old.y) * 20 / delta };
        goal = fits(step) ? step : old;
      }
    }
    const home = goal ?? old;
    if (home) { homes.set(id, home); occupied[currentIndex] = { ...home, radius: orbit.radius }; }
  }
  return homes;
}

export default function MagneticGraphActivity({ magnetic, coordinating = false, workers, wires, selectedId, foregroundIds, getPositions, onMagnetic, onAgent, onWorker }: {
  magnetic?: { id: string; title: string };
  coordinating?: boolean;
  workers: Worker[];
  wires: GraphAgentWire[];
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
  const avatars = useRef(new Map<string, HTMLButtonElement>());
  const lines = useRef(new Map<string, SVGPathElement>());
  const arrowId = useId();
  const inputs = useRef({ magnetic, workers, wires, foregroundIds, getPositions });
  inputs.current = { magnetic, workers, wires, foregroundIds, getPositions };

  useEffect(() => {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const moving = new Map<string, { started: number; ended?: number; orbit?: GraphLayoutAnchor }>();
    let timer = 0;
    let frame = 0;
    const paint = (now: number) => {
      const host = layer.current;
      if (!host) return;
      const { magnetic, workers, wires, foregroundIds, getPositions } = inputs.current;
      const width = host.clientWidth, height = host.clientHeight;
      const quiet = document.hidden || width === 0 || height === 0;
      const ids = new Set(wires.flatMap(wire => [wire.from, wire.to]));
      if (magnetic) ids.add(magnetic.id);
      const points = quiet ? new Map<string, GraphActivityPoint>() : new Map(getPositions([...ids]));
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
      for (const wire of wires) {
        const line = lines.current.get(JSON.stringify([wire.kind, wire.from, wire.to]));
        if (!line) continue;
        const from = points.get(wire.from), to = points.get(wire.to);
        if (quiet || !from || !to) { line.removeAttribute('d'); continue; }
        const dx = to.x - from.x, dy = to.y - from.y;
        const length = Math.hypot(dx, dy);
        const directional = wire.kind === 'contribution';
        const arrowLength = directional ? CONTRIBUTION_ARROW_LENGTH * agentContributionStroke(wire.contributionCount) : 0;
        const start = directional ? (from.radius ?? 7) + 2
          : wire.from === magnetic?.id ? CORE_RADIUS * (scale ?? 1.6875) * 0.56 : 0;
        const end = directional ? (to.radius ?? 7) + 1 : 0;
        if (length <= start + end + arrowLength + 2) { line.removeAttribute('d'); continue; }
        const a = { x: from.x + dx * start / length, y: from.y + dy * start / length };
        const b = { x: to.x - dx * end / length, y: to.y - dy * end / length };
        const detour = directional && center && scale !== undefined
          ? magneticWireCurvature(a, b, { ...center, radius: CORE_RADIUS * 0.62 * scale }) : undefined;
        if (directional) {
          const curvature = detour ?? Math.min(0.07, 10 / length);
          const controlX = (a.x + b.x) / 2 + curvature * (b.y - a.y);
          const controlY = (a.y + b.y) / 2 - curvature * (b.x - a.x);
          const tangentX = b.x - controlX, tangentY = b.y - controlY;
          const inset = arrowLength / Math.hypot(tangentX, tangentY);
          // Finish the stroke at the arrow's base and let the marker reach the node rim.
          const route = inset < 0.95
            ? `Q ${controlX},${controlY} ${b.x - inset * tangentX},${b.y - inset * tangentY}`
            : `L ${b.x - arrowLength * dx / length},${b.y - arrowLength * dy / length}`;
          line.setAttribute('d', `M ${a.x},${a.y} ${route}`);
        } else line.setAttribute('d', `M ${a.x},${a.y} L ${b.x},${b.y}`);
        const emphasis = directional ? line.dataset.selected === 'true' ? 0.82
          : 0.38 : 1;
        line.style.opacity = String(emphasis * Math.min(fade(wire.from), fade(wire.to)));
      }
      for (const [index, worker] of workers.entries()) {
        const avatar = avatars.current.get(worker.id);
        let motion = moving.get(worker.id);
        if (worker.task && (!motion || motion.ended !== undefined)) {
          motion = { started: now, orbit: worker.home };
          moving.set(worker.id, motion);
        }
        if (!worker.task && motion && motion.ended === undefined) motion.ended = now;
        const home = points.get(worker.id);
        const opacity = fade(worker.id);
        const diameter = home?.scale === undefined ? worker.diameter : 2 * workerRadius(worker.diameter) * home.scale;
        const returnProgress = motion?.ended !== undefined ? reduced?.matches ? 1 : Math.min(1, (now - motion.ended) / 850) : null;
        place(anchors.current.get(worker.id), home, (motion ? 0.32 + 0.68 * (returnProgress ?? 0) : 1) * opacity, diameter);
        if (!motion || !home || !center || (!visible(center) && !visible(home))) {
          place(avatar);
          if (motion?.ended !== undefined) moving.delete(worker.id);
          continue;
        }
        if (returnProgress === 1) {
          place(avatar);
          moving.delete(worker.id);
          continue;
        }
        const minimum = CORE_RADIUS + workerRadius(worker.diameter) + 10;
        const radius = motion.orbit ? Math.max(minimum, Math.hypot(motion.orbit.x, motion.orbit.y) - 5) : minimum;
        const startAngle = motion.orbit ? Math.atan2(motion.orbit.y, motion.orbit.x) : index * 2.39996;
        const elapsed = (motion.ended ?? now) - motion.started;
        const phase = startAngle + (reduced?.matches ? 0 : elapsed / (3800 * Math.sqrt(radius / 55)));
        const orbit = center.orbit?.(phase, radius) ?? {
          x: center.x + Math.cos(phase) * radius * (scale ?? 1),
          y: center.y + Math.sin(phase) * radius * (scale ?? 1),
        };
        const approach = reduced?.matches ? 1 : Math.min(1, elapsed / 1200);
        const returning = returnProgress ?? 0;
        const weight = approach * approach * (3 - 2 * approach) * (1 - returning * returning * (3 - 2 * returning));
        place(avatar, {
          x: home.x + (orbit.x - home.x) * weight,
          y: home.y + (orbit.y - home.y) * weight,
        }, (1 - returning) * opacity, diameter);
      }
      for (const id of moving.keys()) if (!avatars.current.has(id)) moving.delete(id);
      const animate = !quiet && !reduced?.matches && visible(center) && moving.size > 0;
      timer = window.setTimeout(() => { frame = requestAnimationFrame(paint); }, animate ? 24 : quiet ? 500 : 65);
    };
    frame = requestAnimationFrame(paint);
    return () => { window.clearTimeout(timer); cancelAnimationFrame(frame); };
  }, []);

  return <div className="magnetic-graph-activity" ref={layer}>
    <svg className="graph-agent-wires" aria-hidden="true">
      <defs><marker id={arrowId} markerUnits="strokeWidth" markerWidth={CONTRIBUTION_ARROW_LENGTH} markerHeight="1.8"
        viewBox={`0 -0.9 ${CONTRIBUTION_ARROW_LENGTH} 1.8`} refX="0" refY="0" orient="auto">
        <path className="graph-agent-arrow" d={`M 0,-0.9 L ${CONTRIBUTION_ARROW_LENGTH},0 L 0,0.9 Z`} />
      </marker></defs>
      {wires.filter(wire => wire.kind === 'contribution' || selectedId === wire.from || selectedId === wire.to).map(wire => {
        const key = JSON.stringify([wire.kind, wire.from, wire.to]);
        return <path key={key} className="graph-agent-contribution" data-kind={wire.kind}
          data-contributions={wire.contributionCount}
          strokeWidth={wire.kind === 'contribution' ? agentContributionStroke(wire.contributionCount) : undefined}
          markerEnd={wire.kind === 'contribution' ? `url(#${arrowId})` : undefined}
          data-selected={selectedId === wire.from || selectedId === wire.to}
          ref={element => { if (element) lines.current.set(key, element); else lines.current.delete(key); }} />;
      })}
    </svg>
    {magnetic ? <button type="button" hidden ref={core} className="magnetic-graph-core"
      data-coordinating={coordinating}
      aria-label={`Inspect ${magnetic.title}`} aria-pressed={selectedId === magnetic.id}
      onClick={onMagnetic}>
      <svg className="magnetic-core-art" viewBox="-100 -100 200 200" aria-hidden="true">
        <defs>
          <radialGradient id={`${arrowId}-halo`}>
            <stop stopColor="#9d7bff" stopOpacity=".3" />
            <stop offset=".54" stopColor="#7750dc" stopOpacity=".17" />
            <stop offset="1" stopColor="#7750dc" stopOpacity="0" />
          </radialGradient>
          <linearGradient id={`${arrowId}-disk`} gradientUnits="userSpaceOnUse" x1="-98" x2="98" y1="35" y2="-35">
            <stop stopColor="#7652d0" stopOpacity="0" />
            <stop offset=".23" stopColor="#8965ea" stopOpacity=".72" />
            <stop offset=".59" stopColor="#d8c2ff" />
            <stop offset=".83" stopColor="#9471ec" stopOpacity=".72" />
            <stop offset="1" stopColor="#7652d0" stopOpacity="0" />
          </linearGradient>
          <mask id={`${arrowId}-horizon`}>
            <rect x="-100" y="-100" width="200" height="200" fill="white" />
            <circle r={MAGNETIC_HORIZON_RATIO * 100} fill="black" />
          </mask>
        </defs>
        <circle r="99" fill={`url(#${arrowId}-halo)`} />
        <circle r={MAGNETIC_HORIZON_RATIO * 100} fill={MAGNETIC_HORIZON_COLOR} stroke="#bba1ff" strokeOpacity=".3" />
        <g className="magnetic-accretion" fill="none" mask={`url(#${arrowId}-horizon)`}
          stroke={`url(#${arrowId}-disk)`} strokeLinecap="round">
          <circle r="53" strokeWidth="13" opacity=".24" />
          <circle r="54" strokeWidth="4" opacity=".54" />
          {faceOnStreams.map((path, index) => <g key={path}>
            <path d={path} strokeWidth={index === 0 ? 12 : 8} opacity=".22" />
            <path d={path} strokeWidth={index === 0 ? 3.2 : 1.8} opacity={index === 0 ? '.84' : '.55'} />
          </g>)}
        </g>
      </svg>
      </button> : null}
    {workers.map(worker => <button type="button" hidden key={worker.id}
      ref={element => { if (element) anchors.current.set(worker.id, element); else anchors.current.delete(worker.id); }}
      className="magnetic-graph-worker magnetic-graph-home" style={{ width: worker.diameter, height: worker.diameter }}
      data-home={worker.knowledgeHome ? 'knowledge' : 'magnetic'}
      aria-label={`Inspect ${worker.title}`} aria-pressed={selectedId === worker.id} onClick={() => onAgent(worker.id)}>
      <span>{worker.title}</span>
    </button>)}
    {workers.map(worker => <button type="button" hidden key={worker.id}
      ref={element => { if (element) avatars.current.set(worker.id, element); else avatars.current.delete(worker.id); }}
      className="magnetic-graph-worker" style={{ width: worker.diameter, height: worker.diameter }}
      data-working={Boolean(worker.task)}
      tabIndex={worker.task ? 0 : -1} aria-hidden={!worker.task || undefined}
      title={worker.task ? `${worker.title} · ${worker.task.title}` : worker.title}
      aria-label={`Open ${worker.title} task activity`}
      onClick={() => { if (worker.task) onWorker(worker.id, worker.task); }} />)}
  </div>;
}
