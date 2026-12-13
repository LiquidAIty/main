/**
 * Entity: Project Knowledge Graph
 * Relationship: Positions chronological knowledge around the black hole with Jev-weighted relationships and independent execution coordinates.
 */

import { forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';
import type { GraphLayoutAnchor } from './MagneticGraphActivity';

type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string;
  layout_anchor?: GraphLayoutAnchor };
export type GraphDepthLink = GraphProjectionEdge & {
  layout_bend?: number; directional_arrow_length?: number; directional_arrow_rel_pos?: number;
};
export type GraphDepthScene = { nodes: DepthNode[]; links: GraphDepthLink[];
  repel?: number; velocityLimit?: number; sharedPlane?: boolean; spiral?: boolean; knowledgeDepth?: ReadonlyMap<string, number> };
export type SpatialPosition = { x: number; y: number; z: number };
export type SpatialNode = DepthNode & SpatialPosition & { radius: number;
  vx?: number; vy?: number; vz?: number; fx?: number; fy?: number; fz?: number };
export type KnowledgeFunnelTarget = SpatialPosition & { minimumRadius: number; isolated: boolean };

const FULL_TURN = Math.PI * 2;
// Clear only the black hole itself; knowledge can occupy the surrounding spiral.
export const KNOWLEDGE_INNER_RADIUS = 24;
const VELOCITY_DECAY = 0.38;

function isKnowledgeNode(node: DepthNode): boolean {
  return !node.layout_anchor && node.authority !== 'agentgraph' && !node.properties?.savedCardId;
}

function isKnowledgeLink(edge: GraphDepthLink): boolean {
  return edge.layer !== 'agentgraph' && edge.properties?.providerSemanticLayer !== 'agentgraph';
}

type Neighbour = { id: string; strength: number; distance: number };
type Branch = { id: string; distance: number; children: Branch[]; span: number };

function stableFraction(id: string): number {
  let hash = 2166136261;
  for (let i = 0; i < id.length; i++) hash = Math.imul(hash ^ id.charCodeAt(i), 16777619);
  return (hash >>> 0) / 0xffffffff;
}

