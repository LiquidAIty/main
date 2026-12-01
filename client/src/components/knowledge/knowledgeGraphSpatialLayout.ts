/**
 * Entity: Project Knowledge Graph
 * Relationship: Settles the galaxy's constellation plane with the saved graph forces and leaves depth to knowledge presentation.
 */

import { forceCollide, forceLink, forceManyBody, forceRadial, forceSimulation, forceX, forceY } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';
import { KNOWLEDGE_SURFACE_Z, MAX_GALAXY_DEPTH } from './knowledgeRange';
import type { GraphLayoutAnchor } from './MagneticGraphActivity';

export type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string;
  turn_heat?: number; turn_heat_active?: boolean; layout_anchor?: GraphLayoutAnchor };
export type GalaxyLink = GraphProjectionEdge & { layout_bend?: number;
  members?: { id: string; records: string[] }[] };
export type GraphDepthScene = { nodes: DepthNode[]; links: GalaxyLink[];
  repel?: number; gravity?: number; mode?: string; curve?: number; style?: string;
  knowledgeDepth?: ReadonlyMap<string, number>;
  topSurface?: ReadonlySet<string>;
  surfaceCamera?: { center: { x: number; y: number }; zoom: number } };
export type SpatialPosition = { x: number; y: number; z: number };
export type SpatialNode = DepthNode & SpatialPosition & { radius: number; fx?: number; fy?: number; fz?: number };

export function galaxyRelationshipWidth(count: number): number {
  return Math.min(3.3, 1.05 + 0.62 * (Math.sqrt(Math.max(1, count)) - 1));
}

export function galaxyRelationshipDirected(edge: GraphProjectionEdge): boolean {
  return edge.directed !== false && edge.properties?.directed !== false;
}

const spatialLinks = (scene: GraphDepthScene) => scene.links.filter(edge => edge.layer !== 'agentgraph' && edge.spring_strength !== 0);
const linkShape = (edge: GalaxyLink) => JSON.stringify([edge.source, edge.target, edge.rest_length,
  edge.spring_strength, distinctRecords(edge)]);
const controls = (scene: GraphDepthScene) => JSON.stringify([scene.repel, scene.gravity, scene.mode]);
const footprint = (node: DepthNode) => JSON.stringify([node.radius, node.layout_anchor]);
const distinctRecords = (edge: GalaxyLink) => new Set(edge.members?.flatMap(member => member.records) ?? [edge.id]).size;

export function spatialLayoutChanges(previous: GraphDepthScene, next: GraphDepthScene): Set<string> | undefined {
  if (controls(previous) !== controls(next)) return undefined;
  const touched = new Set<string>();
  const oldNodes = new Map(previous.nodes.map(node => [node.id, footprint(node)]));
  const newNodes = new Map(next.nodes.map(node => [node.id, footprint(node)]));
  for (const [id, shape] of newNodes) if (oldNodes.get(id) !== shape) touched.add(id);
  for (const { id } of next.nodes) {
    if (next.topSurface?.has(id) !== previous.topSurface?.has(id)
      || Math.abs((next.knowledgeDepth?.get(id) ?? 0) - (previous.knowledgeDepth?.get(id) ?? 0)) > 0.1) touched.add(id);
  }
  for (const id of oldNodes.keys()) if (!newNodes.has(id)) touched.add(id);
  const before = new Map(spatialLinks(previous).map(edge => [edge.id, edge]));
  const after = new Map(spatialLinks(next).map(edge => [edge.id, edge]));
  for (const map of [before, after]) for (const [id, edge] of map) {
    const other = (map === before ? after : before).get(id);
    if (!other || linkShape(edge) !== linkShape(other)) {
      touched.add(edge.source);
      touched.add(edge.target);
    }
  }
  const neighborhood = new Set(touched);
  for (const { source, target } of [...before.values(), ...after.values()]) {
    if (touched.has(source)) neighborhood.add(target);
    if (touched.has(target)) neighborhood.add(source);
  }
  return neighborhood;
}

