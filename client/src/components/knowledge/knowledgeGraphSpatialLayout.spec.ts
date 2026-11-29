/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies bounded chronological spiral settling, relationship rivers, and preservation of anchored and planar scenes.
 */

import { expect, it } from 'vitest';
import {
  createSpatialLayout, galaxyRelationshipDirected, galaxyRelationshipWidth, knowledgeFunnelTargets,
  relationshipRiverGroups, type GraphDepthScene,
} from './knowledgeGraphSpatialLayout';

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

it('settles stable community arms into an oldest-narrowest and current-widest spiral funnel', () => {
  const scene: GraphDepthScene = { repel: 8, knowledgeDepth: new Map([['old', -96], ['middle', -48], ['current', 0]]),
    nodes: [
      { id: 'old', label: 'Old', community_id: 'launch', radius: 3, x: -25, y: 10 },
      { id: 'middle', label: 'Middle', community_id: 'launch', radius: 3, x: -5, y: 25 },
      { id: 'current', label: 'Current', community_id: 'launch', radius: 3, x: 20, y: 10 },
    ], links: [] };
  const targets = knowledgeFunnelTargets(scene);
  const reordered = knowledgeFunnelTargets({ ...scene, nodes: [...scene.nodes].reverse() });
  expect(reordered.get('middle')).toEqual(targets.get('middle'));
  const radius = (id: string) => Math.hypot(targets.get(id)!.x, targets.get(id)!.y);
  expect(radius('current')).toBeGreaterThan(radius('middle'));
  expect(radius('middle')).toBeGreaterThan(radius('old'));
  const angle = (id: string) => Math.atan2(targets.get(id)!.y, targets.get(id)!.x);
  expect(Math.abs(angle('current') - angle('old'))).toBeGreaterThan(0.5);
  const { nodes, simulation } = createSpatialLayout(scene);
  simulation.tick(110);
  const byId = new Map(nodes.map(node => [node.id, node]));
  expect(byId.get('current')!.z).toBeGreaterThan(byId.get('middle')!.z);
  expect(byId.get('middle')!.z).toBeGreaterThan(byId.get('old')!.z);
  expect(Math.hypot(byId.get('current')!.x, byId.get('current')!.y))
    .toBeGreaterThan(Math.hypot(byId.get('old')!.x, byId.get('old')!.y));
});

it('uses exact river routes, distinct record multiplicity, and explicit direction without changing edge identity', () => {
  const edges = [
    { id: 'a', source: 'one', target: 'two', predicate: 'SUPPORTS', river_route_id: '["community","one","two"]', river_peer_ids: ['b'] },
    { id: 'b', source: 'three', target: 'four', predicate: 'SUPPORTS', river_route_id: '["community","one","two"]', river_peer_ids: ['a'] },
    { id: 'c', source: 'four', target: 'five', predicate: 'SUPPORTS', river_route_id: '["entity","four"]', river_peer_ids: ['b'] },
  ];
  expect(relationshipRiverGroups(edges)).toEqual(new Map([
    ['a', '["community","one","two"]'], ['b', '["community","one","two"]'],
  ]));
  const single = galaxyRelationshipWidth({ id: 'single', source: 'a', target: 'b', predicate: 'RELATES', visual_width: 1 });
  const multiple = galaxyRelationshipWidth({ id: 'multiple', source: 'a', target: 'b', predicate: 'RELATES',
    visual_width: 1, underlying_edge_ids: ['one', 'one', 'two'], properties: { supportingEpisodeUuids: ['k1', 'k2', 'k3'] } });
  expect(multiple).toBeGreaterThan(single);
  expect(multiple).toBeLessThanOrEqual(6);
  expect(galaxyRelationshipDirected({ id: 'directed', source: 'a', target: 'b', predicate: 'RELATES' })).toBe(true);
  expect(galaxyRelationshipDirected({ id: 'undirected', source: 'a', target: 'b', predicate: 'RELATES', directed: false })).toBe(false);
  expect(galaxyRelationshipDirected({ id: 'legacy-undirected', source: 'a', target: 'b', predicate: 'RELATES',
    properties: { directed: false } })).toBe(false);
});
