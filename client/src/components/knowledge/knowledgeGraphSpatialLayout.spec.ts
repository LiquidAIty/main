/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies native XYZ settling, the shared link and collision parameters, and preservation of the canonical scene.
 */

import { expect, it } from 'vitest';
import { createSpatialLayout, type GraphDepthScene } from './knowledgeGraphSpatialLayout';

it('settles real XYZ links with captured distances, springs and radii', () => {
  const scene: GraphDepthScene = { repel: 0,
    nodes: [{ id: 'a', label: 'A', x: -100, y: 0, radius: 4 }, { id: 'b', label: 'B', x: 0, y: 0, radius: 5 }],
    links: [{ id: 'ab', source: 'a', target: 'b', predicate: 'SUPPORTS', rest_length: 18, spring_strength: 0.36 }],
  };
  const { nodes, links, simulation } = createSpatialLayout(scene);
  expect(simulation.numDimensions()).toBe(3);
  expect(simulation.force('links').distance()(links[0])).toBe(18);
  expect(simulation.force('links').strength()(links[0])).toBe(0.36);
  expect(simulation.force('collision').radius()(nodes[1])).toBe(6.5);
  simulation.tick(110);
  expect(Math.abs(nodes[0].z - nodes[1].z)).toBeGreaterThan(0.1);
  expect(Math.hypot(nodes[0].x - nodes[1].x, nodes[0].y - nodes[1].y, nodes[0].z - nodes[1].z)).toBeCloseTo(18, 1);
  expect(scene.nodes[0].x).toBe(-100);
  expect(scene.links[0].source).toBe('a');
});

it('keeps Magnetic and worker homes fixed in world space while settling ordinary nodes', () => {
  const scene: GraphDepthScene = { nodes: [
    { id: 'magnetic', label: 'Magnetic', layout_anchor: { x: 0, y: 0, radius: 32, collisionRadius: 39 } },
    { id: 'worker', label: 'Worker', layout_anchor: { x: 48, y: -30, radius: 9 } },
    { id: 'subject', label: 'Subject', radius: 3, x: 2, y: 0 },
  ], links: [] };
  const { nodes, simulation } = createSpatialLayout(scene, new Map([['worker', { x: 100, y: 90, z: 80 }]]));
  simulation.tick(100);
  expect(nodes[0]).toMatchObject({ x: 0, y: 0, z: 0, radius: 32 });
  expect(nodes[1]).toMatchObject({ x: 48, y: -30, z: 0, radius: 9 });
  expect(Math.hypot(nodes[2].x, nodes[2].y, nodes[2].z)).toBeGreaterThanOrEqual(39);
});

it('retains the 2D plane and existing relationship bends without reflowing the galaxy', () => {
  const scene: GraphDepthScene = { sharedPlane: true, nodes: [
    { id: 'a', label: 'A', x: 65, y: 22 }, { id: 'b', label: 'B', x: -81, y: 30 },
  ], links: [{ id: 'ab', source: 'a', target: 'b', predicate: 'SUPPORTS', layout_bend: 0.2 }] };
  const { nodes, links, simulation } = createSpatialLayout(scene, new Map([['a', { x: 300, y: 500, z: 200 }]]));
  simulation.tick(110);
  expect(nodes.map(({ x, y }) => [x, y])).toEqual([[65, 22], [-81, 30]]);
  expect(nodes.every(node => node.z === 0)).toBe(true);
  expect(links[0].edge.layout_bend).toBe(0.2);
});
