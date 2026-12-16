/**
 * Entity: Project Knowledge Graph
 * Relationship: Groups real directed relationships by planar heading and shared endpoint, preserving distinct Jev weights and routing around the knowledge opening.
 */

import { CubicBezierCurve3, Curve, QuadraticBezierCurve3, Vector3 } from 'three';

type Endpoint = { node: { id: string; radius: number }; mesh: { position: Vector3 } };
type RoutedLink = { id: string; from: Endpoint; to: Endpoint; color: string; width: number;
  planeBend: number; arrowLength: number; records: string[] };
type Heading<T> = { link: T; hub: Endpoint; branch: Endpoint; incoming: boolean; direction: Vector3;
  length: number; clearance: number; midpoint: Vector3 };
type RiverTrunk<T> = { members: T[]; incoming: boolean; leader: T; path: Vector3[];
  junction: Vector3; tangent: Vector3; heading: Vector3; width: number };
export type RiverRouteCache = Map<string, { signature: string; trunks: RiverTrunk<string>[] }>;

export function sharedRelationshipWidth(links: readonly Pick<RoutedLink, 'records' | 'width'>[]) {
  const weights = new Map<string, number>();
  for (const link of links) for (const id of link.records) weights.set(id, Math.max(weights.get(id) ?? 0, link.width));
  return Math.hypot(...weights.values());
}

