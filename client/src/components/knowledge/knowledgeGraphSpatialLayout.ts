/**
 * Entity: Project Knowledge Graph
 * Relationship: Settles real relationships inside a bounded latest-signal spiral funnel while preserving anchored collaboration geometry.
 */

import { forceCollide, forceLink, forceManyBody, forceSimulation, forceZ } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';
import type { GraphLayoutAnchor } from './MagneticGraphActivity';

type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string;
  community?: string | number; layout_anchor?: GraphLayoutAnchor };
export type GraphDepthLink = GraphProjectionEdge & { layout_bend?: number; river_route_id?: string; river_peer_ids?: string[] };
export type GraphDepthScene = { nodes: DepthNode[]; links: GraphDepthLink[];
  repel?: number; sharedPlane?: boolean; knowledgeDepth?: ReadonlyMap<string, number>;
  surfaceCamera?: { center: { x: number; y: number }; zoom: number } };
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
  const depthSpan = Math.max(1, -deepest);
  const capturedExtent = Math.max(0, ...knowledgeNodes.flatMap(node =>
    Number.isFinite(node.x) && Number.isFinite(node.y) ? [Math.hypot(node.x!, node.y!)] : []));
  const fallbackExtent = 64 + Math.ceil(Math.sqrt(Math.max(1, knowledgeNodes.length)) / 4) * 24;
  const outerRadius = Math.max(72, Math.min(220, Math.ceil((capturedExtent || fallbackExtent) / 24) * 24));
  const originRadius = Math.max(10, outerRadius * 0.08);
  const communityCenters = new Map<string, { x: number; y: number; count: number }>();
  for (const node of knowledgeNodes) {
    if (!Number.isFinite(node.x) || !Number.isFinite(node.y)) continue;
    const key = communityKey(node), center = communityCenters.get(key) || { x: 0, y: 0, count: 0 };
    center.x += node.x!; center.y += node.y!; center.count += 1;
    communityCenters.set(key, center);
  }
  return new Map(knowledgeNodes.map(node => {
    const z = Math.max(deepest, Math.min(0, scene.knowledgeDepth!.get(node.id) ?? deepest));
    const recency = Math.max(0, Math.min(1, 1 + z / depthSpan));
    const community = communityKey(node);
    const center = communityCenters.get(community);
    const communityAngle = center && Math.hypot(center.x, center.y) > 0.001
      ? Math.atan2(center.y, center.x)
      : stableUnit(`community:${community}`) * FULL_TURN;
    const capturedAngle = Number.isFinite(node.x) && Number.isFinite(node.y) && Math.hypot(node.x!, node.y!) > 0.001
      ? Math.atan2(node.y!, node.x!) : null;
    const capturedOffset = capturedAngle === null ? null
      : Math.atan2(Math.sin(capturedAngle - communityAngle), Math.cos(capturedAngle - communityAngle));
    const phase = communityAngle
      + SPIRAL_TWIST * recency
      + (capturedOffset === null ? (stableUnit(`entity-phase:${node.id}`) - 0.5) * 1.2 : capturedOffset * 0.42);
    const envelope = originRadius + (outerRadius - originRadius) * recency ** 0.82;
    const radialFill = Math.sqrt(stableUnit(`entity-radius:${node.id}`));
    const radius = Math.max((node.radius ?? 2.5) + 2, envelope * radialFill);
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

export function relationshipRiverGroups(edges: readonly GraphDepthLink[]): ReadonlyMap<string, string> {
  const members = new Map<string, string[]>();
  for (const edge of edges) {
    if (!edge.river_route_id) continue;
    members.set(edge.river_route_id, [...(members.get(edge.river_route_id) || []), edge.id]);
  }
  const result = new Map<string, string>();
  for (const [route, group] of members) {
    if (group.length < 2) continue;
    for (const id of group) result.set(id, route);
  }
  return result;
}

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>()) {
  const funnelTargets = knowledgeFunnelTargets(scene);
  const nodes: SpatialNode[] = scene.nodes.map((node, index) => {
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
  const simulation = forceSimulation(nodes, 3).stop()
    .alphaDecay(0.045).alphaMin(0.009).velocityDecay(0.4)
    .force('links', forceLink(links).id((node: SpatialNode) => node.id)
      .distance(({ edge }: typeof links[number]) => edge.rest_length ?? 20)
      .strength(({ edge }: typeof links[number]) => edge.spring_strength ?? 1))
    .force('charge', forceManyBody().strength(-Math.min(120, Math.max(0, scene.repel ?? 42)))
      .distanceMin(5).distanceMax(120))
    .force('collision', forceCollide((node: SpatialNode) =>
      (node.layout_anchor?.collisionRadius ?? node.radius) + 1.5).strength(0.92).iterations(2));
  if (funnelTargets.size) {
    simulation
      .force('funnel', knowledgeFunnelForce(funnelTargets))
      .force('chronology', forceZ((node: SpatialNode) => funnelTargets.get(node.id)?.z ?? node.z)
        .strength((node: SpatialNode) => funnelTargets.has(node.id) ? 0.46 : 0));
  }
  return { nodes, links, simulation };
}

export function spatialLayoutSignature(scene: GraphDepthScene): string {
  return JSON.stringify([scene.repel, scene.sharedPlane, scene.nodes.map(node =>
    [node.id, node.radius, node.layout_anchor, scene.knowledgeDepth?.get(node.id),
      ...(scene.sharedPlane ? [node.x, node.y] : [])]),
    scene.links.map(edge => [edge.id, edge.source, edge.target, edge.rest_length, edge.spring_strength,
      edge.layout_bend, edge.river_route_id, edge.river_peer_ids])]);
}
