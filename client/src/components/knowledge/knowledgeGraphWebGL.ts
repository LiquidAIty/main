/**
 * Entity: Project Knowledge Graph
 * Relationship: Renders the chronological spiral funnel and bundled relationship rivers in WebGL while owning 3D camera interaction and picking.
 */

import {
  AmbientLight, BackSide, Box3, BufferGeometry, CanvasTexture, Color, ConeGeometry,
  CubicBezierCurve3, DirectionalLight, Group, InstancedBufferAttribute, Mesh, MeshBasicMaterial, MeshPhongMaterial,
  PerspectiveCamera, QuadraticBezierCurve3, Quaternion, Raycaster, Scene,  SphereGeometry, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { CODE_GRAPH_LAYER_COLOR, DEFAULT_SOLARPUNK_COLORS } from './knowledgeGraphProjection';
import { galaxyDepthOpacity, type KnowledgePresentation } from './knowledgeRange';
import {
  MAGNETIC_HORIZON_COLOR, MAGNETIC_HORIZON_RATIO,
} from './MagneticGraphActivity';
import type { GraphActivityPoint, GraphActivityPositions } from './MagneticGraphActivity';
import {
  createSpatialLayout, galaxyRelationshipDirected, galaxyRelationshipWidth, spatialLayoutSignature,
  type GraphDepthScene, type SpatialNode,
} from './knowledgeGraphSpatialLayout';

type Focus = { node: string | null; edge: string | null; labels: boolean; font?: number; labelDensity?: number };
export type GalaxyPerspective = 'top' | 'side';
type Callbacks = { camera?: (perspective: GalaxyPerspective | null) => void; node: (id: string) => void;
  edge: (id: string, choices?: string[]) => void; clear: () => void };
const KNOWLEDGE_MATERIAL_EXTENT = 1.12;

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
  camera.up.set(0, 0, 1);
  camera.position.set(0, -0.000001, 110);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false;
  controls.zoomSpeed = 0.75;

  const sphere = new SphereGeometry(1, 14, 10);
  const cone = new ConeGeometry(1, 1, 9);
  const up = new Vector3(0, 1, 0);
  const scratch = new Vector3();
  const cameraRotation = new Quaternion();
  const curve = new QuadraticBezierCurve3();
  const riverCurve = new CubicBezierCurve3();
  const perpendicular = new Vector3();
  const raycaster = new Raycaster();
  const pointer = new Vector2();
  const segmentStart = new Vector3();
  const segmentEnd = new Vector3();
  const activityPoint = new Vector3();
  const labelCtx = labelCanvas.getContext('2d');
  const box = new Box3();
  let perspective: GalaxyPerspective | null = 'top';
  const knowledgeTextures = new Map<string, CanvasTexture>();
  const prefersReducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

  type MeshShape = Mesh<BufferGeometry, MeshPhongMaterial | MeshBasicMaterial>;
  type VisibleNode = { node: SpatialNode; mesh: MeshShape; rim: Mesh<BufferGeometry, MeshBasicMaterial> | null };
  type VisibleLink = { id: string; from: VisibleNode; to: VisibleNode; width: number; semanticWidth: number; paintWidth: number; line: Line2;
    color: string; bend: number; planeBend: number; arrow: Mesh<BufferGeometry, MeshBasicMaterial>;
    directed: boolean; records: readonly string[]; junction?: { point: Vector3; tangent: Vector3; incoming: boolean };
    sharedHead?: Line2; branchChoices?: string[]; duplicateBranch?: boolean;
    path: Vector3[]; drawable: boolean; hasArrow: boolean };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  const rivers: { line: Line2; path: Vector3[]; members: VisibleLink[]; width: number }[] = [];
  let knowledge: KnowledgePresentation | null = null;
  let layout: ReturnType<typeof createSpatialLayout> | null = null;
  let signature = '', frame = 0, layoutStart = 0, ticks = 0, width = 0, height = 0;
  let active = true, settling = false, fitted = false, fittedKnowledge = false, disposed = false, refitOnSettle = false;
  let chronologyInLayout = false;
  let cameraExplored = false;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let coreClearance = 0;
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
      if (child instanceof Line2) { child.geometry.dispose(); child.material.dispose(); }
    }
    content.clear();
    for (const texture of knowledgeTextures.values()) texture.dispose();
    knowledgeTextures.clear();
    rivers.length = 0;
  }

  function writePath(line: Line2, path: Vector3[], startCap: boolean, endCap: boolean) {
    const segments = path.length - 1;
    const starts = line.geometry.getAttribute('instanceStart'), ends = line.geometry.getAttribute('instanceEnd');
    if (starts?.count === segments && ends?.count === segments) {
      for (let i = 0; i < segments; i++) {
        const a = path[i], b = path[i + 1];
        starts.setXYZ(i, a.x, a.y, a.z);
        ends.setXYZ(i, b.x, b.y, b.z);
      }
      starts.needsUpdate = true;
      line.geometry.computeBoundingSphere();
    } else {
      line.geometry.dispose();
      line.geometry = new LineGeometry().setPositions(path.flatMap(point => point.toArray()));
      line.geometry.setAttribute('pathCaps', new InstancedBufferAttribute(new Float32Array(segments * 2), 2));
    }
    const caps = line.geometry.getAttribute('pathCaps');
    caps.setX(0, startCap ? 1 : 0);
    caps.setY(segments - 1, endCap ? 1 : 0);
    caps.needsUpdate = true;
  }

  function updateRivers() {
    for (const river of rivers) river.line.visible = false;
    const hubs = new Map<string, { link: VisibleLink; hub: VisibleNode; direction: Vector3; length: number; incoming: boolean }[]>();
    for (const link of links) {
      link.junction = undefined;
      link.sharedHead = undefined;
      link.branchChoices = undefined;
      link.duplicateBranch = false;
      link.arrow.userData.choices = undefined;
      if (!link.directed || link.from.node.layout_anchor || link.to.node.layout_anchor
        || (knowledge?.linkOpacity.get(link.id) ?? 1) <= 0) continue;
      for (const incoming of [false, true]) {
        const hub = incoming ? link.to : link.from;
        const branch = incoming ? link.from : link.to;
        const delta = branch.mesh.position.clone().sub(hub.mesh.position);
        const length = delta.length() - hub.node.radius - branch.node.radius;
        if (length < 24 || Math.hypot(delta.x, delta.y) < length * 0.46) continue;
        const key = JSON.stringify([hub.node.id, link.color, incoming]);
        const group = hubs.get(key) ?? [];
        group.push({ link, hub, direction: delta.normalize(), length, incoming });
        hubs.set(key, group);
      }
    }
    // Each actual edge can use one common stretch. Prefer the routes with the
    // longest shared distance and compatible headings from the same real endpoint.
    const candidates = [...hubs.values()].flatMap(group => group.flatMap(seed => {
      const members = group.filter(member => seed.direction.dot(member.direction) >= 0.72);
      if (members.length < 2) return [];
      const span = Math.min(...members.map(member => member.length));
      return [{ members, score: span * Math.sqrt(members.length) }];
    })).sort((a, b) => b.score - a.score);
    let used = 0;
    for (const { members } of candidates) {
      const compatible = members.filter(member => !member.link.junction);
      if (compatible.length < 2) continue;
      const { hub, incoming } = compatible[0];
      const heading = new Vector3();
      for (const member of compatible) heading.addScaledVector(member.direction, member.link.width);
      heading.normalize();
      const reach = Math.min(...compatible.map(member => member.length * member.direction.dot(heading))) * 0.63;
      if (reach < 11) continue;
      const origin = hub.mesh.position;
      const rim = hub.node.radius + 0.4;
      const leader = compatible.reduce((peak, member) => member.link.width > peak.link.width ? member : peak).link;
      const headLength = Math.min(4.6, Math.max(2.8, 1.5 + leader.width));
      const inner = origin.clone().addScaledVector(heading, rim + (incoming ? headLength : 0));
      const outer = inner.clone().addScaledVector(heading, reach);
      const bend = compatible.reduce((sum, member) => sum + (incoming ? -1 : 1) * member.link.planeBend, 0);
      const normal = new Vector3(-heading.y, heading.x, 0);
      const control = inner.clone().lerp(outer, 0.63).addScaledVector(normal,
        reach * Math.max(-0.38, Math.min(0.38, bend / compatible.length)));
      riverCurve.v0.copy(inner);
      riverCurve.v1.copy(inner).lerp(outer, 0.28);
      riverCurve.v2.copy(control); riverCurve.v3.copy(outer);
      const relationships = compatible.map(member => member.link);
      let river = rivers[used++];
      if (!river) {
        const material = relationships[0].line.material.clone();
        material.onBeforeCompile = relationships[0].line.material.onBeforeCompile;
        river = { line: new Line2(new LineGeometry(), material), path: [], members: [], width: 0 };
        content.add(river.line); rivers.push(river);
      }
      river.members = relationships;
      const weights = new Map<string, number>();
      for (const member of relationships) for (const id of member.records) {
        weights.set(id, Math.max(weights.get(id) ?? 0, member.semanticWidth));
      }
      river.width = Math.min(8, Math.hypot(...weights.values()));
      river.line.material.color.set(relationships[0].color);
      river.line.visible = true;
      river.path = riverCurve.getPoints(24);
      writePath(river.line, river.path, !incoming, false);
      if (incoming) {
        const towardHub = heading.clone().negate();
        // Use one existing endpoint arrow for a shared arrival.
        const tip = inner.clone().addScaledVector(towardHub, headLength);
        leader.arrow.position.copy(inner).lerp(tip, 0.5);
        leader.arrow.quaternion.setFromUnitVectors(up, towardHub);
        leader.arrow.scale.y = headLength;
        leader.arrow.userData.choices = relationships.map(member => member.id);
        leader.sharedHead = river.line;
      }
      const tangent = outer.clone().sub(control).normalize();
      const branches = new Map<string, VisibleLink>();
      for (const link of relationships.sort((a, b) => b.width - a.width)) {
        link.junction = { point: outer, tangent, incoming };
        const endpoint = (incoming ? link.from : link.to).node.id;
        const branch = branches.get(endpoint);
        if (branch) {
          branch.branchChoices!.push(link.id);
          link.duplicateBranch = true;
        } else {
          branches.set(endpoint, link);
          link.branchChoices = [link.id];
        }
      }
    }
    canvas.dataset.rivers = String(used);
    canvas.dataset.bundledRelationships = String(rivers.slice(0, used).reduce((sum, river) => sum + river.members.length, 0));
  }

  function moveObjects() {
    for (const { node, mesh, rim } of nodes) {
      mesh.position.set(node.x, -node.y, node.z);
      rim?.position.copy(mesh.position);
    }
    updateRivers();
    for (const link of links) {
      const { id, from, to, width, line, bend, planeBend, arrow } = link;
      const junction = link.junction;
      const a = junction && !junction.incoming ? junction.point : from.mesh.position;
      const b = junction?.incoming ? junction.point : to.mesh.position;
      const length = a.distanceTo(b);
      let detour = 0;
      if (!planeBend && coreClearance && length > 0 && a.length() > coreClearance && b.length() > coreClearance) {
        scratch.subVectors(b, a);
        const t = -a.dot(scratch) / (length * length);
        if (t > 0 && t < 1) {
          perpendicular.copy(a).addScaledVector(scratch, t);
          const clearance = perpendicular.length();
          if (clearance < coreClearance) {
            detour = (coreClearance - clearance) / Math.max(0.18, 2 * Math.min(t, 1 - t));
            if (clearance < 0.01) perpendicular.copy(scratch).cross(up);
            if (perpendicular.lengthSq() < 0.0001) perpendicular.set(1, 0, 0);
          }
        }
      }
      let pathCurve: QuadraticBezierCurve3 | CubicBezierCurve3 = curve;
      if (junction) {
        const flow = junction.incoming ? -1 : 1;
        riverCurve.v0.copy(a); riverCurve.v3.copy(b);
        riverCurve.v1.copy(a).lerp(b, 0.32);
        riverCurve.v2.copy(a).lerp(b, 0.68);
        if (junction.incoming) riverCurve.v2.copy(b).addScaledVector(junction.tangent, -flow * length * 0.34);
        else riverCurve.v1.copy(a).addScaledVector(junction.tangent, flow * length * 0.34);
        pathCurve = riverCurve;
      } else {
        curve.v0.copy(a);
        curve.v2.copy(b);
        curve.v1.copy(a).lerp(b, 0.5);
        if (planeBend) {
          curve.v1.x -= (b.y - a.y) * planeBend;
          curve.v1.y += (b.x - a.x) * planeBend;
        } else if (detour || bend) {
          if (!detour) {
            perpendicular.subVectors(b, a).cross(up);
            if (perpendicular.lengthSq() < 0.0001) perpendicular.set(1, 0, 0);
          }
          curve.v1.addScaledVector(perpendicular.normalize(), 2 * (detour || bend));
        }
      }
      const arrowLength = Math.min(4.6, Math.max(2.8, 1.5 + width));
      link.drawable = !link.duplicateBranch && length > 0.01;
      link.hasArrow = link.drawable && link.directed && !junction?.incoming
        && length > (junction ? 0 : from.node.radius) + to.node.radius + arrowLength + 0.7;
      let start = 0, end = 1;
      if (link.hasArrow) {
        // Keep the arrow tip outside the target and its base joined to the same curve.
        let low = 0, high = 1;
        for (let i = 0; i < 9; i++) {
          const t = (low + high) / 2;
          if (pathCurve.getPoint(t, scratch).distanceTo(b) > to.node.radius + 0.4) low = t;
          else high = t;
        }
        const tip = (low + high) / 2;
        pathCurve.getPoint(tip, arrow.position);
        const sample = Math.max(0, tip - 0.02);
        pathCurve.getPoint(sample, perpendicular);
        const speed = arrow.position.distanceTo(perpendicular) / Math.max(0.001, tip - sample);
        end = Math.max(0, tip - arrowLength / Math.max(1, speed));
        pathCurve.getPoint(end, perpendicular);
        scratch.subVectors(arrow.position, perpendicular);
        arrow.scale.y = scratch.length();
        arrow.position.lerp(perpendicular, 0.5);
        arrow.quaternion.setFromUnitVectors(up, scratch.normalize());
        const startSample = Math.min(end, 0.02);
        pathCurve.getPoint(startSample, scratch);
        const startSpeed = a.distanceTo(scratch) / Math.max(0.001, startSample);
        start = junction ? 0 : Math.min(end, from.node.radius / Math.max(1, startSpeed));
      }
      const divisions = junction ? 24
        : planeBend || detour || bend ? 16 : 1;
      link.path.length = divisions + 1;
      for (let i = 0; i <= divisions; i++) {
        link.path[i] = pathCurve.getPoint(start + (end - start) * i / divisions, link.path[i]);
      }
      writePath(line, link.path, !junction || junction.incoming, !junction?.incoming);
      const available = (knowledge?.linkOpacity.get(id) ?? 1) > 0;
      line.visible = available && link.drawable;
      arrow.visible = available && (link.hasArrow || !!link.sharedHead);
    }
  }

  function pixelsPerUnit(position: Vector3): number {
    const depth = -scratch.copy(position).applyMatrix4(camera.matrixWorldInverse).z;
    return height / (2 * Math.max(camera.near, depth) * Math.tan(camera.fov * Math.PI / 360));
  }

  function sizeStrokes() {
    for (const river of rivers) if (river.line.visible) {
      river.line.material.linewidth = river.width * Math.max(1.85, Math.min(2.35, pixelsPerUnit(river.path[12])));
    }
    for (const link of links) {
      if (link.line.visible) {
        const middle = (link.path.length - 1) / 2;
        const center = perpendicular.copy(link.path[Math.floor(middle)]).lerp(link.path[Math.ceil(middle)], 0.5);
        link.line.material.linewidth = link.paintWidth * pixelsPerUnit(center);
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
    const labelLimit = Math.max(1, focus.labelDensity || 40);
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
    labelCtx.globalAlpha = 1;
  }

  function fit() {
    if (!nodes.length || !width || !height) return;
    const visible = nodes.filter(({ mesh, node }) => mesh.visible || node.layout_anchor);
    if (!visible.length) return;
    const zoomDirection = camera.position.clone().sub(controls.target).normalize();
    box.makeEmpty();
    for (const { mesh, node } of visible) {
      box.expandByPoint(scratch.copy(mesh.position).addScalar(node.radius));
      box.expandByPoint(scratch.copy(mesh.position).addScalar(-node.radius));
    }
    box.getCenter(controls.target);
    camera.position.copy(controls.target).add(zoomDirection);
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
    camera.position.copy(controls.target).addScaledVector(zoomDirection, distance);
    camera.far = Math.max(4000, distance * 8);
    camera.updateProjectionMatrix();
    controls.update();
    fitted = true;
    fittedKnowledge ||= visible.some(({ node }) => !node.layout_anchor);
    schedule();
  }

  function draw() {
    frame = 0;
    if (disposed || !active || !width || !height) return;
    const began = performance.now();
    if (settling && layout) {
      const batch = prefersReducedMotion ? 18 : 4;
      for (let i = 0; i < batch && layout.simulation.alpha() >= 0.009 && ticks < 110; i += 1) {
        layout.simulation.tick(); ticks += 1;
        if (performance.now() - began > 8) break;
      }
      moveObjects(); paintFocus();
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
    if (knowledge?.depth && !chronologyInLayout) {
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
      if (changed) { moveObjects(); paintFocus(); }
    }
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
      if (perspective !== orientation) { perspective = orientation; callbacks.camera?.(orientation); schedule(); }
      canvas.dataset.zoomRatio = String(controls.maxDistance / Math.max(1, camera.position.distanceTo(controls.target)));
      const diameter = nodes.map(({ node, mesh }) => node.radius * 2 * pixelsPerUnit(mesh.position));
      const strokes = links.filter(link => link.line.visible).map(({ line }) => line.material.linewidth);
      canvas.dataset.riverWidths = rivers.filter(river => river.line.visible)
        .map(river => river.line.material.linewidth.toFixed(2)).join(',');
      if (knowledge?.depth) {
        const observed = nodes.filter(({ mesh, node }) => mesh.visible && !node.layout_anchor);
        const surface = observed.filter(({ node }) => node.z === 0);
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
      entry.mesh.visible = available > 0 && !entry.node.layout_anchor;
      setOpacity(entry.mesh, opacity);
      if (entry.rim) { entry.rim.visible = entry.mesh.visible; setOpacity(entry.rim, opacity * 0.9); }
    }
    for (const link of links) {
      const { id, line, arrow, from, to, color, width, drawable, hasArrow } = link;
      const selected = id === focus.edge || !!focus.edge && !!link.branchChoices?.includes(focus.edge);
      const matches = from.node.id === focus.node || to.node.id === focus.node;
      const available = knowledge?.linkOpacity.get(id) ?? 1;
      const muted = neighbours.size > 0;
      const emphasis = selected ? 0.96 : matches ? 0.85 : muted ? 0.06 : 0.51;
      const opacity = emphasis * available * Math.min(depthOpacity(from.node), depthOpacity(to.node));
      line.visible = available > 0 && drawable;
      arrow.visible = available > 0 && (hasArrow || !!link.sharedHead);
      line.material.color.set(selected ? '#eff7f7' : color);
      link.paintWidth = selected ? Math.max(2, width * 1.6) : width * (matches ? 1.25 : 1);
      line.material.opacity = opacity;
      arrow.material.color.copy(line.material.color);
      setOpacity(arrow, opacity);
    }
    for (const river of rivers) if (river.line.visible) {
      const strength = Math.max(...river.members.map(member => member.line.material.opacity));
      const selected = river.members.some(member => member.id === focus.edge);
      const emphasized = !neighbours.size || selected || river.members.some(member =>
        member.from.node.id === focus.node || member.to.node.id === focus.node);
      river.line.material.opacity = Math.min(1, strength * (emphasized ? 1.95 : 1));
      river.line.material.color.set(selected ? '#eff7f7' : river.members[0].color);
    }
    if (corePaint) {
      const opacity = !neighbours.size || neighbours.has(corePaint.id) ? 1 : 0.12;
      setOpacity(corePaint.horizon, opacity);
      setOpacity(corePaint.rim, opacity * (coordinating ? 0.7 : 0.35));

    }
  }

  function setKnowledgePresentation(value: KnowledgePresentation) {
    knowledge = value;
    moveObjects();
    updateFocus(focus);
  }

  function setScene(scene: GraphDepthScene) {
    chronologyInLayout = Boolean(scene.knowledgeDepth);
    const nextSignature = spatialLayoutSignature(scene);
    const changed = signature !== nextSignature;
    signature = nextSignature;
    const oldPositions = new Map(nodes.map(({ node }) => [node.id, { x: node.x, y: node.y, z: node.z }]));
    clearObjects();
    corePaint = null;
    layout = createSpatialLayout(scene, oldPositions);
    coreClearance = layout.nodes.find(node => node.layout_anchor?.curveRadius)?.layout_anchor?.curveRadius ?? 0;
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
      const planeBend = scene.sharedPlane || scene.knowledgeDepth ? edge.layout_bend ?? 0 : 0;
      const bend = (index % 2 ? 1 : -1) * (edge.source < edge.target ? 1 : -1) * Math.min(16, 4 * Math.ceil(index / 2));
      const width = galaxyRelationshipWidth(edge, edge.visual_width ?? 1);
      return { id: edge.id, from: byId.get(edge.source)!, to: byId.get(edge.target)!, width,
        semanticWidth: edge.visual_width ?? 1, paintWidth: width,
        line, color, bend, planeBend, arrow, directed: galaxyRelationshipDirected(edge),
        records: [...new Set((edge.underlying_edge_ids?.length ? edge.underlying_edge_ids : [edge.id])
          .map(record => `${edge.material_authority ?? edge.layer}:${record}`))], path: [], drawable: false, hasArrow: false };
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
    if (changed || settling) { ticks = 0; settling = !scene.sharedPlane && nodes.length > 0; layoutStart = performance.now(); }
    if (scene.sharedPlane && nodes.length) {
      const depths = nodes.map(({ node }) => node.z);
      canvas.dataset.depth = String(Math.round((Math.max(...depths) - Math.min(...depths)) * 10) / 10);
    }
    canvas.dataset.settled = String(!settling);
    canvas.dataset.nodes = String(nodes.length);
    canvas.dataset.links = String(links.length);
    canvas.dataset.undirectedLinks = String(links.filter(link => !link.directed).length);
    schedule();
  }

  function zoom(factor: number) {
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
  function nearbyLink(): string[] {
    let nearest: string[] = [], best = 6;
    const consider = (path: Vector3[], ids: string[], opacity: number) => {
      segmentStart.copy(path[0]).project(camera);
      for (let i = 1; i < path.length; i++) {
        segmentEnd.copy(path[i]).project(camera);
        if (Math.abs(segmentStart.z) <= 1 && Math.abs(segmentEnd.z) <= 1) {
          const dx = (segmentEnd.x - segmentStart.x) * width / 2, dy = (segmentEnd.y - segmentStart.y) * height / 2;
          const x = (pointer.x - segmentStart.x) * width / 2, y = (pointer.y - segmentStart.y) * height / 2;
          const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (dx * dx + dy * dy || 1)));
          const distance = Math.hypot(x - t * dx, y - t * dy) + (opacity < 0.2 ? 2 : 0);
          if (distance < best) { nearest = ids; best = distance; }
        }
        segmentStart.copy(segmentEnd);
      }
    };
    for (const river of rivers) if (river.line.visible) consider(river.path, river.members.map(member => member.id), river.line.material.opacity);
    for (const link of links) if (link.line.visible) consider(link.path, link.branchChoices ?? [link.id], link.line.material.opacity);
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
    const choices = picked?.userData.choices ?? (edge ? edge.branchChoices ?? [edge.id] : nearbyLink());
    if (choices.length) callbacks.edge(choices[0], choices); else callbacks.clear();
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
    const axes = new Map([['ArrowLeft', [-1, 0]], ['ArrowRight', [1, 0]], ['ArrowUp', [0, -1]], ['ArrowDown', [0, 1]]]);
    const axis = axes.get(event.key);
    if (!axis) return;
    cameraExplored = true;
    event.preventDefault();
    refitOnSettle = false;
    const view = new Spherical().setFromVector3(scratch.subVectors(camera.position, controls.target));
    view.theta += axis[0] * 0.09;
    view.phi += axis[1] * 0.09;
    camera.position.copy(controls.target).add(scratch.setFromSpherical(view.makeSafe()));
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
  controls.addEventListener('start', () => { cameraExplored = true; refitOnSettle = false; });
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
    setCoordinationActive(value: boolean) { coordinating = value; paintFocus(); schedule(); },
    orient(view: GalaxyPerspective) {
      cameraExplored = true;
      refitOnSettle = false;
      const distance = camera.position.distanceTo(controls.target);
      const direction = view === 'top' ? new Vector3(0, -0.000001, 1).normalize() : new Vector3(0, -1, 0);
      camera.position.copy(controls.target).addScaledVector(direction, distance);
      controls.update(); schedule();
    },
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