// Traverse the actual weighted neighborhood. Consecutive strongly connected
// Entities receive nearby guide positions, including links between communities.
function spiralPositions(scene: GraphDepthScene) {
  const bodies = scene.nodes.filter(node => !node.layout_anchor && node.authority !== 'agentgraph' && !node.properties?.savedCardId);
  const neighbors = new Map(bodies.map(node => [node.id, new Map<string, number>()]));
  for (const edge of spatialLinks(scene)) {
    const from = neighbors.get(edge.source), to = neighbors.get(edge.target);
    if (!from || !to || edge.source === edge.target) continue;
    const weight = edge.relationship_strength ?? edge.spring_strength ?? 0;
    from.set(edge.target, Math.max(weight, from.get(edge.target) ?? 0));
    to.set(edge.source, Math.max(weight, to.get(edge.source) ?? 0));
  }
  const strength = (id: string) => [...neighbors.get(id)!.values()].reduce((sum, w) => sum + w, 0);
  const roots = bodies.map(node => ({ id: node.id, strength: strength(node.id) }))
    .sort((a, b) => b.strength - a.strength || a.id.localeCompare(b.id));
  const order = new Set<string>();
  for (const root of roots) {
    const pending = [root.id];
    while (pending.length) {
      const id = pending.pop()!;
      if (order.has(id)) continue;
      order.add(id);
      const adjacent = [...neighbors.get(id)!].sort(([a, x], [b, y]) => x - y || b.localeCompare(a));
      for (const [neighbor] of adjacent) if (!order.has(neighbor)) pending.push(neighbor);
    }
  }
  const ids = [...order];
  const upper = ids.filter(id => scene.topSurface?.has(id));
  const upperRank = new Map(upper.map((id, index) => [id, (index + 0.5) / upper.length]));
  const reach = Math.max(145, Math.min(240, 24 * Math.sqrt(bodies.length)));
  return new Map(ids.map((id, index) => {
    const z = scene.knowledgeDepth?.get(id) ?? KNOWLEDGE_SURFACE_Z;
    const age = Math.max(0, Math.min(1, (KNOWLEDGE_SURFACE_Z - z) / MAX_GALAXY_DEPTH));
    const fraction = upperRank.get(id) ?? (index + 0.5) / ids.length;
    const envelope = reach * (0.15 + 0.85 * (1 - age) ** 0.65);
    const radius = envelope * (0.25 + 0.75 * fraction);
    const angle = 2 * Math.PI * (1.55 * radius / reach - 0.18 * age);
    return [id, { x: radius * Math.cos(angle), y: radius * Math.sin(angle) }];
  }));
}

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>(), local?: ReadonlySet<string>) {
  const seeds = new Map<string, { x: number; y: number; weight: number }>();
  for (const edge of spatialLinks(scene)) {
    for (const [id, neighborId] of [[edge.source, edge.target], [edge.target, edge.source]]) {
      const neighbor = previous.get(neighborId);
      if (previous.has(id) || !neighbor) continue;
      const seed = seeds.get(id) ?? { x: 0, y: 0, weight: 0 };
      const weight = Math.min(3, Math.sqrt(distinctRecords(edge)));
      seed.x += neighbor.x * weight; seed.y += neighbor.y * weight; seed.weight += weight;
      seeds.set(id, seed);
    }
  }
  const nodes: SpatialNode[] = scene.nodes.map((node, index) => ({
    ...node,
    x: Number.isFinite(node.x) ? node.x! : Math.cos(index * 2.39996) * Math.sqrt(index) * 5,
    y: Number.isFinite(node.y) ? node.y! : Math.sin(index * 2.39996) * Math.sqrt(index) * 5,
    z: 0,
    ...previous.get(node.id),
    radius: Number.isFinite(node.radius) && node.radius! > 0 ? node.radius! : 2.5,
    ...(node.layout_anchor && {
      x: node.layout_anchor.x, y: node.layout_anchor.y, z: 0,
      fx: node.layout_anchor.x, fy: node.layout_anchor.y, fz: 0, radius: node.layout_anchor.radius,
    }),
  }));
  for (const [index, node] of nodes.entries()) {
    const seed = seeds.get(node.id);
    if (seed && !node.layout_anchor) {
      node.x = seed.x / seed.weight + Math.cos(index * 2.39996) * 8;
      node.y = seed.y / seed.weight + Math.sin(index * 2.39996) * 8;
    }
    const landmark = previous.get(node.id);
    if (local && landmark && !local.has(node.id) && !node.layout_anchor) {
      node.fx = landmark.x;
      node.fy = landmark.y;
    }
  }
  const byId = new Map(nodes.map(node => [node.id, node]));
  const links = scene.links.flatMap(edge => {
    const source = byId.get(edge.source), target = byId.get(edge.target);
    return source && target && source !== target ? [{ edge, source, target }] : [];
  });
  const community = scene.mode === 'communities';
  const centering = Math.max(scene.mode === 'compact' ? 0.24 : 0.04, (scene.gravity ?? 0) / 100);
  const simulation = forceSimulation(nodes, 2).stop()
    .alphaDecay(0.045).alphaMin(0.009).velocityDecay(0.38)
    .force('links', forceLink(links.filter(({ edge }) => edge.layer !== 'agentgraph')).id((node: SpatialNode) => node.id)
      .distance(({ edge }: typeof links[number]) => edge.rest_length ?? 20)
      .strength(({ edge }: typeof links[number]) => edge.spring_strength ?? 1))
    .force('charge', forceManyBody().strength(-(community ? Math.max(10, (scene.repel ?? 42) * 0.68) : scene.repel ?? 42)))
    .force('x', forceX(0).strength(centering))
    .force('y', forceY(0).strength(centering))
    .force('collision', forceCollide((node: SpatialNode) =>
      (node.layout_anchor?.collisionRadius ?? node.radius) + 1.5).strength(0.92).iterations(nodes.length > 300 ? 1 : 2));
  if (scene.mode === 'radial') simulation.force('radial', forceRadial(100).strength(0.44));
  if (scene.mode === 'constellation') {
    const guide = spiralPositions(scene);
    simulation.force('x', null).force('y', null);
    for (const node of nodes) {
      const target = guide.get(node.id);
      if (target && !previous.has(node.id)) { node.x = target.x; node.y = target.y; }
    }
    simulation.force('constellation', (alpha: number) => {
      for (const node of nodes) {
        const target = guide.get(node.id);
        if (!target || node.fx !== undefined) continue;
        const body = node as SpatialNode & { vx: number; vy: number };
        const retained = 1 - simulation.velocityDecay();
        const dx = node.x + retained * body.vx - target.x, dy = node.y + retained * body.vy - target.y;
        const distance = Math.hypot(dx, dy);
        // A soft band lets Jev springs, charge, and collisions spread neighboring
        // bodies along the winding, while bounding a hub's pull across distant turns.
        const band = Math.max(9, node.radius * 2.5);
        const scale = distance ? Math.min(1 - 0.14 * alpha, band / distance) : 1;
        body.vx = (target.x + dx * scale - node.x) / retained;
        body.vy = (target.y + dy * scale - node.y) / retained;
      }
    });
  }
  if (typeof window !== 'undefined') {
    const categories = window.EngraphisGraph?.codeCategoryForce(nodes);
    if (categories) simulation.force('codeCategories', categories);
  }
  if (local) {
    const tether = (axis: 'x' | 'y') => (node: SpatialNode) => previous.get(node.id)?.[axis] ?? node[axis];
    const strength = (node: SpatialNode) => previous.has(node.id) ? 0.72 : 0;
    simulation.force('landmarkX', forceX(tether('x')).strength(strength));
    simulation.force('landmarkY', forceY(tether('y')).strength(strength));
    simulation.alpha(0.32);
  }
  return { nodes, links, simulation };
}