export function knowledgeFunnelTargets(scene: GraphDepthScene): ReadonlyMap<string, KnowledgeFunnelTarget> {
  if (!scene.knowledgeDepth) return new Map();
  const knowledge = scene.nodes.filter(isKnowledgeNode);
  const depth = scene.knowledgeDepth;
  const oldest = Math.min(-1, ...knowledge.map(node => depth.get(node.id) ?? 0));
  const newest = Math.max(oldest, ...knowledge.map(node => depth.get(node.id) ?? oldest));
  const nodes = new Map(knowledge.map(node => [node.id, node]));
  const adjacency = new Map(knowledge.map(node => [node.id, new Map<string, Neighbour>()]));
  for (const edge of scene.links) {
    const source = adjacency.get(edge.source), target = adjacency.get(edge.target);
    if (!source || !target || edge.source === edge.target || !isKnowledgeLink(edge)) continue;
    const strength = edge.relationship_strength ?? edge.spring_strength ?? 1;
    const distance = edge.rest_length ?? 20;
    if (strength <= (source.get(edge.target)?.strength ?? -1)) continue;
    source.set(edge.target, { id: edge.target, strength, distance });
    target.set(edge.source, { id: edge.source, strength, distance });
  }
  const roots = knowledge.map(node => ({
    id: node.id, weight: [...adjacency.get(node.id)!.values()].reduce((sum, next) => sum + next.strength, 0),
  })).sort((a, b) => b.weight - a.weight || a.id.localeCompare(b.id));
  const preferredDistances = [...adjacency].flatMap(([id, neighbours]) =>
    [...neighbours.values()].filter(neighbour => id < neighbour.id).map(neighbour => neighbour.distance));
  preferredDistances.sort((a, b) => a - b);
  const hubOffset = preferredDistances[Math.floor(preferredDistances.length / 2)] ?? 0;

  // Shared hubs seed the surface at local maxima of actual Jev strength.
  // Assign each remaining Entity by its shortest path of preferred distances.
  // This is a starting layout only. Every real edge still participates in D3.
  const priority = new Map(roots.map(({ id }, index) => [id, index]));
  const hubs = roots.filter(({ id }) =>
    [...adjacency.get(id)!.keys()].every(neighbour => priority.get(neighbour)! > priority.get(id)!));
  const branches = new Map(knowledge.map(node => [
    node.id, { id: node.id, distance: Infinity, children: [], span: 1 } as Branch,
  ]));
  const previous = new Map<string, string>();
  const home = new Map<string, string>();
  const pending = hubs.map(({ id }) => {
    const branch = branches.get(id)!;
    branch.distance = 0;
    home.set(id, id);
    return { branch, distance: 0 };
  });
  const settled: Branch[] = [];
  while (pending.length) {
    pending.sort((a, b) => b.distance - a.distance || priority.get(b.branch.id)! - priority.get(a.branch.id)!);
    const { branch, distance } = pending.pop()!;
    if (branch.distance !== distance) continue;
    settled.push(branch);
    for (const neighbour of adjacency.get(branch.id)!.values()) {
      const child = branches.get(neighbour.id)!;
      const next = branch.distance + neighbour.distance;
      if (next >= child.distance) continue;
      child.distance = next;
      previous.set(child.id, branch.id);
      home.set(child.id, home.get(branch.id)!);
      pending.push({ branch: child, distance: next });
    }
  }

  const reach = new Map<string, number>();
  for (const branch of settled.reverse()) {
    const bodySpan = Math.max(1, (nodes.get(branch.id)?.radius ?? 2.5) / 4);
    branch.span = bodySpan + branch.children.reduce((sum, child) => sum + child.span, 0);
    const hub = home.get(branch.id)!;
    reach.set(hub, Math.max(reach.get(hub) ?? 0, branch.distance));
    const parent = previous.get(branch.id);
    if (parent) branches.get(parent)!.children.push(branch);
  }

  // Place strongly related hub neighbourhoods next to one another on the arc.
  const between = new Map(hubs.map(({ id }) => [id, new Map<string, number>()]));
  for (const [id, neighbours] of adjacency) {
    const left = home.get(id)!;
    for (const neighbour of neighbours.values()) {
      const right = home.get(neighbour.id)!;
      if (left === right) continue;
      const weights = between.get(left)!;
      weights.set(right, (weights.get(right) ?? 0) + neighbour.strength);
    }
  }
  const remaining = new Set(hubs.map(({ id }) => id));
  const forest: { branch: Branch; reach: number }[] = [];
  for (const { id } of hubs) {
    if (!remaining.has(id)) continue;
    let next: string | undefined = id;
    while (next !== undefined) {
      remaining.delete(next);
      forest.push({ branch: branches.get(next)!, reach: reach.get(next) ?? 0 });
      next = [...between.get(next)!.entries()].filter(([id]) => remaining.has(id))
        .sort(([a, x], [b, y]) => y - x || priority.get(a)! - priority.get(b)!)[0]?.[0];
    }
  }

  const targets = new Map<string, KnowledgeFunnelTarget>();
  const circumference = forest.reduce((sum, { branch }) => sum + branch.span, 0);
  const band = Math.max(48, Math.min(86, 8 * Math.sqrt(knowledge.length)));
  let angle = -Math.PI / 2;
  for (const { branch, reach } of forest) {
    const arc = FULL_TURN * branch.span / circumference;
    const inset = Math.min(0.08, arc * 0.08);
    const queue = [{ node: branch, start: angle + inset, arc: arc - 2 * inset }];
    for (let index = 0; index < queue.length; index++) {
      const { node, start, arc: available } = queue[index];
      const z = depth.get(node.id) ?? oldest;
      const recency = (z - oldest) / Math.max(1, newest - oldest);
      const minimumRadius = KNOWLEDGE_INNER_RADIUS + (nodes.get(node.id)?.radius ?? 2.5) + 1.5;
      const progress = reach > 0 ? node.distance / reach : 0.66;
      const availableDepth = Math.max(0, band - hubOffset);
      const isolated = adjacency.get(node.id)!.size === 0;
      const distance = reach > 0 ? hubOffset + node.distance * Math.min(1, availableDepth / reach)
        : band * Math.sqrt(stableFraction(node.id));
      const radius = minimumRadius + distance * (reach > 0 ? 1 : 0.68 + 0.32 * recency);
      const bearing = start + available / 2 + 0.48 * progress;
      targets.set(node.id, { x: Math.cos(bearing) * radius, y: Math.sin(bearing) * radius, z, minimumRadius, isolated });
      const total = node.children.reduce((sum, child) => sum + child.span, 0);
      let next = start;
      for (const child of node.children) {
        const arc = available * child.span / total;
        queue.push({ node: child, start: next, arc });
        next += arc;
      }
    }
    angle += arc;
  }
  if (scene.spiral) {
    const ordered = [...targets.entries()].sort((a, b) =>
      Math.atan2(a[1].y, a[1].x) - Math.atan2(b[1].y, b[1].x) || a[0].localeCompare(b[0]));
    const largest = Math.max(3, ...knowledge.map(node => node.radius ?? 2.5));
    const pitch = largest * 2 + 8;
    let angle = -Math.PI / 2;
    for (const [index, [id, target]] of ordered.entries()) {
      const radius = KNOWLEDGE_INNER_RADIUS + largest + 8 + pitch * (angle + Math.PI / 2) / FULL_TURN;
      targets.set(id, { ...target, x: Math.cos(angle) * radius, y: Math.sin(angle) * radius });
      const nextRadius = nodes.get(ordered[index + 1]?.[0])?.radius ?? largest;
      angle += Math.min(0.55, Math.max(0.15, ((nodes.get(id)?.radius ?? largest) + nextRadius + 4) / radius));
    }
  }
  return targets;
}

