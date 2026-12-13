/**
 * Entity: Project Knowledge Graph
 * Relationship: This file verifies radial knowledge clearance, planar Jev force inputs, and execution-layer independence.
 */

import { expect, it } from 'vitest';
import {
  createSpatialLayout, galaxyRelationshipDirected, knowledgeFunnelTargets, KNOWLEDGE_INNER_RADIUS,
  type GraphDepthScene,
} from './knowledgeGraphSpatialLayout';

it('guides the existing knowledge into a spiral around the black hole and preserves real edges and depths', () => {
  const nodes = Array.from({ length: 30 }, (_, index) => ({ id: `n${index}`, label: `Node ${index}`, radius: 3 }));
  const knowledgeDepth = new Map(nodes.map((node, index) => [node.id, -index]));
  const links = nodes.slice(1).map((node, index) => ({ id: `edge${index}`, source: nodes[index].id,
    target: node.id, predicate: 'RELATES', relationship_strength: .6, spring_strength: .2, rest_length: 15 }));
  const scene: GraphDepthScene = { nodes, links, knowledgeDepth, spiral: true };
  const targets = knowledgeFunnelTargets(scene);
  expect(targets.size).toBe(nodes.length);
  const radii = [...targets.values()].map(target => Math.hypot(target.x, target.y));
  expect(Math.min(...radii)).toBeGreaterThan(KNOWLEDGE_INNER_RADIUS);
  expect(Math.max(...radii) - Math.min(...radii)).toBeGreaterThan(10);
  const layout = createSpatialLayout(scene);
  layout.simulation.tick(100);
  expect(layout.nodes).toHaveLength(nodes.length);
  expect(layout.links).toHaveLength(links.length);
  for (const node of layout.nodes) {
    expect(node.z).toBe(knowledgeDepth.get(node.id));
    expect(Math.hypot(node.x, node.y)).toBeGreaterThanOrEqual(KNOWLEDGE_INNER_RADIUS + node.radius);
  }
});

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

