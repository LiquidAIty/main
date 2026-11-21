/**
 * Entity: Project Knowledge Graph
 * Relationship: This file settles renderer-owned positions in XYZ using the shared node radii and effective edge geometry.
 */

import { forceCollide, forceLink, forceManyBody, forceSimulation } from 'd3-force-3d';
import type { GraphProjectionEdge, GraphProjectionNode } from './knowledgeGraphProjection';

type DepthNode = GraphProjectionNode & { x?: number; y?: number; radius?: number; color?: string };
export type GraphDepthScene = { nodes: DepthNode[]; links: GraphProjectionEdge[]; repel?: number };
export type SpatialPosition = { x: number; y: number; z: number };
export type SpatialNode = DepthNode & SpatialPosition & { radius: number };

export function createSpatialLayout(scene: GraphDepthScene, previous = new Map<string, SpatialPosition>()) {
  const nodes: SpatialNode[] = scene.nodes.map((node, index) => ({
    ...node,
    x: Number.isFinite(node.x) ? node.x! : Math.cos(index * 2.39996) * Math.sqrt(index) * 5,
    y: Number.isFinite(node.y) ? node.y! : Math.sin(index * 2.39996) * Math.sqrt(index) * 5,
    z: 8 * Math.sin((index + 1) * 2.39996),
    ...previous.get(node.id),
    radius: Number.isFinite(node.radius) && node.radius! > 0 ? node.radius! : 2.5,
  }));
  const byId = new Map(nodes.map(node => [node.id, node]));
  const links = scene.links.flatMap(edge => {
    const source = byId.get(edge.source), target = byId.get(edge.target);
    return source && target && source !== target ? [{ edge, source, target }] : [];
  });
  const simulation = forceSimulation(nodes, 3).stop()
    .alphaDecay(0.045).alphaMin(0.009).velocityDecay(0.4)
    .force('links', forceLink(links).id((node: SpatialNode) => node.id)
      .distance(({ edge }: typeof links[number]) => edge.rest_length ?? 20)
      .strength(({ edge }: typeof links[number]) => edge.spring_strength ?? 1))
    .force('charge', forceManyBody().strength(-Math.min(120, Math.max(0, scene.repel ?? 42)))
      .distanceMin(5).distanceMax(120))
    .force('collision', forceCollide((node: SpatialNode) => node.radius + 1.5).strength(0.92).iterations(2));
  return { nodes, links, simulation };
}

export function spatialLayoutSignature(scene: GraphDepthScene): string {
  return JSON.stringify([scene.repel, scene.nodes.map(node => [node.id, node.radius]),
    scene.links.map(edge => [edge.id, edge.source, edge.target, edge.rest_length, edge.spring_strength])]);
}
