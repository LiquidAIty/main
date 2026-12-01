/**
 * Entity: Project Knowledge Graph
 * Relationship: Settles Jev-weighted knowledge inside the chronological spiral while retaining separate render positions for the execution layer.
 */

import { forceCollide, forceLink, forceManyBody, forceSimulation, forceZ } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';
import type { GraphLayoutAnchor } from './MagneticGraphActivity';

type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string;
  community?: string | number; layout_anchor?: GraphLayoutAnchor };
export type GraphDepthLink = GraphProjectionEdge & { layout_bend?: number };
export type GraphDepthScene = { nodes: DepthNode[]; links: GraphDepthLink[];
  repel?: number; sharedPlane?: boolean; knowledgeDepth?: ReadonlyMap<string, number> };
export type SpatialPosition = { x: number; y: number; z: number };
export type SpatialNode = DepthNode & SpatialPosition & { radius: number;
  vx?: number; vy?: number; vz?: number; fx?: number; fy?: number; fz?: number };
export type KnowledgeFunnelTarget = SpatialPosition & { recency: number; community: string };

const FULL_TURN = Math.PI * 2;
const SPIRAL_TWIST = FULL_TURN * 1.35;

function stableUnit(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) / 0xffffffff;
}

function communityKey(node: DepthNode): string {
  const supplied = node.community_id ?? node.community
    ?? node.properties?.community_id ?? node.properties?.community;
  return supplied === undefined || supplied === null ? 'unclustered' : String(supplied);
}

function isKnowledgeNode(node: DepthNode): boolean {
  return !node.layout_anchor && node.authority !== 'agentgraph' && !node.properties?.savedCardId;
}

export function knowledgeFunnelTargets(scene: GraphDepthScene): ReadonlyMap<string, KnowledgeFunnelTarget> {
  if (!scene.knowledgeDepth) return new Map();
  const knowledgeNodes = scene.nodes.filter(isKnowledgeNode);
  const depths = knowledgeNodes.map(node => scene.knowledgeDepth!.get(node.id)).filter(Number.isFinite) as number[];
  const deepest = Math.min(-1, ...depths);
  const depthSpan = Math.max(1, Math.max(deepest, ...depths) - deepest);
  const capturedExtent = Math.max(0, ...knowledgeNodes.flatMap(node =>
    Number.isFinite(node.x) && Number.isFinite(node.y) ? [Math.hypot(node.x!, node.y!)] : []));
  const fallbackExtent = 64 + Math.ceil(Math.sqrt(Math.max(1, knowledgeNodes.length)) / 4) * 24;
  const outerRadius = Math.max(fallbackExtent, Math.min(220, Math.ceil(capturedExtent / 24) * 24));
  const originRadius = Math.max(10, outerRadius * 0.08);
  const communityCenters = new Map<string, { x: number; y: number; count: number }>();
  const knowledgeById = new Map(knowledgeNodes.map(node => [node.id, node]));
  const connected = new Set<string>();
  const relatedBearings = new Map<string, { x: number; y: number }>();
  for (const edge of scene.links) {
    const from = knowledgeById.get(edge.source), to = knowledgeById.get(edge.target);
    if (!from || !to || edge.layer === 'agentgraph') continue;
    connected.add(from.id); connected.add(to.id);
    const weight = edge.relationship_strength ?? edge.spring_strength ?? 0;
    for (const [node, related] of [[from, to], [to, from]]) {
      const x = related.x ?? 0, y = related.y ?? 0;
      const radius = Math.hypot(x, y);
      if (!radius) continue;
      const bearing = relatedBearings.get(node.id) ?? { x: 0, y: 0 };
      bearing.x += weight * x / radius;
      bearing.y += weight * y / radius;
      relatedBearings.set(node.id, bearing);
    }
  }
  for (const node of knowledgeNodes) {
    if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) continue;
    const key = communityKey(node), center = communityCenters.get(key) || { x: 0, y: 0, count: 0 };
    center.x += node.x!; center.y += node.y!; center.count += 1;
    communityCenters.set(key, center);
  }
  return new Map(knowledgeNodes.map(node => {
    const z = Math.max(deepest, Math.min(0, scene.knowledgeDepth!.get(node.id) ?? deepest));
    const recency = Math.max(0, Math.min(1, (z - deepest) / depthSpan));
    const community = communityKey(node);
    const center = communityCenters.get(community);
    const related = relatedBearings.get(node.id);
    const hint = related && Math.hypot(related.x, related.y) > 0.001 ? related : center;
    const communityAngle = hint && Math.hypot(hint.x, hint.y) > 0.001
      ? Math.atan2(hint.y, hint.x)
      : stableUnit(`community:${community}`) * FULL_TURN;
    const capturedAngle = Number.isFinite(node.x) && Number.isFinite(node.y) && Math.hypot(node.x!, node.y!) > 0.001
      ? Math.atan2(node.y!, node.x!) : null;
    const capturedOffset = capturedAngle === null ? null
      : Math.atan2(Math.sin(capturedAngle - communityAngle), Math.cos(capturedAngle - communityAngle));
    const envelope = originRadius + (outerRadius - originRadius) * recency ** 0.82;
    const radialFill = connected.has(node.id)
      ? 0.40 * recency + (1 - 0.40 * recency) * Math.sqrt(stableUnit(`entity-radius:${node.id}`))
      : 0.45 + 0.15 * stableUnit(`entity-radius:${node.id}`);
    const radius = Math.max((node.radius ?? 2.5) + 2, originRadius + (envelope - originRadius) * radialFill);
    const phase = communityAngle + SPIRAL_TWIST * (0.45 * recency + 0.55 * radius / outerRadius)
      + (capturedOffset === null ? (stableUnit(`entity-phase:${node.id}`) - 0.5) * 1.2 : capturedOffset * 0.60);
    return [node.id, { x: Math.cos(phase) * radius, y: Math.sin(phase) * radius, z, recency, community }];
  }));
}

