/**
 * Entity: Project Knowledge Graph
 * Relationship: Renders the constellation layout and historical knowledge depth with shared relationship trunks and 3D picking.
 */

import {
  AmbientLight, BackSide, Box3, BufferGeometry, CanvasTexture, Color, ConeGeometry,
  DirectionalLight, Group, InstancedBufferAttribute, Mesh, MeshBasicMaterial, MeshPhongMaterial,
  PerspectiveCamera, QuadraticBezierCurve3, Quaternion, Raycaster, Scene, SphereGeometry, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { CODE_GRAPH_LAYER_COLOR, DEFAULT_SOLARPUNK_COLORS } from './knowledgeGraphProjection';
import { galaxyDepthOpacity, KNOWLEDGE_SURFACE_Z, type KnowledgePresentation } from './knowledgeRange';
import {
  MAGNETIC_HORIZON_COLOR, MAGNETIC_HORIZON_RATIO,
} from './MagneticGraphActivity';
import type { GraphActivityPoint, GraphActivityPositions } from './MagneticGraphActivity';
import {
  createSpatialLayout, galaxyRelationshipDirected, galaxyRelationshipWidth, spatialLayoutChanges,
  type GalaxyLink, type GraphDepthScene, type SpatialNode,
} from './knowledgeGraphSpatialLayout';

type Focus = { node: string | null; edge: string | null; labels: boolean; font?: number; labelDensity?: number };
export type GalaxyPerspective = 'top' | 'side';
type Callbacks = { node: (id: string) => void; edge: (id: string, choices?: string[]) => void; clear: () => void;
  camera?: (perspective: GalaxyPerspective | null) => void };
const KNOWLEDGE_MATERIAL_EXTENT = 1.12;

const MAGNETIC_CLEARANCE_PLANE = 36;
const MAGNETIC_CLEARANCE_HEIGHT = 24;
function magneticClearanceAtHeight(z: number, padding = 0) {
  // Use the largest ellipsoid semiaxis ratio to conservatively clear a rendered sphere.
  const scale = 1 + padding / MAGNETIC_CLEARANCE_HEIGHT;
  return MAGNETIC_CLEARANCE_PLANE * scale * Math.sqrt(Math.max(0, 1 - (z / (MAGNETIC_CLEARANCE_HEIGHT * scale)) ** 2));
}

export function createKnowledgeGraphWebGL(canvas: HTMLCanvasElement, labelCanvas: HTMLCanvasElement, callbacks: Callbacks) {
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const graph = new Scene();
  const content = new Group();
  graph.add(content, new AmbientLight(0xb5d8e0, 1.25));
  const light = new DirectionalLight(0xe2f3ff, 1.65);
  light.position.set(-120, 160, 180);
  graph.add(light);
  const camera = new PerspectiveCamera(34, 1, 0.1, 4000);
  const top = new Vector3(0, -0.000001, 1).normalize();
  const side = new Vector3(0, -1, 0);
  camera.up.set(0, 0, 1);
  camera.position.copy(top).multiplyScalar(110);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false;
  controls.zoomSpeed = 0.75;

  const sphere = new SphereGeometry(1, 14, 10);
  const cone = new ConeGeometry(1, 1, 9);
  const up = new Vector3(0, 1, 0);
  const orbitFrame = new Quaternion().setFromUnitVectors(camera.up, up);
  const worldFrame = orbitFrame.clone().invert();
  const scratch = new Vector3();
  const cameraRotation = new Quaternion();
  const curve = new QuadraticBezierCurve3();
  const perpendicular = new Vector3();
  const raycaster = new Raycaster();
  const pointer = new Vector2();
  const segmentStart = new Vector3();
  const segmentEnd = new Vector3();
  const activityPoint = new Vector3();
  const labelCtx = labelCanvas.getContext('2d');
  const box = new Box3();
  const knowledgeTextures = new Map<string, CanvasTexture>();
  const prefersReducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

  type MeshShape = Mesh<BufferGeometry, MeshPhongMaterial | MeshBasicMaterial>;
  type VisibleNode = { node: SpatialNode; mesh: MeshShape; rim: Mesh<BufferGeometry, MeshBasicMaterial> | null };
  type VisibleLink = { id: string; from: VisibleNode; to: VisibleNode; width: number; paintWidth: number; line: Line2;
    color: string; bend: number; planeBend: number; arrow: Mesh<BufferGeometry, MeshBasicMaterial>;
    directed: boolean; weight?: number; feeder?: Line2; feederPath: Vector3[]; drawOutlet: boolean; choices?: string[]; members: NonNullable<GalaxyLink['members']>; availability: number; records: Set<string>;
    branch?: Vector3; river?: Parameters<Window['EngraphisGraph']['relationshipRiverCurvature']>[1];
    path: Vector3[]; drawable: boolean; hasArrow: boolean };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  type River = { line: Line2; path: Vector3[]; members: VisibleLink[]; width: number };
  const rivers: River[] = [];
  const adjacency = new Map<string, Set<string>>();
  const topVisible = (node: SpatialNode) => perspective !== 'top' || !knowledge?.topSurface
    || Boolean(node.layout_anchor) || knowledge.topSurface.has(node.id);
  let riversDirty = false;
  let knowledge: KnowledgePresentation | null = null;
  let layout: ReturnType<typeof createSpatialLayout> | null = null;
  let layoutScene: GraphDepthScene | null = null;
  let frame = 0, layoutStart = 0, ticks = 0, width = 0, height = 0;
  let active = true, settling = false, fitted = false, fittedKnowledge = false, disposed = false, refitOnSettle = false;
  let surfaceCamera: GraphDepthScene['surfaceCamera'];
  let transition: { start: number; angle: Quaternion; initial: Vector3; distance: number;
    startZ: number; targetZ: number } | null = null;
  let perspective: GalaxyPerspective | null = 'top';
  let cameraExplored = false;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let coreAnchor: SpatialNode['layout_anchor'];
  let corePaint: { id: string; horizon: Mesh<BufferGeometry, MeshBasicMaterial>;
    rim: Mesh<BufferGeometry, MeshBasicMaterial> } | null = null;
  let coordinating = false;
  let down: { x: number; y: number } | null = null;

  function material(color: string) {
    return new MeshPhongMaterial({ color: new Color(color), emissive: color, emissiveIntensity: 0.12,
      specular: '#bdebf3', shininess: 30, transparent: true });
  }
  function knowledgeMaterial(node: SpatialNode, fallback: string) {
    if (node.material_kind !== 'joined-cyber' || !node.material_role) return material(fallback);
    const key = JSON.stringify([node.material_role, node.material_blue, node.material_orange, node.material_surface,
      node.material_code_present]);
    let texture = knowledgeTextures.get(key);
    if (!texture) {
      const artwork = document.createElement('canvas');
      artwork.width = artwork.height = 256;
      const ctx = artwork.getContext('2d');
      if (!ctx || !window.EngraphisGraph.paintKnowledgeMaterial(ctx, 128, 128, 104, node)) return material(fallback);
      texture = new CanvasTexture(artwork);
      texture.colorSpace = SRGBColorSpace;
      knowledgeTextures.set(key, texture);
    }
    // The Engraphis sprite already carries the lighting. Sample it in the projected
    // plane so its thin concentric rings keep their shape on the depth-tested mesh.
    const paint = new MeshBasicMaterial({ transparent: true, toneMapped: false });
    paint.userData.knowledgePaint = true;
    paint.onBeforeCompile = shader => {
      shader.uniforms.knowledgePaint = { value: texture };
      const projection = 'varying vec3 knowledgePoint;\nvarying vec4 knowledgeCenter;\n';
      shader.vertexShader = projection + shader.vertexShader.replace('#include <project_vertex>', `
        #include <project_vertex>
        knowledgePoint = mvPosition.xyz;
        knowledgeCenter = vec4(modelViewMatrix[3].xyz, length(modelViewMatrix[0].xyz));
      `);
      shader.fragmentShader = 'uniform sampler2D knowledgePaint;\n' + projection + shader.fragmentShader.replace(
        '#include <map_fragment>', `
        vec2 onPlane = knowledgePoint.xy * (knowledgeCenter.z / knowledgePoint.z) - knowledgeCenter.xy;
        vec2 materialUV = vec2(0.5) + onPlane * (${KNOWLEDGE_MATERIAL_EXTENT * 104 / 256} / knowledgeCenter.w);
        vec4 pigment = texture2D(knowledgePaint, materialUV);
        if (pigment.a < 0.012) discard;
        diffuseColor *= pigment;
      `);
    };
    return paint;
  }
  function setOpacity(mesh: Mesh<BufferGeometry, MeshPhongMaterial | MeshBasicMaterial>, opacity: number) {
    mesh.material.opacity = opacity;
    mesh.material.depthWrite = opacity > 0.8;
  }
  function clearObjects() {
    for (const child of content.children) {
      if (child instanceof Mesh) child.material.dispose();
      if (child instanceof Line2) child.geometry.dispose();
    }
    content.clear();
    for (const texture of knowledgeTextures.values()) texture.dispose();
    knowledgeTextures.clear();
    rivers.length = 0;
    adjacency.clear();
  }

  function crossesMagneticClearance(a: Vector3, b: Vector3) {
    if (!coreAnchor) return false;
    const x = (a.x - coreAnchor.x) / MAGNETIC_CLEARANCE_PLANE;
    const y = (a.y + coreAnchor.y) / MAGNETIC_CLEARANCE_PLANE;
    const z = a.z / MAGNETIC_CLEARANCE_HEIGHT;
    const dx = (b.x - a.x) / MAGNETIC_CLEARANCE_PLANE, dy = (b.y - a.y) / MAGNETIC_CLEARANCE_PLANE;
    const dz = (b.z - a.z) / MAGNETIC_CLEARANCE_HEIGHT;
    const t = Math.max(0, Math.min(1, -(x * dx + y * dy + z * dz) / (dx * dx + dy * dy + dz * dz || 1)));
    return Math.hypot(x + t * dx, y + t * dy, z + t * dz) < 1.08;
  }

  function overheadMagneticBend(from: SpatialNode, to: SpatialNode) {
    if (!coreAnchor?.curveRadius) return undefined;
    const { x, y, curveRadius: radius } = coreAnchor;
    const dx = to.x - from.x, dy = to.y - from.y;
    const length = Math.hypot(dx, dy);
    if (!length || Math.hypot(from.x - x, from.y - y) < radius || Math.hypot(to.x - x, to.y - y) < radius) return undefined;
    const t = ((x - from.x) * dx + (y - from.y) * dy) / (length * length);
    if (t <= 0 || t >= 1) return undefined;
    const distance = ((x - from.x) * dy - (y - from.y) * dx) / length;
    const clearance = radius - Math.abs(distance);
    if (clearance <= 0) return undefined;
    const side = distance > 0 || (distance === 0 && (dx < 0 || (dx === 0 && dy < 0))) ? -1 : 1;
    return side * Math.min(1.8, clearance / (Math.max(0.1, 2 * t * (1 - t)) * length));
  }

  function writePath(line: Line2, path: Vector3[], startCap: boolean, endCap: boolean) {
    const n = path.length - 1;
    const starts = line.geometry.getAttribute('instanceStart'), ends = line.geometry.getAttribute('instanceEnd');
    if (starts?.count === n && ends?.count === n) {
      for (let i = 0; i < n; i++) {
        starts.setXYZ(i, path[i].x, path[i].y, path[i].z);
        ends.setXYZ(i, path[i + 1].x, path[i + 1].y, path[i + 1].z);
      }
      starts.needsUpdate = true;
      line.geometry.computeBoundingSphere();
    } else {
      line.geometry.dispose();
      line.geometry = new LineGeometry().setPositions(path.flatMap(point => point.toArray()));
      line.geometry.setAttribute('pathCaps', new InstancedBufferAttribute(new Float32Array(n * 2), 2));
    }
    const caps = line.geometry.getAttribute('pathCaps');
    caps.setX(0, startCap ? 1 : 0); caps.setY(n - 1, endCap ? 1 : 0); caps.needsUpdate = true;
  }

  function sampleCurve(path: Vector3[], divisions: number, start = 0, end = 1) {
    path.length = divisions + 1;
    for (let i = 0; i <= divisions; i++) path[i] = curve.getPoint(start + (end - start) * i / divisions, path[i]);
  }

  function updateRivers() {
    for (const river of rivers) river.line.visible = false;
    for (const link of links) {
      link.branch = undefined; link.choices = undefined; link.drawOutlet = true;
      if (link.feeder) link.feeder.visible = false;
    }
    canvas.dataset.bundledRelationships = '0';
    canvas.dataset.meanSharedFraction = '0';
    if (neighbours.size) return;
    adjacency.clear();
    for (const item of links) if (item.availability > 0) {
      for (const [a, b] of [[item.from.node.id, item.to.node.id], [item.to.node.id, item.from.node.id]]) {
        const connected = adjacency.get(a) ?? new Set<string>();
        connected.add(b); adjacency.set(a, connected);
      }
    }
    const routes = links.filter(link => link.availability && link.directed).map(link => {
      const a = link.from.mesh.position, b = link.to.mesh.position;
      const direction = b.clone().sub(a);
      const length = direction.length();
      return { link, direction: direction.normalize(), length, midpoint: a.clone().lerp(b, 0.5) };
    }).filter(({link, length}) => length > link.from.node.radius + link.to.node.radius + 8)
      .sort((a, b) => b.link.width - a.link.width || a.link.id.localeCompare(b.link.id));
    type Route = typeof routes[number];
    const incident = new Map<string, Route[]>();
    for (const route of routes) for (const node of [route.link.from, route.link.to]) {
      const bucket = incident.get(node.node.id) ?? [];
      bucket.push(route); incident.set(node.node.id, bucket);
    }
    const assigned = new Set<VisibleLink>();
    let index = 0, spanSum = 0, bundled = 0;
    for (const seed of routes) {
      const { link, direction, length, midpoint } = seed;
      if (assigned.has(link)) continue;
      const candidates = new Set([...(incident.get(link.from.node.id) ?? []), ...(incident.get(link.to.node.id) ?? [])]);
      for (const neighbor of adjacency.get(link.from.node.id) ?? []) {
        for (const route of incident.get(neighbor) ?? []) candidates.add(route);
      }
      const group = [seed];
      for (const candidate of candidates) {
        const peer = candidate.link;
        if (peer === link || assigned.has(peer) || peer.color !== link.color) continue;
        const shared = peer.from === link.from || peer.to === link.to;
        if (!shared && !(adjacency.get(link.from.node.id)?.has(peer.from.node.id)
          && adjacency.get(link.to.node.id)?.has(peer.to.node.id))) continue;
        const alignment = direction.dot(candidate.direction);
        const scale = Math.min(length, candidate.length) / Math.max(length, candidate.length);
        const spacing = midpoint.distanceTo(candidate.midpoint) / ((length + candidate.length) * 0.5);
        const overlap = 1 - Math.abs(candidate.midpoint.clone().sub(midpoint).dot(direction)) / Math.min(length, candidate.length);
        const weightSimilarity = 1 - 0.25 * Math.abs((peer.weight ?? 0) - (link.weight ?? 0));
        if (alignment < (shared ? 0.35 : 0.76) || scale < 0.37 || spacing > 0.82 || overlap < 0.38) continue;
        if (alignment * Math.sqrt(scale) * weightSimilarity / (1 + spacing) < (shared ? 0.23 : 0.44)) continue;
        group.push(candidate);
      }
      if (group.length < 2) continue;
      const members = group.map(route => route.link);
      const start = new Vector3(), end = new Vector3();
      const weights = new Map<string, number>();
      let total = 0;
      for (const member of members) {
        const influence = member.width;
        total += influence;
        start.addScaledVector(member.from.mesh.position, influence);
        end.addScaledVector(member.to.mesh.position, influence);
        for (const key of member.records) weights.set(key, Math.max(weights.get(key) ?? 0, member.weight ?? 0));
      }
      start.divideScalar(total); end.divideScalar(total);
      const axis = end.clone().sub(start);
      const span = axis.length();
      if (span < 12) continue;
      axis.normalize();
      // Bound the common path by the intersection of the projected intervals.
      let enter = -Infinity, leave = Infinity;
      for (const member of members) {
        enter = Math.max(enter, member.from.mesh.position.clone().sub(start).dot(axis) + member.from.node.radius);
        leave = Math.min(leave, member.to.mesh.position.clone().sub(start).dot(axis) - member.to.node.radius);
      }
      const overlap = leave - enter;
      if (overlap < 0.30 * Math.min(...group.map(route => route.length))) continue;
      const commonOrigin = members.every(member => member.from === link.from);
      const inlet = start.clone().addScaledVector(axis, enter + (commonOrigin ? 0 : overlap * 0.19));
      const outlet = start.clone().addScaledVector(axis, leave - overlap * 0.22);
      if (crossesMagneticClearance(inlet, outlet)) continue;
      const lane = new Vector3(-axis.y, axis.x, 0.32 * (axis.x - axis.y)).normalize();
      if (!lane.lengthSq()) lane.set(Math.sign(axis.z), 0, 0);
      const semanticSum = [...weights.values()].reduce((sum, w) => sum + w, 0);
      const peak = Math.max(...members.map(member => member.width));
      const peakWeight = Math.max(...weights.values(), 0);
      const width = peak * Math.min(3, Math.sqrt(1 + Math.max(0, semanticSum - peakWeight)));
      const control = inlet.clone().lerp(outlet, 0.5)
        .addScaledVector(lane, Math.min(span * 0.14, 24) + width);
      // Each directed corridor bends to its own left; reversing a route reverses its normal.
      if (!commonOrigin) inlet.addScaledVector(lane, width);
      outlet.addScaledVector(lane, width);
      let river = rivers[index++];
      if (!river) {
        const trunk = new Line2(new LineGeometry(), link.line.material.clone());
        trunk.material.onBeforeCompile = link.line.material.onBeforeCompile;
        river = { line: trunk, path: [], members: [], width: 0 };
        rivers.push(river); content.add(trunk);
      }
      river.members = members; river.width = width; river.line.visible = true;
      river.line.material.color.set(link.color);
      river.line.material.opacity = Math.min(0.9, Math.max(...members.map(member => member.line.material.opacity)) * 1.55);
      curve.v0.copy(inlet); curve.v1.copy(control); curve.v2.copy(outlet);
      sampleCurve(river.path, 16); writePath(river.line, river.path, commonOrigin, false);
      const exits = new Map<VisibleNode, VisibleLink>(), entrances = new Set<VisibleNode>();
      for (const member of members) {
        assigned.add(member); member.branch = outlet;
        const exit = exits.get(member.to);
        if (exit) { member.drawOutlet = false; exit.choices!.push(member.id); }
        else { member.choices = [member.id]; exits.set(member.to, member); }
        if (commonOrigin || entrances.has(member.from)) continue;
        entrances.add(member.from);
        if (!member.feeder) {
          member.feeder = new Line2(new LineGeometry(), member.line.material);
          content.add(member.feeder);
        }
        const source = member.from.mesh.position;
        curve.v0.copy(source); curve.v2.copy(inlet);
        curve.v1.copy(inlet).addScaledVector(axis, -source.distanceTo(inlet) * 0.38);
        const clip = Math.min(0.9, member.from.node.radius / Math.max(1, 2 * source.distanceTo(curve.v1)));
        sampleCurve(member.feederPath, 10, clip); writePath(member.feeder, member.feederPath, true, false);
        member.feeder.visible = true;
        member.feeder.userData.choices = members.filter(item => item.from === member.from).map(item => item.id);
      }
      bundled += members.length;
      spanSum += inlet.distanceTo(outlet) / (group.reduce((sum, route) => sum + route.length, 0) / group.length);
    }
    canvas.dataset.bundledRelationships = String(bundled);
    canvas.dataset.meanSharedFraction = index ? (spanSum / index).toFixed(3) : '0';
  }
  function moveObjects() {
    for (const { node, mesh, rim } of nodes) {
      mesh.position.set(node.x, -node.y, node.z);
      rim?.position.copy(mesh.position);
    }
    updateRivers();
    canvas.dataset.rivers = String(rivers.filter(river => river.line.visible).length);
    riversDirty = false;
    for (const link of links) {
      const { from, to, width, line, bend, arrow } = link;
      const a = link.branch ?? from.mesh.position, b = to.mesh.position;
      const length = a.distanceTo(b);
      const overheadBend = overheadMagneticBend(from.node, to.node);
      const planeBend = overheadBend ?? window.EngraphisGraph.relationshipRiverCurvature({ source: from.node, target: to.node }, link.river)
        ?? link.planeBend;
      curve.v0.copy(a);
      curve.v2.copy(b);
      curve.v1.copy(a).lerp(b, 0.5);
      if (planeBend) {
        curve.v1.x -= (b.y - a.y) * planeBend;
        curve.v1.y += (b.x - a.x) * planeBend;
      } else if (bend) {
        perpendicular.subVectors(b, a).cross(up);
        if (perpendicular.lengthSq() < 0.0001) perpendicular.set(1, 0, 0);
        curve.v1.addScaledVector(perpendicular.normalize(), 2 * bend);
      }
      let clearanceBend = 0;
      if (coreAnchor) {
        let nx = a.y - b.y, ny = b.x - a.x;
        const span = Math.hypot(nx, ny);
        if (span) { nx /= span; ny /= span; } else { nx = 1; }
        const side = (curve.v1.x - coreAnchor.x) * nx + (curve.v1.y + coreAnchor.y) * ny;
        if (side < 0 || (side === 0 && (nx < 0 || (nx === 0 && ny < 0)))) {
          nx = -nx; ny = -ny;
        }
        for (let i = 1; i < 24; i++) {
          const t = i / 24;
          curve.getPoint(t, scratch);
          const x = scratch.x - coreAnchor.x, y = scratch.y + coreAnchor.y;
          const allowed = magneticClearanceAtHeight(scratch.z, 2);
          if (x * x + y * y >= allowed * allowed) continue;
          const along = x * nx + y * ny, across = x * ny - y * nx;
          clearanceBend = Math.max(clearanceBend, (Math.sqrt(Math.max(0, allowed * allowed - across * across)) - along) / (2 * t * (1 - t)));
        }
        if (clearanceBend) {
          curve.v1.x += nx * clearanceBend; curve.v1.y += ny * clearanceBend;
        }
      }
      const arrowLength = Math.min(4.6, Math.max(2.8, 1.5 + width));
      link.drawable = link.drawOutlet && length > 0.01;
      link.hasArrow = link.drawOutlet && link.directed && length > (link.branch ? 0 : from.node.radius) + to.node.radius + arrowLength + 0.7;
      let start = 0, end = 1;
      if (link.hasArrow) {
        // Keep the arrow tip outside the target and its base joined to the same curve.
        let low = 0, high = 1;
        for (let i = 0; i < 9; i++) {
          const t = (low + high) / 2;
          if (curve.getPoint(t, scratch).distanceTo(b) > to.node.radius + 0.4) low = t;
          else high = t;
        }
        const tip = (low + high) / 2;
        const tangent = scratch.subVectors(curve.v1, a).lerp(perpendicular.subVectors(b, curve.v1), tip);
        end = Math.max(0, tip - arrowLength / (2 * tangent.length() || 1));
        curve.getPoint(end, perpendicular);
        curve.getPoint(tip, arrow.position);
        scratch.subVectors(arrow.position, perpendicular);
        arrow.scale.y = scratch.length();
        arrow.position.lerp(perpendicular, 0.5);
        arrow.quaternion.setFromUnitVectors(up, scratch.normalize());
        if (!link.branch) start = Math.min(end, from.node.radius / (2 * scratch.copy(curve.v1).sub(a).length() || 1));
      }
      const divisions = clearanceBend ? 24 : planeBend || bend ? 16 : 1;
      link.path.length = divisions + 1;
      for (let i = 0; i <= divisions; i++) {
        link.path[i] = curve.getPoint(start + (end - start) * i / divisions, link.path[i]);
      }
      writePath(line, link.path, !link.branch, true);
      if (link.feeder) link.feeder.visible &&= link.availability > 0;
      const available = link.availability > 0;
      line.visible = available && link.drawable;
      arrow.visible = available && link.hasArrow;
    }
  }

  function pixelsPerUnit(position: Vector3): number {
    const depth = -scratch.copy(position).applyMatrix4(camera.matrixWorldInverse).z;
    return height / (2 * Math.max(camera.near, depth) * Math.tan(camera.fov * Math.PI / 360));
  }

  function sizeStrokes() {
    const screenScale = (point: Vector3) => Math.min(2.1, Math.max(1.2, pixelsPerUnit(point)));
    for (const river of rivers) if (river.line.visible) {
      river.line.material.linewidth = river.width * screenScale(river.path[8]);
    }
    for (const link of links) {
      const visiblePath = link.line.visible ? link.path : link.feeder?.visible ? link.feederPath : null;
      if (visiblePath?.length) {
        const middle = (visiblePath.length - 1) / 2;
        const center = perpendicular.copy(visiblePath[Math.floor(middle)]).lerp(visiblePath[Math.ceil(middle)], 0.5);
        link.line.material.linewidth = link.paintWidth * screenScale(center);
      }
      if (link.arrow.visible) {
        const radius = (0.62 + link.line.material.linewidth * 0.50) / pixelsPerUnit(link.arrow.position);
        link.arrow.scale.x = radius; link.arrow.scale.z = radius;
      }
    }
  }

  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (w <= 0 || h <= 0 || (w === width && h === height)) return;
    width = w; height = h;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h, false);
    const ratio = renderer.getPixelRatio();
    labelCanvas.width = Math.round(w * ratio);
    labelCanvas.height = Math.round(h * ratio);
    labelCtx?.setTransform(ratio, 0, 0, ratio, 0, 0);
    schedule();
  }

  function drawLabels() {
    if (!labelCtx || !width || !height) return;
    labelCtx.clearRect(0, 0, width, height);
    if (!focus.labels) return;
    const font = Math.max(12, focus.font || 13);
    labelCtx.font = `500 ${font}px system-ui`;
    labelCtx.textBaseline = 'middle';
    const reserved: { left: number; right: number; top: number; bottom: number }[] = [];
    for (const { node, mesh } of nodes) {
      if (!node.layout_anchor) continue;
      const radius = Math.max(8, node.radius * pixelsPerUnit(mesh.position));
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) continue;
      const x = (p.x + 1) * width / 2, y = (1 - p.y) * height / 2;
      const half = Math.max(radius, labelCtx.measureText(node.label || '').width / 2 + 4);
      reserved.push({ left: x - half, right: x + half, top: y - radius, bottom: y + radius + font });
    }
    const ordered = [...nodes].sort((a, b) => Number(b.node.id === focus.node) - Number(a.node.id === focus.node)
      || Number(neighbours.has(b.node.id)) - Number(neighbours.has(a.node.id))
      || Math.max(b.node.nodeImportance?.value ?? 0, b.node.visual_jev_weight ?? 0)
      - Math.max(a.node.nodeImportance?.value ?? 0, a.node.visual_jev_weight ?? 0)
      || b.node.radius - a.node.radius);
    const candidates = ordered.flatMap(({ node, mesh }, rank) => {
      if (!mesh.visible) return [];
      const offset = node.radius * pixelsPerUnit(mesh.position);
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) return [];
      return [{ id: node.id, x: (p.x + 1) * width / 2 + offset + 1.6, y: (1 - p.y) * height / 2,
        r: offset, text: node.label || node.id, rank, isHilite: node.id === focus.node, opacity: mesh.material.opacity }];
    });
    const labelLimit = Math.max(1, Math.min(focus.labelDensity || 40, Math.floor(width * height / (font * font * 105))));
    const priority = candidates.filter(candidate => candidate.isHilite || neighbours.has(candidate.id));
    const priorityIds = new Set(priority.map(candidate => candidate.id));
    const bounded = [...priority, ...candidates.filter(candidate => !priorityIds.has(candidate.id))]
      .slice(0, Math.max(labelLimit * 4, priority.length));
    const labels = window.EngraphisGraph.fitEntityLabels(bounded, (x, y) => ({ x, y }),
      text => labelCtx.measureText(text).width, width, height, font + 3, 1, reserved);
    for (const { x, y, text, opacity } of labels.slice(0, labelLimit)) {
      labelCtx.globalAlpha = opacity;
      labelCtx.strokeStyle = '#0b161c'; labelCtx.lineWidth = 3; labelCtx.strokeText(text, x, y);
      labelCtx.fillStyle = '#e0eded'; labelCtx.fillText(text, x, y);
    }
    canvas.dataset.labelsPainted = String(Math.min(labels.length, labelLimit));
    labelCtx.globalAlpha = 1;
  }

  function fit(useSurfaceCenter = false) {
    if (!nodes.length || !width || !height) return;
    const visible = nodes.filter(({ mesh, node }) => mesh.visible || node.layout_anchor);
    if (!visible.length) return;
    transition = null;
    const direction = camera.position.clone().sub(controls.target).normalize();
    box.makeEmpty();
    for (const { mesh, node } of visible) {
      box.expandByPoint(scratch.copy(mesh.position).addScalar(node.radius));
      box.expandByPoint(scratch.copy(mesh.position).addScalar(-node.radius));
    }
    const fromSurface = useSurfaceCenter ? surfaceCamera : undefined;
    const center = fromSurface?.center;
    if (center && Number.isFinite(center.x) && Number.isFinite(center.y)) {
      controls.target.set(center.x, -center.y, 0);
    } else box.getCenter(controls.target);
    camera.position.copy(controls.target).add(direction);
    camera.lookAt(controls.target);
    cameraRotation.copy(camera.quaternion).invert();
    const tangentY = Math.tan(camera.fov * Math.PI / 360) * 0.86;
    const tangentX = tangentY * camera.aspect;
    let distance = 24;
    for (const { mesh, node } of visible) {
      const offset = scratch.copy(mesh.position).sub(controls.target).applyQuaternion(cameraRotation);
      distance = Math.max(distance, offset.z + node.radius + Math.max(
        (Math.abs(offset.x) + node.radius) / tangentX, (Math.abs(offset.y) + node.radius) / tangentY));
    }
    controls.minDistance = Math.max(3, distance * 0.07);
    controls.maxDistance = distance * 3;
    const scaleDistance = fromSurface && Number.isFinite(fromSurface.zoom) && fromSurface.zoom > 0
      ? height / (2 * fromSurface.zoom * Math.tan(camera.fov * Math.PI / 360)) : distance;
    camera.position.copy(controls.target).addScaledVector(direction,
      Math.max(controls.minDistance, Math.min(controls.maxDistance, scaleDistance)));
    camera.far = Math.max(4000, distance * 8);
    camera.updateProjectionMatrix();
    controls.update();
    fitted = true;
    fittedKnowledge ||= visible.some(({ node }) => !node.layout_anchor);
    schedule();
  }

  function sideTargetZ(distance: number) {
    return -0.46 * distance * Math.tan(camera.fov * Math.PI / 360);
  }

  function draw() {
    frame = 0;
    if (disposed || !active || !width || !height) return;
    const began = performance.now();
    if (transition) {
      const t = prefersReducedMotion ? 1 : Math.min(1, (began - transition.start) / 420);
      const eased = t * t * (3 - 2 * t);
      cameraRotation.identity().slerp(transition.angle, eased);
      controls.target.z = transition.startZ + (transition.targetZ - transition.startZ) * eased;
      camera.position.copy(controls.target).addScaledVector(
        scratch.copy(transition.initial).applyQuaternion(cameraRotation), transition.distance);
      controls.update();
      if (t === 1) transition = null;
      else schedule();
    }
    if (settling && layout) {
      const batch = prefersReducedMotion ? 18 : 4;
      for (let i = 0; i < batch && layout.simulation.alpha() >= 0.009 && ticks < 110; i += 1) {
        layout.simulation.tick(); ticks += 1;
        if (performance.now() - began > 8) break;
      }
      moveObjects();
      if (layout.simulation.alpha() < 0.009 || ticks >= 110) {
        settling = false;
        canvas.dataset.settled = 'true';
        canvas.dataset.settleMs = String(Math.round(performance.now() - layoutStart));
        let min = Infinity, max = -Infinity;
        for (const { node } of nodes) { min = Math.min(min, node.z); max = Math.max(max, node.z); }
        canvas.dataset.depth = String(nodes.length ? Math.round((max - min) * 10) / 10 : 0);
        if (refitOnSettle) { refitOnSettle = false; fit(); }
      }
    }
    let depthMoving = false;
    if (knowledge?.depth) {
      let changed = false;
      let deepest = 0;
      for (const { node } of nodes) {
        const target = knowledge.depth.get(node.id);
        if (target === undefined || target === node.z) continue;
        const delta = target - node.z;
        node.z = !fitted || prefersReducedMotion || Math.abs(delta) < 0.15 ? target : node.z + delta * 0.18;
        changed = true;
        depthMoving ||= node.z !== target;
      }
      for (const { node } of nodes) deepest = Math.min(deepest, node.z);
      canvas.dataset.depth = String(Math.round(-deepest * 10) / 10);
      if (changed) { paintFocus(); moveObjects(); }
    }
    if (riversDirty) moveObjects();
    if (!fitted && nodes.length && (!prefersReducedMotion || !settling)) {
      fit();
      refitOnSettle = settling;
    }
    if (!prefersReducedMotion || !settling) {
      camera.updateMatrixWorld();
      sizeStrokes();
      renderer.render(graph, camera);
      drawLabels();
      canvas.dataset.drawMs = String(Math.round((performance.now() - began) * 10) / 10);
      canvas.dataset.drawCalls = String(renderer.info.render.calls);
      canvas.dataset.geometries = String(renderer.info.memory.geometries);
      canvas.dataset.camera = camera.position.toArray().map(value => value.toFixed(3)).join(',');
      const eye = scratch.copy(camera.position).sub(controls.target);
      const angle = Math.atan2(Math.hypot(eye.x, eye.y), Math.abs(eye.z)) * 180 / Math.PI;
      canvas.dataset.overheadAngle = angle.toFixed(1);
      const orientation = angle < 1 && eye.z > 0 ? 'top' : angle > 89 && eye.y < 0 ? 'side' : null;
      if (perspective !== orientation) { perspective = orientation; callbacks.camera?.(orientation); paintFocus(); schedule(); }
      canvas.dataset.zoomRatio = String(controls.maxDistance / Math.max(1, camera.position.distanceTo(controls.target)));
      const diameter = nodes.map(({ node, mesh }) => node.radius * 2 * pixelsPerUnit(mesh.position));
      const strokes = links.filter(link => link.line.visible).map(({ line }) => line.material.linewidth);
      if (knowledge?.depth) {
        const observed = nodes.filter(({ mesh, node }) => mesh.visible && !node.layout_anchor);
        const surface = observed.filter(({ node }) => Math.abs(node.z - KNOWLEDGE_SURFACE_Z) < 1);
        canvas.dataset.visibleKnowledge = String(observed.length);
        canvas.dataset.zRange = observed.length ? [Math.min(...observed.map(item => item.node.z)), Math.max(...observed.map(item => item.node.z))].map(v => v.toFixed(1)).join(',') : '';
        canvas.dataset.visibleDepthLevels = String(new Set(observed.map(({ node }) => Math.round(node.z))).size);
        canvas.dataset.surfaceNodes = String(surface.length);
        canvas.dataset.submergedNodes = String(observed.length - surface.length);
        canvas.dataset.surfaceMinOpacity = surface.length
          ? String(surface.reduce((minimum, { mesh }) => Math.min(minimum, mesh.material.opacity), 1)) : '';
      }
      const selectedNode = nodes.find(({ node }) => node.id === focus.node);
      canvas.dataset.selectedModality = selectedNode?.node.material_role || '';
      canvas.dataset.selectedDepth = selectedNode?.node.z.toFixed(1) ?? '';
      canvas.dataset.selectedOpacity = selectedNode?.mesh.material.opacity.toFixed(2) ?? '';
      if (diameter.length) canvas.dataset.nodePixels = `${Math.min(...diameter).toFixed(1)},${Math.max(...diameter).toFixed(1)}`;
      if (strokes.length) canvas.dataset.linkPixels = `${Math.min(...strokes).toFixed(2)},${Math.max(...strokes).toFixed(2)}`;
    }
    if (settling || depthMoving) schedule();
  }
  function schedule() { if (active && !disposed && !frame) frame = requestAnimationFrame(draw); }

  function updateFocus(next: Focus) {
    focus = next;
    neighbours = new Set(next.node ? [next.node] : []);
    for (const { id, from, to } of links) {
      if (id === next.edge || from.node.id === next.node || to.node.id === next.node) {
        neighbours.add(from.node.id); neighbours.add(to.node.id);
      }
    }
    paintFocus();
    schedule();
  }

  function paintFocus() {
    const depthOpacity = (node: SpatialNode) => knowledge?.depth ? galaxyDepthOpacity(node.z) : 1;
    for (const entry of nodes) {
      const selected = entry.node.id === focus.node;
      const available = knowledge?.nodeOpacity.get(entry.node.id) ?? 1;
      const opacity = available * depthOpacity(entry.node) * (selected ? 1 : neighbours.size && !neighbours.has(entry.node.id) ? 0.19 : 1);
      entry.mesh.visible = available > 0 && !entry.node.layout_anchor && topVisible(entry.node);
      setOpacity(entry.mesh, opacity);
      if (entry.rim) { entry.rim.visible = entry.mesh.visible; setOpacity(entry.rim, opacity * 0.9); }
    }
    for (const link of links) {
      const { id, line, arrow, from, to, color, width, drawable, hasArrow } = link;
      const selected = id === focus.edge;
      const matches = from.node.id === focus.node || to.node.id === focus.node;
      const records = new Set<string>();
      let available = 0;
      for (const member of link.members) {
        const opacity = knowledge?.linkOpacity.get(member.id) ?? 1;
        if (opacity > 0) for (const record of member.records) records.add(record);
        available = Math.max(available, opacity);
      }
      if (!topVisible(from.node) || !topVisible(to.node)) available = 0;
      link.availability = available;
      link.records = records;
      const muted = neighbours.size > 0;
      const emphasis = selected ? 0.96 : matches ? 0.85 : muted ? 0.06 : 0.4;
      const opacity = emphasis * available * Math.min(depthOpacity(from.node), depthOpacity(to.node));
      line.visible = available > 0 && drawable;
      arrow.visible = available > 0 && hasArrow;
      line.material.color.set(color);
      link.paintWidth = width * galaxyRelationshipWidth(records.size);
      line.material.opacity = opacity;
      arrow.material.color.copy(line.material.color);
      setOpacity(arrow, opacity);
    }
    if (corePaint) {
      const opacity = !neighbours.size || neighbours.has(corePaint.id) ? 1 : 0.12;
      setOpacity(corePaint.horizon, opacity);
      setOpacity(corePaint.rim, opacity * (coordinating ? 0.7 : 0.35));
    }
    riversDirty = true;
  }

  function setKnowledgePresentation(value: KnowledgePresentation) {
    knowledge = value;
    updateFocus(focus);
  }

  function setScene(scene: GraphDepthScene) {
    surfaceCamera = scene.surfaceCamera;
    const local = layoutScene ? spatialLayoutChanges(layoutScene, scene) : undefined;
    const changed = !local || local.size > 0;
    layoutScene = scene;
    const oldPositions = new Map(nodes.map(({ node }) => [node.id, { x: node.x, y: node.y, z: node.z }]));
    clearObjects();
    corePaint = null;
    const priorAlpha = layout?.simulation.alpha() ?? 1;
    layout = createSpatialLayout(scene, oldPositions, local);
    if (!changed) layout.simulation.alpha(priorAlpha);
    coreAnchor = layout.nodes.find(node => node.layout_anchor?.curveRadius)?.layout_anchor;
    nodes = layout.nodes.map(node => {
      const isKnow = node.material_role === 'KNOW_MATERIAL' || node.authority === 'knowgraph' || node.authority === 'graphiti';
      const paired = node.material_role === 'PAIRED_CYBER_MATERIAL';
      const amber = node.material_orange || DEFAULT_SOLARPUNK_COLORS.know;
      const color = node.authority === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : isKnow ? amber
          : node.material_blue || node.color || DEFAULT_SOLARPUNK_COLORS.think;
      const paint = knowledgeMaterial(node, color);
      const mesh = new Mesh(sphere, paint);
      mesh.scale.setScalar(node.radius * (paint.userData.knowledgePaint ? KNOWLEDGE_MATERIAL_EXTENT : 1));
      mesh.userData.node = node.id;
      content.add(mesh);
      const rim = isKnow && !paired && !paint.userData.knowledgePaint ? new Mesh(sphere, new MeshBasicMaterial({
        color: amber, side: BackSide, transparent: true,
      })) : null;
      if (rim) { rim.scale.setScalar(node.radius * 1.055); content.add(rim); }
      return { node, mesh, rim };
    });
    if (!fittedKnowledge && !cameraExplored && nodes.some(({ node }) => !node.layout_anchor)) fitted = false;
    const byId = new Map(nodes.map(node => [node.node.id, node]));
    const parallel = new Map<string, number>();
    const rivers = coreAnchor ? window.EngraphisGraph.relationshipRiverGuides(layout.nodes, scene.links) : undefined;
    links = layout.links.map(({ edge }) => {
      const color = edge.material_color || (edge.layer === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : edge.layer === 'knowgraph' ? DEFAULT_SOLARPUNK_COLORS.knowRelationship : DEFAULT_SOLARPUNK_COLORS.thinkRelationship);
      const wire = new LineMaterial({ color, transparent: true, depthWrite: false });
      wire.onBeforeCompile = shader => {
        shader.vertexShader = 'attribute vec2 pathCaps;\nvarying vec2 vPathCaps;\n'
          + shader.vertexShader.replace('void main() {', 'void main() {\nvPathCaps = pathCaps;');
        shader.fragmentShader = 'varying vec2 vPathCaps;\n' + shader.fragmentShader.replace(
          'gl_FragColor = vec4( diffuseColor.rgb, alpha );',
          `// Round the two ends without stacking transparent caps at every sample.
          if ((vUv.y < -1.0 && vPathCaps.x < 0.5) || (vUv.y > 1.0 && vPathCaps.y < 0.5)) discard;
          float across = abs(vUv.x);
          float highlight = 1.0 - smoothstep(0.0, 0.7, across);
          float feather = clamp(fwidth(vUv.x), 0.12, 0.38);
          float coverage = 1.0 - smoothstep(0.91 - feather, 0.91, across);
          gl_FragColor = vec4(mix(diffuseColor.rgb, vec3(1.0), highlight * 0.08), alpha * coverage);`,
        );
      };
      const line = new Line2(new LineGeometry(), wire);
      const arrow = new Mesh(cone, new MeshBasicMaterial({ color, transparent: true, depthWrite: false }));
      arrow.userData.edge = edge.id;
      content.add(line, arrow);
      const pair = JSON.stringify([edge.source, edge.target].sort());
      const index = parallel.get(pair) ?? 0;
      parallel.set(pair, index + 1);
      const planeBend = edge.layout_bend ?? scene.curve ?? 0;
      const bend = (index % 2 ? 1 : -1) * (edge.source < edge.target ? 1 : -1) * Math.min(16, 4 * Math.ceil(index / 2));
      const width = edge.visual_width ?? 1;
      const members = edge.members ?? [{ id: edge.id, records: [edge.id] }];
      return { id: edge.id, from: byId.get(edge.source)!, to: byId.get(edge.target)!, width, paintWidth: width,
        line, color, bend, planeBend, arrow, directed: galaxyRelationshipDirected(edge),
        weight: edge.relationship_strength, feederPath: [], drawOutlet: true, members, availability: 1, records: new Set(members.flatMap(member => member.records)),
        river: rivers?.get(edge.id), path: [], drawable: false, hasArrow: false };
    });
    moveObjects();
    const core = nodes.find(({ node }) => node.layout_anchor?.curveRadius);
    if (core) {
      const horizon = new Mesh(sphere, new MeshBasicMaterial({ color: MAGNETIC_HORIZON_COLOR, transparent: true }));
      const rim = new Mesh(sphere, new MeshBasicMaterial({ color: 0x8660cb, side: BackSide, transparent: true }));
      horizon.scale.setScalar(core.node.radius * MAGNETIC_HORIZON_RATIO);
      rim.scale.setScalar(core.node.radius * (MAGNETIC_HORIZON_RATIO + 0.017));
      for (const mesh of [horizon, rim]) { mesh.position.copy(core.mesh.position); content.add(mesh); }
      corePaint = { id: core.node.id, horizon, rim };
    }
    updateFocus(focus);
    if (changed || settling) { ticks = 0; settling = nodes.length > 0; layoutStart = performance.now(); }
    canvas.dataset.settled = String(!settling);
    canvas.dataset.nodes = String(nodes.length);
    canvas.dataset.links = String(links.length);
    canvas.dataset.undirectedLinks = String(links.filter(link => !link.directed).length);
    schedule();
  }

  function zoom(factor: number) {
    transition = null;
    cameraExplored = true;
    refitOnSettle = false;
    scratch.subVectors(camera.position, controls.target);
    const length = Math.max(controls.minDistance, Math.min(controls.maxDistance, scratch.length() * factor));
    camera.position.copy(controls.target).add(scratch.setLength(length)); controls.update(); schedule();
  }
  function pinch(event: WheelEvent) {
    if (!event.ctrlKey || event.deltaMode !== 0 || !active) return;
    event.preventDefault(); event.stopImmediatePropagation();
    zoom(Math.exp(Math.max(-0.24, Math.min(0.24, event.deltaY * 0.0025))));
  }
  function nearbyLink(): string[] | null {
    let nearest: string[] | null = null, best = 6;
    const consider = (line: Line2, path: Vector3[], ids: () => string[]) => {
      if (!line.visible || path.length < 2) return;
      segmentStart.copy(path[0]).project(camera);
      for (let i = 1; i < path.length; i++) {
        segmentEnd.copy(path[i]).project(camera);
        if (segmentStart.z <= 1 && segmentEnd.z <= 1 && segmentStart.z >= -1 && segmentEnd.z >= -1) {
          const dx = (segmentEnd.x - segmentStart.x) * width / 2, dy = (segmentEnd.y - segmentStart.y) * height / 2;
          const x = (pointer.x - segmentStart.x) * width / 2, y = (pointer.y - segmentStart.y) * height / 2;
          const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (dx * dx + dy * dy || 1)));
          const distance = Math.hypot(x - t * dx, y - t * dy) + (line.material.opacity < 0.2 ? 2 : 0);
          if (distance < best) { nearest = ids(); best = distance; }
        }
        segmentStart.copy(segmentEnd);
      }
    };
    for (const link of links) {
      consider(link.line, link.path, () => link.choices ?? [link.id]);
      if (link.feeder) consider(link.feeder, link.feederPath, () => link.feeder!.userData.choices);
    }
    for (const river of rivers) consider(river.line, river.path, () => river.members.map(member => member.id));
    return nearest;
  }
  function hitObject(event: MouseEvent) {
    const rect = canvas.getBoundingClientRect();
    pointer.set((event.clientX - rect.left) * 2 / width - 1, 1 - (event.clientY - rect.top) * 2 / height);
    raycaster.setFromCamera(pointer, camera);
    return raycaster.intersectObjects(content.children.filter(child => child instanceof Mesh && child.visible
      && (child.userData.node || child.userData.edge)), false)[0]?.object;
  }
  function pick(event: PointerEvent) {
    const start = down;
    down = null;
    if (!start || event.button !== 0 || Math.hypot(start.x - event.clientX, start.y - event.clientY) > 5) return;
    const picked = hitObject(event);
    if (typeof picked?.userData.node === 'string') { callbacks.node(picked.userData.node); return; }
    const edge = typeof picked?.userData.edge === 'string' ? links.find(link => link.id === picked.userData.edge) : undefined;
    const ids = edge ? edge.choices ?? [edge.id] : nearbyLink();
    if (ids?.length) callbacks.edge(ids[0], ids); else callbacks.clear();
  }
  function focusNode(event: MouseEvent) {
    const id = hitObject(event)?.userData.node;
    const selected = nodes.find(entry => entry.node.id === id);
    if (!selected) return;
    cameraExplored = true;
    refitOnSettle = false;
    const related = links.flatMap(link => link.from === selected ? [link.to] : link.to === selected ? [link.from] : []);
    const radius = Math.max(selected.node.radius * 3, ...related.map(entry =>
      entry.mesh.position.distanceTo(selected.mesh.position) * 0.68 + entry.node.radius));
    const desired = radius / (Math.tan(camera.fov * Math.PI / 360) * Math.min(1, camera.aspect));
    const distance = Math.max(controls.minDistance, Math.min(controls.maxDistance, desired));
    scratch.subVectors(camera.position, controls.target).setLength(distance);
    controls.target.copy(selected.mesh.position);
    camera.position.copy(controls.target).add(scratch);
    controls.update(); schedule();
  }
  const remember = (event: PointerEvent) => { down = { x: event.clientX, y: event.clientY }; };
  function keyboard(event: KeyboardEvent) {
    if (event.key === 'Home' || ['+', '=', '-'].includes(event.key)) {
      event.preventDefault();
      if (event.key === 'Home') fit();
      else zoom(event.key === '-' ? 1.18 : 1 / 1.18);
      return;
    }
    const axes = new Map([['ArrowLeft', [-1, 0]], ['ArrowRight', [1, 0]], ['ArrowUp', [0, -1]], ['ArrowDown', [0, 1]]]);
    const axis = axes.get(event.key);
    if (!axis) return;
    cameraExplored = true;
    event.preventDefault();
    refitOnSettle = false;
    transition = null;
    const view = new Spherical().setFromVector3(scratch.subVectors(camera.position, controls.target).applyQuaternion(orbitFrame));
    view.theta += axis[0] * 0.09;
    view.phi += axis[1] * 0.09;
    camera.position.copy(controls.target).add(scratch.setFromSpherical(view.makeSafe()).applyQuaternion(worldFrame));
    controls.update(); schedule();
  }
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  canvas.addEventListener('wheel', pinch, { capture: true, passive: false });
  canvas.addEventListener('pointerdown', remember);
  canvas.addEventListener('pointerup', pick);
  canvas.addEventListener('dblclick', focusNode);
  canvas.addEventListener('keydown', keyboard);
  controls.addEventListener('change', schedule);
  controls.addEventListener('start', () => { cameraExplored = true; refitOnSettle = false; transition = null; });
  resize();

  const projectActivityNodes: GraphActivityPositions = ids => {
    const points = new Map<string, GraphActivityPoint>();
    if (active) for (const { node, mesh } of nodes) {
      if ((!mesh.visible && !node.layout_anchor) || !ids.includes(node.id)) continue;
      activityPoint.copy(mesh.position).project(camera);
      if (activityPoint.z < -1 || activityPoint.z > 1) continue;
      const scale = pixelsPerUnit(mesh.position);
      points.set(node.id, { x: (activityPoint.x + 1) * width / 2, y: (1 - activityPoint.y) * height / 2,
        scale, radius: node.radius * scale, sceneCore: node.id === corePaint?.id,
        ...(node.layout_anchor?.curveRadius && { orbit: (phase: number, radius: number) => {
          const p = activityPoint.set(node.x + Math.cos(phase) * radius, -node.y - Math.sin(phase) * radius, node.z).project(camera);
          return { x: (p.x + 1) * width / 2, y: (1 - p.y) * height / 2 };
        } }),
      });
    }
    return points;
  };

  return {
    setScene, updateFocus, setKnowledgePresentation, projectActivityNodes, fit, zoom,
    orient(view: GalaxyPerspective) {
      cameraExplored = true;
      refitOnSettle = false;
      const offset = new Vector3().subVectors(camera.position, controls.target);
      const distance = offset.length();
      const initial = offset.normalize();
      transition = { start: performance.now(), initial, distance,
        startZ: controls.target.z, targetZ: view === 'side' ? sideTargetZ(distance) : 0,
        angle: new Quaternion().setFromUnitVectors(initial, view === 'top' ? top : side) };
      schedule();
    },
    setCoordinationActive(value: boolean) { coordinating = value; paintFocus(); schedule(); },
    setActive(value: boolean) {
      active = value; controls.enabled = value;
      if (value) { resize(); schedule(); }
      else { cancelAnimationFrame(frame); frame = 0; }
    },
    destroy() {
      disposed = true; cancelAnimationFrame(frame); observer.disconnect(); controls.dispose();
      canvas.removeEventListener('wheel', pinch, true);
      canvas.removeEventListener('pointerdown', remember); canvas.removeEventListener('pointerup', pick);
      canvas.removeEventListener('dblclick', focusNode);
      canvas.removeEventListener('keydown', keyboard);
      clearObjects(); sphere.dispose(); cone.dispose(); renderer.dispose();
    },
  };
}
