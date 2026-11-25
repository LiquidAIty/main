/**
 * Entity: Magnetic Tasks
 * Relationship: Places individually selectable saved workers at Magnetic and paints their confirmed execution transitions.
 * Entity: Project Knowledge Graph
 * Relationship: Draws observed contribution links and saved Magnetic membership around the current shared graph layout.
 */

import { useEffect, useRef } from 'react';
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

export type GraphActivityPoint = { x: number; y: number };
export type GraphActivityPositions = (ids: readonly string[]) => ReadonlyMap<string, GraphActivityPoint>;
type Worker = { id: string; title: string; diameter: number; task: MagneticTask | undefined };
export type GraphAgentWire = { from: string; to: string; kind: 'membership' | 'contribution' };

export function agentContributionDiameter(subjects: number, thinks: number, works: number, knows: number): number {
  return 22 + Math.round(4 * Math.sqrt(Math.min(25, subjects + 0.5 * thinks + 2 * works + knows)));
}

export default function MagneticGraphActivity({ magnetic, workers, wires, selectedId, getPositions, onMagnetic, onAgent, onWorker }: {
  magnetic?: { id: string; title: string };
  workers: Worker[];
  wires: GraphAgentWire[];
  selectedId: string | null;
  getPositions: GraphActivityPositions;
  onMagnetic: () => void;
  onAgent: (id: string) => void;
  onWorker: (id: string, task: MagneticTask) => void;
}) {
  const layer = useRef<HTMLDivElement>(null);
  const core = useRef<HTMLButtonElement>(null);
  const anchors = useRef(new Map<string, HTMLButtonElement>());
  const avatars = useRef(new Map<string, HTMLButtonElement>());
  const lines = useRef(new Map<string, HTMLDivElement>());
  const inputs = useRef({ magnetic, workers, wires, getPositions });
  inputs.current = { magnetic, workers, wires, getPositions };

  useEffect(() => {
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)');
    const moving = new Map<string, { started: number; ended?: number; point?: GraphActivityPoint }>();
    let timer = 0;
    let frame = 0;
    const paint = (now: number) => {
      const host = layer.current;
      if (!host) return;
      const { magnetic, workers, wires, getPositions } = inputs.current;
      const width = host.clientWidth, height = host.clientHeight;
      const quiet = document.hidden || width === 0 || height === 0;
      const ids = new Set(wires.flatMap(wire => [wire.from, wire.to]));
      if (magnetic) ids.add(magnetic.id);
      const points = quiet ? new Map<string, GraphActivityPoint>() : new Map(getPositions([...ids]));
      const center = magnetic && points.get(magnetic.id);
      if (center) {
        const radius = Math.max(84, workers.length * 9);
        workers.forEach((worker, index) => {
          const angle = -Math.PI / 2 + index * 2 * Math.PI / workers.length;
          points.set(worker.id, { x: center.x + Math.cos(angle) * radius, y: center.y + Math.sin(angle) * radius * 0.9 });
        });
      }
      const visible = (point: GraphActivityPoint | undefined) => point && point.x >= -24
        && point.x <= width + 24 && point.y >= -24 && point.y <= height + 24;
      const place = (button: HTMLButtonElement | null | undefined, point?: GraphActivityPoint, opacity = 1) => {
        if (!button) return;
        button.hidden = !visible(point);
        if (!point || button.hidden) return;
        button.style.transform = `translate3d(${point.x}px, ${point.y}px, 0) translate(-50%, -50%)`;
        button.style.opacity = String(opacity);
      };
      place(core.current, center);
      for (const wire of wires) {
        const line = lines.current.get(JSON.stringify([wire.kind, wire.from, wire.to]));
        if (!line) continue;
        const from = points.get(wire.from), to = points.get(wire.to);
        line.hidden = !visible(from) || !visible(to);
        if (!from || !to || line.hidden) continue;
        const dx = to.x - from.x, dy = to.y - from.y;
        line.style.width = `${Math.hypot(dx, dy)}px`;
        line.style.transform = `translate(${from.x}px, ${from.y}px) rotate(${Math.atan2(dy, dx)}rad)`;
      }
      for (const [index, worker] of workers.entries()) {
        const avatar = avatars.current.get(worker.id);
        let motion = moving.get(worker.id);
        if (worker.task && (!motion || motion.ended !== undefined)) {
          motion = { started: now };
          moving.set(worker.id, motion);
        }
        if (!worker.task && motion && motion.ended === undefined) motion.ended = now;
        const home = points.get(worker.id);
        place(anchors.current.get(worker.id), home, motion ? 0.32 : 1);
        if (!motion || !home || !center || (!visible(center) && !visible(home))) {
          place(avatar);
          if (motion?.ended !== undefined) moving.delete(worker.id);
          continue;
        }
        if (motion.ended !== undefined) {
          const progress = reduced?.matches ? 1 : Math.min(1, (now - motion.ended) / 850);
          const from = motion.point || home;
          place(avatar, progress < 1 ? { x: from.x + (home.x - from.x) * progress,
            y: from.y + (home.y - from.y) * progress } : undefined, 1 - progress);
          if (progress >= 1) moving.delete(worker.id);
          continue;
        }
        const phase = index * 2.39996 + (reduced?.matches ? 0 : (now - motion.started) / 4200);
        const radius = 64 + Math.floor(index / 5) * 12;
        const approach = reduced?.matches ? 1 : Math.min(1, (now - motion.started) / 1200);
        const weight = approach * approach * (3 - 2 * approach);
        motion.point = {
          x: home.x + (center.x + Math.cos(phase) * radius - home.x) * weight,
          y: home.y + (center.y + Math.sin(phase) * radius * 0.69 - home.y) * weight,
        };
        place(avatar, motion.point);
      }
      for (const id of moving.keys()) if (!avatars.current.has(id)) moving.delete(id);
      const animate = !quiet && !reduced?.matches && visible(center) && moving.size > 0;
      timer = window.setTimeout(() => { frame = requestAnimationFrame(paint); }, animate ? 24 : quiet ? 500 : 65);
    };
    frame = requestAnimationFrame(paint);
    return () => { window.clearTimeout(timer); cancelAnimationFrame(frame); };
  }, []);

  return <div className="magnetic-graph-activity" ref={layer}>
    {wires.map(wire => {
      const key = JSON.stringify([wire.kind, wire.from, wire.to]);
      return <div key={key} hidden aria-hidden="true" className="graph-agent-contribution" data-kind={wire.kind}
        data-selected={selectedId === wire.from || selectedId === wire.to}
        ref={element => { if (element) lines.current.set(key, element); else lines.current.delete(key); }} />;
    })}
    {magnetic ? <button type="button" hidden ref={core} className="magnetic-graph-core" title={magnetic.title}
      aria-label={`Inspect ${magnetic.title}`} onClick={onMagnetic}><span>{magnetic.title}</span></button> : null}
    {workers.map(worker => <button type="button" hidden key={worker.id}
      ref={element => { if (element) anchors.current.set(worker.id, element); else anchors.current.delete(worker.id); }}
      className="magnetic-graph-worker magnetic-graph-home" style={{ width: worker.diameter, height: worker.diameter }}
      aria-label={`Inspect ${worker.title}`} aria-pressed={selectedId === worker.id} onClick={() => onAgent(worker.id)}>
      <span>{worker.title}</span>
    </button>)}
    {workers.map(worker => <button type="button" hidden key={worker.id}
      ref={element => { if (element) avatars.current.set(worker.id, element); else avatars.current.delete(worker.id); }}
      className="magnetic-graph-worker" style={{ width: worker.diameter, height: worker.diameter }}
      tabIndex={worker.task ? 0 : -1} aria-hidden={!worker.task || undefined}
      title={worker.task ? `${worker.title} · ${worker.task.title}` : worker.title}
      aria-label={`Open ${worker.title} task activity`}
      onClick={() => { if (worker.task) onWorker(worker.id, worker.task); }} />)}
  </div>;
}
