/**
 * Entity: Project Knowledge Graph
 * Relationship: Verifies the historical planar constellation layout, relationship multiplicity, and retained agent anchors.
 */

import { expect, it } from 'vitest';
import { createSpatialLayout, galaxyRelationshipDirected, galaxyRelationshipWidth, spatialLayoutChanges, type GraphDepthScene } from './knowledgeGraphSpatialLayout';

it('settles links in the constellation plane using distances, springs and radii', () => {
  const scene: GraphDepthScene = { repel: 0, gravity: 0,
    nodes: [{ id: 'a', label: 'A', x: -100, y: 0, radius: 4 }, { id: 'b', label: 'B', x: 0, y: 0, radius: 5 }],
    links: [{ id: 'ab', source: 'a', target: 'b', predicate: 'SUPPORTS', rest_length: 18, spring_strength: 0.36,
      members: [{ id: 'ab', records: ['ab-first', 'ab-second'] }] }],
  };
  const { nodes, links, simulation } = createSpatialLayout(scene);
  expect(simulation.numDimensions()).toBe(2);
  expect(simulation.force('links').distance()(links[0])).toBe(18);
  expect(simulation.force('links').strength()(links[0])).toBe(0.36);
  expect(simulation.force('collision').radius()(nodes[1])).toBe(6.5);
  simulation.tick(110);
  expect(nodes.map(node => node.z)).toEqual([0, 0]);
  expect(Math.hypot(nodes[0].x - nodes[1].x, nodes[0].y - nodes[1].y, nodes[0].z - nodes[1].z)).toBeLessThan(20);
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

it('retains prior world positions and individual relationship bends', () => {
  const scene: GraphDepthScene = { nodes: [
    { id: 'a', label: 'A', x: 65, y: 22 }, { id: 'b', label: 'B', x: -81, y: 30 },
  ], links: [{ id: 'ab', source: 'a', target: 'b', predicate: 'SUPPORTS', layout_bend: 0.2 }] };
  const { nodes, links, simulation } = createSpatialLayout(scene, new Map([['a', { x: 30, y: 50, z: -20 }]]));
  expect(nodes[0]).toMatchObject({ x: 30, y: 50, z: -20 });
  simulation.tick(10);
  expect(nodes[0].z).toBe(-20);
  expect(links[0].edge.layout_bend).toBe(0.2);
});

it('uses the historical width curve and preserves explicit relationship direction', () => {
  const edge = { id: 'edge', source: 'a', target: 'b', predicate: 'RELATES' };
  expect(galaxyRelationshipWidth(1)).toBe(1.05);
  expect(galaxyRelationshipWidth(4)).toBeCloseTo(1.67);
  expect(galaxyRelationshipWidth(100)).toBe(3.3);
  expect(galaxyRelationshipDirected(edge)).toBe(true);
  expect(galaxyRelationshipDirected({ ...edge, directed: false })).toBe(false);
  expect(galaxyRelationshipDirected({ ...edge, properties: { directed: false } })).toBe(false);
});

it('seeds incoming knowledge near its linked neighborhood and holds remote landmarks through a local settle', () => {
  const before: GraphDepthScene = { nodes: [{ id: 'home', label: 'Home' }, { id: 'remote', label: 'Remote' }], links: [] };
  const after: GraphDepthScene = { nodes: [...before.nodes, { id: 'new', label: 'New' }], links: [
    { id: 'new-link', source: 'new', target: 'home', predicate: 'SUPPORTS' },
  ] };
  const previous = new Map([['home', { x: 95, y: 54, z: -25 }], ['remote', { x: -90, y: 30, z: 0 }]]);
  const local = spatialLayoutChanges(before, after);
  expect(local).toEqual(new Set(['new', 'home']));
  const { nodes, simulation } = createSpatialLayout(after, previous, local);
  expect(Math.hypot(nodes[2].x - 95, nodes[2].y - 54)).toBeCloseTo(8);
  simulation.tick(100);
  expect(nodes[1]).toMatchObject({ x: -90, y: 30 });
  expect(nodes[0].z).toBe(-25);
  expect(spatialLayoutChanges(after, { ...after, style: 'solar' })?.size).toBe(0);
});