it('excludes worker contributions from both drawable relationships and knowledge physics', () => {
  const scene: GraphDepthScene = { nodes: [
    { id: 'magnetic', label: 'Magnetic', layout_anchor: { x: 0, y: 0, radius: 32, collisionRadius: 39 } },
    { id: 'worker', label: 'Worker', layout_anchor: { x: 48, y: -30, radius: 9 } },
    { id: 'subject', label: 'Subject', radius: 3, x: 2, y: 0 },
  ], links: [{ id: 'contribution', source: 'worker', target: 'subject', predicate: 'CONTRIBUTED_TO', layer: 'agentgraph',
    spring_strength: 1 }], knowledgeDepth: new Map([['subject', -10]]) };
  const { nodes, links, simulation } = createSpatialLayout(scene, new Map([['worker', { x: 100, y: 90, z: 80 }]]));
  simulation.tick(100);
  expect(nodes[0]).toMatchObject({ x: 0, y: 0, z: 0, radius: 32 });
  expect(nodes[1]).toMatchObject({ x: 48, y: -30, z: 0, radius: 9 });
  const isolated = createSpatialLayout({ nodes: [scene.nodes[2]], links: [], knowledgeDepth: scene.knowledgeDepth });
  isolated.simulation.tick(100);
  expect(nodes[2]).toMatchObject({ x: isolated.nodes[0].x, y: isolated.nodes[0].y, z: isolated.nodes[0].z });
  expect(simulation.nodes().map((node: { id: string }) => node.id)).toEqual(['subject']);
  expect(simulation.force('links').links()).toEqual([]);
  expect(links).toEqual([]);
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

it('keeps chronological knowledge outside the opening without changing signal depths', () => {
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
  expect(simulation.numDimensions()).toBe(2);
  simulation.tick(110);
  expect(nodes.map(node => node.z)).toEqual([-96, -48, 0]);
  expect(nodes.every(node => Math.hypot(node.x, node.y) >= targets.get(node.id)!.minimumRadius - 0.001)).toBe(true);
  const byId = new Map(nodes.map(node => [node.id, node]));
  expect(byId.get('current')!.z).toBeGreaterThan(byId.get('middle')!.z);
  expect(byId.get('middle')!.z).toBeGreaterThan(byId.get('old')!.z);
  expect(Math.hypot(byId.get('current')!.x, byId.get('current')!.y))
    .toBeGreaterThan(Math.hypot(byId.get('old')!.x, byId.get('old')!.y));
  const displaced = createSpatialLayout(scene, new Map([['current', { x: 0, y: 0, z: -70 }]]));
  displaced.simulation.tick();
  const current = displaced.nodes.find(node => node.id === 'current')!;
  expect(Math.hypot(current.x, current.y)).toBeGreaterThanOrEqual(targets.get('current')!.minimumRadius - 0.001);
  expect(current.z).toBe(0);
});

it('places a shared hub inward with branches spaced by the supplied Jev distances', () => {
  const scene: GraphDepthScene = {
    nodes: ['hub', 'near', 'far'].map(id => ({ id, label: id })),
    links: [
      { id: 'near-link', source: 'hub', target: 'near', predicate: 'RELATES', relationship_strength: 0.9,
        spring_strength: 0.25, rest_length: 14 },
      { id: 'far-link', source: 'hub', target: 'far', predicate: 'RELATES', relationship_strength: 0.3,
        spring_strength: 0.04, rest_length: 35 },
    ],
    knowledgeDepth: new Map([['hub', -6], ['near', -6], ['far', -6]]),
  };
  const layout = createSpatialLayout(scene);
  const [hub, near, far] = layout.nodes;
  const radius = (node: typeof hub) => Math.hypot(node.x, node.y);
  expect(radius(hub)).toBeLessThan(radius(near));
  expect(radius(near)).toBeLessThan(radius(far));
  expect(layout.links.map(link => layout.simulation.force('links').distance()(link))).toEqual([14, 35]);
  expect(layout.links.map(link => layout.simulation.force('links').strength()(link))).toEqual([0.25, 0.04]);
});

it('preserves explicit relationship direction', () => {
  expect(galaxyRelationshipDirected({ id: 'directed', source: 'a', target: 'b', predicate: 'RELATES' })).toBe(true);
  expect(galaxyRelationshipDirected({ id: 'undirected', source: 'a', target: 'b', predicate: 'RELATES', directed: false })).toBe(false);
  expect(galaxyRelationshipDirected({ id: 'legacy-undirected', source: 'a', target: 'b', predicate: 'RELATES',
    properties: { directed: false } })).toBe(false);
});

it('settles local additions by their strongest known link and pins distant settled knowledge exactly', () => {
  const nodes = ['strong', 'weak', 'far', 'far-peer', 'isolated'].map(id => ({ id, label: id, radius: 3 }));
  const relation = (id: string, source: string, target: string, weight: number, distance: number) => ({
    id, source, target, predicate: 'RELATES', layer: 'thinkgraph', relationship_strength: weight, spring_strength: weight / 3, rest_length: distance,
  });
  const before = { nodes, links: [relation('local', 'strong', 'weak', .6, 23), relation('remote', 'far', 'far-peer', .7, 21)],
    knowledgeDepth: new Map(nodes.map(node => [node.id, -20])) };
  const previous = new Map(nodes.map((node, i) => [node.id, { x: 110 + 10 * i, y: i * 18, z: -20 }]));
  const after = { nodes: [...nodes, { id: 'entry', label: 'Entry', radius: 3 }],
    links: [...before.links, relation('high', 'entry', 'strong', .9, 16), relation('low', 'entry', 'weak', .2, 34)],
    knowledgeDepth: new Map([...before.knowledgeDepth, ['entry', -3]]) };
  const layout = createSpatialLayout(after, previous, before);
  const entry = layout.nodes.find(node => node.id === 'entry')!, strong = previous.get('strong')!;
  expect(Math.hypot(entry.x - strong.x, entry.y - strong.y)).toBeCloseTo(16);
  expect(entry.z).toBe(-3);
  layout.simulation.tick(110);
  for (const id of ['far', 'far-peer', 'isolated']) expect(layout.nodes.find(node => node.id === id)).toMatchObject(previous.get(id)!);
});
