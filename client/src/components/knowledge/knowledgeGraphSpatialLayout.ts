/**
 * Entity: Project Knowledge Graph
 * Relationship: Preserves the shared galactic plane in 3D and settles independent non-galactic scenes using their captured graph geometry.
 */

import { forceCollide, forceLink, forceManyBody, forceSimulation } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';
import type { GraphLayoutAnchor } from './MagneticGraphActivity';

type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string; layout_anchor?: GraphLayoutAnchor };
export type GraphDepthScene = { nodes: DepthNode[]; links: (GraphProjectionEdge & { layout_bend?: number })[];
  repel?: number; sharedPlane?: boolean; surfaceCamera?: { center: { x: number; y: number }; zoom: number } };
export type SpatialPosition = { x: number; y: number; z: number };
export type SpatialNode = DepthNode & SpatialPosition & { radius: number; fx?: number; fy?: number; fz?: number };

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>()) {
  const nodes: SpatialNode[] = scene.nodes.map((node, index) => ({
    ...node,
    x: Number.isFinite(node.x) ? node.x! : Math.cos(index * 2.39996) * Math.sqrt(index) * 5,
    y: Number.isFinite(node.y) ? node.y! : Math.sin(index * 2.39996) * Math.sqrt(index) * 5,
    z: scene.sharedPlane ? 0 : 8 * Math.sin((index + 1) * 2.39996),
    ...(!scene.sharedPlane && previous.get(node.id)),
    radius: Number.isFinite(node.radius) && node.radius! > 0 ? node.radius! : 2.5,
    ...(node.layout_anchor && {
      x: node.layout_anchor.x, y: node.layout_anchor.y, z: 0,
      fx: node.layout_anchor.x, fy: node.layout_anchor.y, fz: 0, radius: node.layout_anchor.radius,
    }),
  }));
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
  return { nodes, links, simulation };
}

export function spatialLayoutSignature(scene: GraphDepthScene): string {
  return JSON.stringify([scene.repel, scene.sharedPlane, scene.nodes.map(node =>
    [node.id, node.radius, node.layout_anchor, ...(scene.sharedPlane ? [node.x, node.y] : [])]),
    scene.links.map(edge => [edge.id, edge.source, edge.target, edge.rest_length, edge.spring_strength, edge.layout_bend])]);
}