function chordClearance(a: Vector3, b: Vector3): number {
  const dx = b.x - a.x, dy = b.y - a.y;
  const t = Math.max(0, Math.min(1, -(a.x * dx + a.y * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(a.x + t * dx, a.y + t * dy);
}

function entersOpening(path: Curve<Vector3>, radius: number): boolean {
  if (radius <= 0) return false;
  let a = path.getPoint(0), b = new Vector3();
  for (let i = 1; i <= 16; i++) {
    path.getPoint(i / 16, b);
    if (chordClearance(a, b) < radius) return true;
    [a, b] = [b, a];
  }
  return false;
}

// Line2 paints chords between samples. Even samples exactly on the circle
// otherwise cut inside it. Intersect the supporting tangents of those samples.
export function clearSampledOpening(points: Vector3[], radius: number) {
  for (let i = points.length - 1; i > 0; i--) {
    const a = points[i - 1], b = points[i];
    if (chordClearance(a, b) >= radius - 1e-8 || Math.min(Math.hypot(a.x, a.y), Math.hypot(b.x, b.y)) < radius - 1e-8) continue;
    const angle = Math.atan2(a.y, a.x);
    const turn = Math.atan2(a.x * b.y - a.y * b.x, a.x * b.x + a.y * b.y);
    const steps = Math.max(1, Math.ceil(Math.abs(turn) / (Math.PI / 2)));
    const outer = radius / Math.cos(turn / (2 * steps));
    const bends: Vector3[] = [];
    for (let j = 0; j < steps; j++) {
      const t = (j + 0.5) / steps, heading = angle + turn * t;
      bends.push(new Vector3(outer * Math.cos(heading), outer * Math.sin(heading), a.z + (b.z - a.z) * t));
    }
    points.splice(i, 0, ...bends);
  }
}

// b04d65454 accepted compatible fans out to the 0.72 cosine. Keep the
// later planar scale and midpoint checks so depth can't manufacture a match.
const SHARED_HEADING = 0.72;
const COMPATIBLE = 0.5;

// Holten and van Wijk's angle, scale and midpoint compatibility. The signed
// angle separates opposite flows. A common directed endpoint supplies the
// strongest possible topological compatibility in Selassie, Heller and Heer.
function compatibility<T>(a: Heading<T>, b: Heading<T>): number {
  const angle = a.direction.dot(b.direction);
  if (angle < SHARED_HEADING) return 0;
  const mean = (a.length + b.length) / 2;
  const scale = 2 / (mean / Math.min(a.length, b.length) + Math.max(a.length, b.length) / mean);
  return angle * scale * mean / (mean + a.midpoint.distanceTo(b.midpoint));
}

function planTrunks<T extends RoutedLink>(links: readonly T[], opening: number) {
  const hubs = new Map<string, Heading<T>[]>();
  for (const link of links) for (const incoming of [false, true]) {
    const hub = incoming ? link.to : link.from, branch = incoming ? link.from : link.to;
    const delta = branch.mesh.position.clone().sub(hub.mesh.position);
    // Acquisition height controls the slope, never the Top heading or span.
    delta.z = 0;
    const length = delta.length(), clearance = length - hub.node.radius - branch.node.radius;
    if (clearance < 22) continue;
    const key = JSON.stringify([hub.node.id, link.color, incoming]);
    const group = hubs.get(key) ?? [];
    group.push({ link, hub, branch, incoming, direction: delta.normalize(), length, clearance,
      midpoint: hub.mesh.position.clone().lerp(branch.mesh.position, 0.5).setZ(0) });
    hubs.set(key, group);
  }
  // Recover the saved longest-compatible-stretch selection from 00e0d8e1a.
  // Each real relationship can enter only one trunk, at either end.
  const candidates = [...hubs.values()].flatMap(group => group.flatMap(seed => {
    const peers = group.filter(peer => compatibility(seed, peer) >= COMPATIBLE);
    if (peers.length < 2) return [];
    return [{ peers, score: Math.min(...peers.map(peer => peer.clearance)) * Math.sqrt(peers.length) }];
  })).sort((a, b) => b.score - a.score || a.peers[0].link.id.localeCompare(b.peers[0].link.id));
  const used = new Set<string>();
  const trunks: RiverTrunk<T>[] = [];
  for (const { peers } of candidates) {
    const compatible: Heading<T>[] = [];
    for (const peer of peers) if (!used.has(peer.link.id) && compatible.every(other => compatibility(other, peer) >= COMPATIBLE)) compatible.push(peer);
    if (new Set(compatible.map(peer => peer.branch.node.id)).size < 2) continue;
    const { hub, incoming } = compatible[0];
    const heading = new Vector3();
    for (const peer of compatible) heading.addScaledVector(peer.direction, peer.link.width);
    heading.normalize();
    // One shared stretch per heading at this endpoint. Keep otherwise
    // incompatible connections as their original individual curves.
    if (trunks.some(trunk => trunk.incoming === incoming && trunk.leader.color === compatible[0].link.color
      && (incoming ? trunk.leader.to : trunk.leader.from).node.id === hub.node.id
      && trunk.heading.dot(heading) >= SHARED_HEADING)) continue;
    const reach = Math.min(...compatible.map(peer => peer.clearance * peer.direction.dot(heading))) * 0.63;
    if (reach < 11) continue;
    const members = compatible.map(peer => peer.link);
    const leader = members.reduce((best, link) => link.width > best.width ? link : best);
    const inner = hub.mesh.position.clone().addScaledVector(heading, hub.node.radius + (incoming ? leader.arrowLength : 0));
    const junction = inner.clone().addScaledVector(heading, reach);
    const slope = compatible.reduce((sum, peer) =>
      sum + (peer.branch.mesh.position.z - hub.mesh.position.z) / peer.length, 0) / compatible.length;
    junction.z += reach * slope;
    const bend = members.reduce((sum, link) => sum + (incoming ? -link.planeBend : link.planeBend), 0) / members.length;
    const outward = Math.sign(inner.y * heading.x - inner.x * heading.y);
    const control = inner.clone().lerp(junction, 0.63).addScaledVector(new Vector3(-heading.y, heading.x, 0),
      reach * (opening && outward ? outward * Math.min(.22, Math.max(.08, Math.abs(bend))) : Math.max(-.38, Math.min(.38, bend))));
    const curve = new CubicBezierCurve3(inner, inner.clone().lerp(junction, 0.28), control, junction);
    const tangent = junction.clone().sub(control).normalize();
    if (entersOpening(curve, opening) || compatible.some(peer => {
      const branch = peer.branch.mesh.position;
      return entersOpening(branchCurve(branch, junction, tangent, incoming), opening);
    })) continue;
    for (const link of members) used.add(link.id);
    trunks.push({ members, incoming, leader, junction, tangent, heading, path: curve.getPoints(24),
      width: sharedRelationshipWidth(members) });
  }
  return trunks;
}

/** Only routes sharing a departure or an arrival of the same color can compete. */
export function selectRiverTrunks<T extends RoutedLink>(links: readonly T[], opening: number, cache: RiverRouteCache = new Map()) {
  const ends = (link: T) => [JSON.stringify([link.color, 'from', link.from.node.id]), JSON.stringify([link.color, 'to', link.to.node.id])];
  const adjacent = new Map<string, T[]>();
  const byId = new Map(links.map(link => [link.id, link]));
  for (const link of links) for (const end of ends(link)) {
    const neighbours = adjacent.get(end);
    if (neighbours) neighbours.push(link);
    else adjacent.set(end, [link]);
  }
  const visited = new Set<string>(), activeKeys = new Set<string>();
  const result: RiverTrunk<T>[] = [];
  for (const link of links) {
    if (visited.has(link.id)) continue;
    const component = [link];
    visited.add(link.id);
    for (let i = 0; i < component.length; i++) for (const end of ends(component[i])) {
      for (const peer of adjacent.get(end) ?? []) if (!visited.has(peer.id)) {
        visited.add(peer.id);
        component.push(peer);
      }
      adjacent.delete(end);
    }
    if (component.length < 2) continue;
    component.sort((a, b) => a.id.localeCompare(b.id));
    const key = component[0].id;
    activeKeys.add(key);
    const signature = JSON.stringify([opening, component.map(edge => [edge.id, edge.from.node.id, edge.to.node.id,
      edge.from.mesh.position.toArray(), edge.to.mesh.position.toArray(), edge.from.node.radius, edge.to.node.radius,
      edge.color, edge.width, edge.arrowLength, edge.planeBend, edge.records])]);
    const prior = cache.get(key);
    if (prior?.signature === signature) {
      for (const trunk of prior.trunks) result.push({ ...trunk, members: trunk.members.map(id => byId.get(id)!), leader: byId.get(trunk.leader)! });
    } else {
      const trunks = planTrunks(component, opening);
      cache.set(key, { signature, trunks: trunks.map(trunk => ({ ...trunk, members: trunk.members.map(edge => edge.id), leader: trunk.leader.id })) });
      result.push(...trunks);
    }
  }
  for (const key of cache.keys()) if (!activeKeys.has(key)) cache.delete(key);
  return result;
}

export function branchCurve(branch: Vector3, junction: Vector3, tangent: Vector3, incoming: boolean) {
  const a = incoming ? branch : junction, b = incoming ? junction : branch;
  const planar = Math.hypot(a.x - b.x, a.y - b.y);
  const lead = junction.clone().addScaledVector(tangent, planar * 0.42 / (Math.hypot(tangent.x, tangent.y) || 1));
  return new CubicBezierCurve3(a, incoming ? a.clone().lerp(b, 0.32) : lead,
    incoming ? lead : a.clone().lerp(b, 0.68), b);
}

// Preserve the common stroke through the trunk, then meet its widest
// outgoing branch at the split. Width changes, never the relationship opacity.
export function riverWidthAt(fraction: number, trunkWidth: number, branchWidth: number) {
  const t = Math.max(0, Math.min(1, (fraction - 0.6) / 0.4));
  return trunkWidth + (branchWidth - trunkWidth) * t * t * (3 - 2 * t);
}

/** The shortest smooth XY detour past the opening is tangent, circular arc, tangent. */
export function routeAroundOpening(curve: QuadraticBezierCurve3, opening: number): Curve<Vector3> {
  if (!entersOpening(curve, opening)) return curve;
  const a = curve.v0, b = curve.v2;
  const ra = Math.hypot(a.x, a.y), rb = Math.hypot(b.x, b.y);
  if (Math.min(ra, rb) < opening) return curve;
  const delta = Math.atan2(a.x * b.y - a.y * b.x, a.x * b.x + a.y * b.y);
  const sign = delta < 0 ? -1 : 1;
  const offsetA = Math.acos(opening / ra), offsetB = Math.acos(opening / rb);
  const arcAngle = Math.abs(delta) - offsetA - offsetB;
  if (arcAngle <= 0) {
    // The chord clears the circle, only the authored bend crossed it. Keep the
    // control point on the exterior side of the chord's supporting tangent.
    const dx = b.x - a.x, dy = b.y - a.y;
    const t = Math.max(0, Math.min(1, -(a.x * dx + a.y * dy) / (dx * dx + dy * dy || 1)));
    const normal = new Vector3(a.x + t * dx, a.y + t * dy, 0).normalize();
    const control = curve.v1.clone().addScaledVector(normal, Math.max(0, opening - curve.v1.dot(normal)));
    return new QuadraticBezierCurve3(a, control, b);
  }
  const start = Math.atan2(a.y, a.x) + sign * offsetA;
  const end = start + sign * arcAngle;
  const first = Math.sqrt(Math.max(0, ra * ra - opening * opening));
  const last = Math.sqrt(Math.max(0, rb * rb - opening * opening));
  const arc = opening * arcAngle, total = first + arc + last;
  const tangentA = new Vector3(opening * Math.cos(start), opening * Math.sin(start), 0);
  const tangentB = new Vector3(opening * Math.cos(end), opening * Math.sin(end), 0);
  return new class extends Curve<Vector3> {
    constructor() { super(); }
    getPoint(t: number, target = new Vector3()) {
      const travel = t * total;
      if (travel < first) target.lerpVectors(a, tangentA, travel / first);
      else if (travel <= first + arc) {
        const angle = start + sign * (travel - first) / opening;
        target.set(opening * Math.cos(angle), opening * Math.sin(angle), 0);
      } else target.lerpVectors(tangentB, b, last ? (travel - first - arc) / last : 1);
      target.z = a.z + t * (b.z - a.z);
      return target;
    }
    getPointAt(t: number, target?: Vector3) { return this.getPoint(t, target); }
    getLength() { return Math.hypot(total, b.z - a.z); }
  }();
}