function knowledgeFunnelForce(targets: ReadonlyMap<string, KnowledgeFunnelTarget>) {
  let nodes: SpatialNode[] = [];
  const force = (alpha: number) => {
    for (const node of nodes) {
      const target = targets.get(node.id);
      if (!target) continue;
      const radius = Math.hypot(node.x, node.y);
      const targetRadius = Math.hypot(target.x, target.y);
      const minimum = Math.max(node.radius + 1.5, targetRadius * 0.68);
      const maximum = Math.max(minimum, targetRadius * 1.24);
      const bounded = Math.max(minimum, Math.min(maximum, radius));
      if (Math.abs(bounded - radius) > 0.001) {
        const angle = radius > 0.001 ? Math.atan2(node.y, node.x) : Math.atan2(target.y, target.x);
        const correction = (bounded - radius) * 0.34 * alpha;
        node.vx = (node.vx || 0) + Math.cos(angle) * correction;
        node.vy = (node.vy || 0) + Math.sin(angle) * correction;
      }
      const currentAngle = radius > 0.001 ? Math.atan2(node.y, node.x) : Math.atan2(target.y, target.x);
      const targetAngle = Math.atan2(target.y, target.x);
      const delta = Math.atan2(Math.sin(targetAngle - currentAngle), Math.cos(targetAngle - currentAngle));
      const tangential = delta * Math.min(48, Math.max(6, targetRadius)) * 0.018 * alpha;
      node.vx = (node.vx || 0) - Math.sin(currentAngle) * tangential;
      node.vy = (node.vy || 0) + Math.cos(currentAngle) * tangential;
    }
  };
  force.initialize = (values: SpatialNode[]) => { nodes = values; };
  return force;
}

export function galaxyRelationshipWidth(edge: GraphProjectionEdge, fallback = 1): number {
  const distinct = new Set((edge.underlying_edge_ids || []).filter(id => typeof id === 'string' && id));
  const supporting = [edge.properties?.supportingEpisodeUuids, edge.properties?.supportingRecordIds]
    .flatMap(value => Array.isArray(value) ? value : [])
    .filter((id): id is string => typeof id === 'string' && Boolean(id));
  const multiplicity = Math.max(1, distinct.size, new Set(supporting).size,
    Number.isFinite(edge.provenanceCount) ? Number(edge.provenanceCount) : 0);
  const base = Number.isFinite(edge.visual_width) && edge.visual_width! > 0 ? edge.visual_width! : fallback;
  return Math.min(6, Math.max(0.35, base * (1 + 0.32 * Math.log2(multiplicity))));
}