function knowledgeFunnelForce(targets: ReadonlyMap<string, KnowledgeFunnelTarget>, velocityLimit?: number) {
  let nodes: SpatialNode[] = [];
  const retained = 1 - VELOCITY_DECAY;
  const force = () => {
    if (velocityLimit !== undefined) window.EngraphisGraph.limitGraphVelocity(nodes, velocityLimit);
    for (const node of nodes) {
      const target = targets.get(node.id);
      if (!target) continue;
      const vx = node.vx ?? 0;
      const vy = node.vy ?? 0;
      const x = node.x + vx * retained, y = node.y + vy * retained;
      const radius = Math.hypot(x, y);
      const angle = radius > 0 ? Math.atan2(y, x) : Math.atan2(target.y, target.x);
      if (radius < target.minimumRadius) {
        node.vx = (target.minimumRadius * Math.cos(angle) - node.x) / retained;
        node.vy = (target.minimumRadius * Math.sin(angle) - node.y) / retained;
      }
    }
  };
  force.initialize = (values: SpatialNode[]) => { nodes = values; };
  return force;
}

export function galaxyRelationshipDirected(edge: GraphProjectionEdge): boolean {
  return edge.directed !== false && edge.properties?.directed !== false;
}

// The saved 0948cd7d7 layout kept the endpoints of changed relationships and
// their direct neighbours movable across updates. A layer or settings change
// is a new investigation and still settles the full knowledge scene.
function changedNeighbourhood(before: GraphDepthScene, after: GraphDepthScene): Set<string> | undefined {
  const layers = (scene: GraphDepthScene) => [...new Set(scene.links.filter(isKnowledgeLink).map(edge => edge.layer))].sort().join(',');
  if (!before.knowledgeDepth || !after.knowledgeDepth || before.sharedPlane || after.sharedPlane
    || before.repel !== after.repel || before.velocityLimit !== after.velocityLimit || layers(before) !== layers(after)) return;
  const touched = new Set<string>();
  const oldNodes = new Map(before.nodes.filter(isKnowledgeNode).map(node => [node.id, node]));
  const newNodes = new Map(after.nodes.filter(isKnowledgeNode).map(node => [node.id, node]));
  for (const [id, node] of newNodes) if (!oldNodes.has(id) || oldNodes.get(id)!.radius !== node.radius) touched.add(id);
  for (const id of oldNodes.keys()) if (!newNodes.has(id)) touched.add(id);
  const oldEdges = new Map(before.links.filter(isKnowledgeLink).map(edge => [edge.id, edge]));
  const newEdges = new Map(after.links.filter(isKnowledgeLink).map(edge => [edge.id, edge]));
  for (const [current, other] of [[oldEdges, newEdges], [newEdges, oldEdges]]) for (const [id, edge] of current) {
    const prior = other.get(id);
    if (!prior || edge.source !== prior.source || edge.target !== prior.target || edge.rest_length !== prior.rest_length
      || edge.spring_strength !== prior.spring_strength || edge.relationship_strength !== prior.relationship_strength) {
      touched.add(edge.source); touched.add(edge.target);
    }
  }
  const local = new Set(touched);
  for (const map of [oldEdges, newEdges]) for (const edge of map.values()) {
    if (touched.has(edge.source)) local.add(edge.target);
    if (touched.has(edge.target)) local.add(edge.source);
  }
  return local;
}

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>(), previousScene?: GraphDepthScene) {
  const funnelTargets = knowledgeFunnelTargets(scene);
  const local = !scene.spiral && previousScene && previous.size ? changedNeighbourhood(previousScene, scene) : undefined;
  let knowledgeIndex = 0;
  const nodes: SpatialNode[] = scene.nodes.map(node => {
    const index = isKnowledgeNode(node) ? knowledgeIndex++ : 0;
    const target = funnelTargets.get(node.id);
    const prior = !scene.sharedPlane ? previous.get(node.id) : undefined;
    return {
      ...node,
      x: target ? scene.spiral || target.isolated ? target.x : prior?.x ?? target.x
        : prior?.x ?? (Number.isFinite(node.x) ? node.x! : Math.cos(index * 2.39996) * Math.sqrt(index) * 5),
      y: target ? scene.spiral || target.isolated ? target.y : prior?.y ?? target.y
        : prior?.y ?? (Number.isFinite(node.y) ? node.y! : Math.sin(index * 2.39996) * Math.sqrt(index) * 5),
      z: scene.sharedPlane ? 0 : target ? target.z
        : prior?.z ?? 8 * Math.sin((index + 1) * 2.39996),
      radius: Number.isFinite(node.radius) && node.radius! > 0 ? node.radius! : 2.5,
      ...(target?.isolated && { fx: target.x, fy: target.y }),
      ...(node.layout_anchor && {
        x: node.layout_anchor.x, y: node.layout_anchor.y, z: 0,
        fx: node.layout_anchor.x, fy: node.layout_anchor.y, fz: 0, radius: node.layout_anchor.radius,
      }),
    };
  });
  const byId = new Map(nodes.map(node => [node.id, node]));
  const links = scene.links.flatMap(edge => {
    const source = byId.get(edge.source), target = byId.get(edge.target);
    return source && target && source !== target && isKnowledgeLink(edge) && isKnowledgeNode(source) && isKnowledgeNode(target)
      ? [{ edge, source, target }] : [];
  });
  if (local) {
    const neighbours = new Map<string, Neighbour>();
    for (const { edge } of links) {
      if (edge.spring_strength === 0) continue;
      const strength = edge.relationship_strength ?? edge.spring_strength ?? 1;
      const distance = edge.rest_length ?? 20;
      for (const [id, neighbour] of [[edge.source, edge.target], [edge.target, edge.source]]) {
        if (previous.has(id) || !previous.has(neighbour)) continue;
        const old = neighbours.get(id);
        if (!old || strength > old.strength || strength === old.strength
          && (distance < old.distance || distance === old.distance && neighbour < old.id)) {
          neighbours.set(id, { id: neighbour, strength, distance });
        }
      }
    }
    for (const node of nodes) {
      const prior = previous.get(node.id);
      if (prior && !local.has(node.id) && isKnowledgeNode(node)) {
        node.x = node.fx = prior.x;
        node.y = node.fy = prior.y;
      }
      const neighbour = neighbours.get(node.id);
      if (!neighbour) continue;
      const home = previous.get(neighbour.id)!, target = funnelTargets.get(node.id)!, connected = funnelTargets.get(neighbour.id)!;
      const angle = Math.atan2(target.y - connected.y, target.x - connected.x);
      node.x = home.x + Math.cos(angle) * neighbour.distance;
      node.y = home.y + Math.sin(angle) * neighbour.distance;
    }
  }
  if (scene.sharedPlane) {
    for (const node of nodes) {
      if (node.layout_anchor) continue;
      node.fx = node.x; node.fy = node.y; node.fz = node.z;
    }
  }
  const knowledge = nodes.filter(isKnowledgeNode);
  const lengths = links.map(({ edge }) => edge.rest_length ?? 20).filter(length => Number.isFinite(length) && length > 0).sort((a, b) => a - b);
  // In the chronological plane a charge reaches one typical semantic bond.
  // Collision clearance and the opening remain independent geometric limits.
  const chargeReach = scene.knowledgeDepth ? lengths[Math.floor((lengths.length - 1) / 2)] ?? 0 : 120;
  const simulation = forceSimulation(knowledge, scene.knowledgeDepth ? 2 : 3).stop()
    .alphaDecay(0.045).alphaMin(0.009).velocityDecay(VELOCITY_DECAY)
    .force('links', forceLink(links).id((node: SpatialNode) => node.id)
      .distance(({ edge }: typeof links[number]) => edge.rest_length ?? 20)
      .strength(({ edge }: typeof links[number]) => edge.spring_strength ?? 1))
    .force('charge', forceManyBody().strength((node: SpatialNode) =>
      funnelTargets.get(node.id)?.isolated ? 0 : -Math.min(120, Math.max(0, scene.repel ?? 42)))
      .distanceMin(5).distanceMax(Math.min(120, chargeReach)))
    .force('collision', forceCollide((node: SpatialNode) => node.radius + 1.5).iterations(2));
  if (funnelTargets.size) simulation.force('funnel', knowledgeFunnelForce(funnelTargets, scene.velocityLimit));
  if (scene.spiral) {
    simulation.force('spiral-x', forceX((node: SpatialNode) => funnelTargets.get(node.id)?.x ?? node.x).strength(0.25));
    simulation.force('spiral-y', forceY((node: SpatialNode) => funnelTargets.get(node.id)?.y ?? node.y).strength(0.25));
  }
  return { nodes, links, simulation };
}

export function spatialLayoutSignature(scene: GraphDepthScene): string {
  const knowledge = scene.nodes.filter(isKnowledgeNode);
  const ids = new Set(knowledge.map(node => node.id));
  return JSON.stringify([scene.repel, scene.velocityLimit, scene.sharedPlane, scene.spiral, knowledge.map(node =>
    [node.id, node.radius, ...(scene.sharedPlane || !scene.knowledgeDepth ? [node.x, node.y] : []), scene.knowledgeDepth?.get(node.id)]),
    scene.links.filter(edge => isKnowledgeLink(edge) && ids.has(edge.source) && ids.has(edge.target))
      .map(edge => [edge.id, edge.source, edge.target, edge.rest_length, edge.spring_strength, edge.relationship_strength])]);
}
