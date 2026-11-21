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
