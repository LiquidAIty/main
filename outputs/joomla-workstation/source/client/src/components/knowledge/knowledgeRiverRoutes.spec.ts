/**
 * Entity: Project Knowledge Graph
 * Relationship: Verifies directional river membership, distinct record weights, route reuse and clearance around the central opening.
 */
import { QuadraticBezierCurve3, Vector3 } from 'three';
import { expect, it } from 'vitest';
import { branchCurve, clearSampledOpening, routeAroundOpening, selectRiverTrunks, type RiverRouteCache } from './knowledgeRiverRoutes';

const end = (id: string, x: number, y: number) => ({ node: { id, radius: 3 }, mesh: { position: new Vector3(x, y, 0) } });
const edge = (id: string, from: ReturnType<typeof end>, to: ReturnType<typeof end>, width = 1, records = [id]) =>
  ({ id, from, to, color: 'aqua', width, records, planeBend: .1, arrowLength: 3 });

it('merges compatible arrivals once and preserves exact source, target and distinct relationship weights', () => {
  const hub = end('hub', 140, 0), a = end('a', 140, 64), b = end('b', 149, 62);
  const inputs = [edge('a-hub', a, hub, 2, ['shared', 'a']), edge('b-hub', b, hub, 1, ['shared', 'b']),
    edge('reverse', hub, a), edge('far', end('far', 155, 420), hub),
    edge('disjoint', end('c', 138, 65), end('d', 139, 2))];
  const before = inputs.map(e => [e.from.mesh.position.toArray(), e.to.mesh.position.toArray()]);
  const groups = selectRiverTrunks(inputs, 82);
  expect(groups).toHaveLength(1);
  expect(groups[0].incoming).toBe(true);
  expect(groups[0].members.map(x => x.id)).toEqual(['a-hub', 'b-hub']);
  expect(groups[0].width).toBeCloseTo(Math.hypot(2, 2, 1));
  const branch = branchCurve(a.mesh.position, groups[0].junction, groups[0].tangent, true);
  expect(branch.getTangent(1).dot(groups[0].tangent)).toBeCloseTo(-1);
  expect(inputs.map(e => [e.from.mesh.position.toArray(), e.to.mesh.position.toArray()])).toEqual(before);
});

it('reuses a distant river after a local endpoint moves and removes filtered members', () => {
  const h1 = end('h1', 130, 0), h2 = end('h2', -160, 0);
  const links = [edge('a', h1, end('a1', 130, 70)), edge('b', h1, end('b1', 138, 70)),
    edge('c', h2, end('c1', -150, 65)), edge('d', h2, end('d1', -155, 69))];
  const cache: RiverRouteCache = new Map();
  const first = selectRiverTrunks(links, 82, cache);
  links[0].to.mesh.position.x += 2;
  const second = selectRiverTrunks(links, 82, cache);
  expect(second.find(group => group.leader.from === h2)?.path).toBe(first.find(group => group.leader.from === h2)?.path);
  expect(second.find(group => group.leader.from === h1)?.path).not.toBe(first.find(group => group.leader.from === h1)?.path);
  expect(selectRiverTrunks(links.slice(1), 82, cache).flatMap(group => group.members.map(member => member.id))).toEqual(['c', 'd']);
});

it('routes the displayed segments outside the opening while preserving chronological endpoints', () => {
  const a = new Vector3(-126, 0, -60), b = new Vector3(113, 8, -10);
  const curve = new QuadraticBezierCurve3(a, new Vector3(1, 4, -30), b);
  const path = routeAroundOpening(curve, 82);
  expect(path.getPoint(0).distanceTo(a)).toBeLessThan(1e-8);
  expect(path.getPoint(1).distanceTo(b)).toBeLessThan(1e-8);
  const points = path.getSpacedPoints(24);
  clearSampledOpening(points, 82);
  for (let i = 1; i < points.length; i++) {
    const p = points[i - 1], q = points[i], dx = q.x - p.x, dy = q.y - p.y;
    const t = Math.max(0, Math.min(1, -(p.x * dx + p.y * dy) / (dx * dx + dy * dy)));
    expect(Math.hypot(p.x + t * dx, p.y + t * dy)).toBeGreaterThanOrEqual(82 - 1e-7);
  }
  const clear = new QuadraticBezierCurve3(new Vector3(100, 0, 0), new Vector3(120, 15, -4), new Vector3(100, 40, -9));
  expect(routeAroundOpening(clear, 82)).toBe(clear);
});