export function galaxyRelationshipDirected(edge: GraphProjectionEdge): boolean {
  return edge.directed !== false && edge.properties?.directed !== false;
}

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>()) {
  const funnelTargets = knowledgeFunnelTargets(scene);
  let knowledgeIndex = 0;
  const nodes: SpatialNode[] = scene.nodes.map(node => {
    const index = isKnowledgeNode(node) ? knowledgeIndex++ : 0;
    const target = funnelTargets.get(node.id);
    const prior = !scene.sharedPlane ? previous.get(node.id) : undefined;
    return {
      ...node,
      x: target ? prior?.x ?? target.x
        : prior?.x ?? (Number.isFinite(node.x) ? node.x! : Math.cos(index * 2.39996) * Math.sqrt(index) * 5),
      y: target ? prior?.y ?? target.y
        : prior?.y ?? (Number.isFinite(node.y) ? node.y! : Math.sin(index * 2.39996) * Math.sqrt(index) * 5),
      z: scene.sharedPlane ? 0 : target ? prior?.z ?? target.z
        : prior?.z ?? 8 * Math.sin((index + 1) * 2.39996),
      radius: Number.isFinite(node.radius) && node.radius! > 0 ? node.radius! : 2.5,
      ...(node.layout_anchor && {
        x: node.layout_anchor.x, y: node.layout_anchor.y, z: 0,
        fx: node.layout_anchor.x, fy: node.layout_anchor.y, fz: 0, radius: node.layout_anchor.radius,
      }),
    };
  });
  const byId = new Map(nodes.map(node => [node.id, node]));
  const links = scene.links.flatMap(edge => {
    const source = byId.get(edge.source), target = byId.get(edge.target);
    return source && target && source !== target ? [{ edge, source, target }] : [];
  });
  if (scene.sharedPlane) {
    for (const node of nodes) {
      if (node.layout_anchor) continue;
      node.fx = node.x; node.fy = node.y; node.fz = node.z;
    }
  }
  const knowledge = nodes.filter(isKnowledgeNode);
  const springs = links.filter(({ edge, source, target }) =>
    edge.layer !== 'agentgraph' && isKnowledgeNode(source) && isKnowledgeNode(target));
  const simulation = forceSimulation(knowledge, 3).stop()
    .alphaDecay(0.045).alphaMin(0.009).velocityDecay(0.4)
    .force('links', forceLink(springs).id((node: SpatialNode) => node.id)
      .distance(({ edge }: typeof links[number]) => edge.rest_length ?? 20)
      .strength(({ edge }: typeof links[number]) => edge.spring_strength ?? 1))
    .force('charge', forceManyBody().strength(-Math.min(120, Math.max(0, scene.repel ?? 42)))
      .distanceMin(5).distanceMax(120))
    .force('collision', forceCollide((node: SpatialNode) =>
      node.radius + (funnelTargets.size ? Math.max(2.5, node.radius * 0.48) : 1.5)).strength(0.92).iterations(2));
  if (funnelTargets.size) {
    simulation
      .force('funnel', knowledgeFunnelForce(funnelTargets))
      .force('chronology', forceZ((node: SpatialNode) => funnelTargets.get(node.id)?.z ?? node.z)
        .strength((node: SpatialNode) => funnelTargets.has(node.id) ? 0.46 : 0));
  }
  return { nodes, links, simulation };
}

export function spatialLayoutSignature(scene: GraphDepthScene): string {
  const knowledge = scene.nodes.filter(isKnowledgeNode);
  const ids = new Set(knowledge.map(node => node.id));
  return JSON.stringify([scene.repel, scene.sharedPlane, knowledge.map(node =>
    [node.id, node.radius, node.x, node.y, communityKey(node), scene.knowledgeDepth?.get(node.id)]),
    scene.links.filter(edge => edge.layer !== 'agentgraph' && ids.has(edge.source) && ids.has(edge.target))
      .map(edge => [edge.id, edge.source, edge.target, edge.rest_length, edge.spring_strength, edge.relationship_strength])]);
}
