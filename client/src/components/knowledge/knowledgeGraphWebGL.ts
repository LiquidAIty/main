/**
 * Entity: Project Knowledge Graph
 * Relationship: Renders knowledge relationships, curved Entity captions, and the chronological spiral funnel while owning 3D camera interaction and picking.
 */

import {
  AmbientLight, BackSide, Box3, BufferGeometry, CanvasTexture, Color, DoubleSide,
  DirectionalLight, Group, InstancedBufferAttribute, Matrix4, Mesh, MeshBasicMaterial, MeshPhongMaterial,
  PerspectiveCamera, QuadraticBezierCurve3, Quaternion, Raycaster, Scene, Shape, ShapeGeometry, SphereGeometry, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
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
import type { GraphActivityHome, GraphActivityPoint, GraphActivityPositions } from './MagneticGraphActivity';
import {
  createSpatialLayout, galaxyRelationshipDirected, KNOWLEDGE_INNER_RADIUS, spatialLayoutSignature,
  type GraphDepthScene, type SpatialNode,
} from './knowledgeGraphSpatialLayout';
import { branchCurve, clearSampledOpening, routeAroundOpening, selectRiverTrunks, sharedRelationshipWidth, type RiverRouteCache } from './knowledgeRiverRoutes';

type Focus = { node: string | null; edge: string | null; labels: boolean; font?: number; labelDensity?: number };
export type GalaxyPerspective = 'top' | 'side';
type Callbacks = { camera?: (perspective: GalaxyPerspective | null) => void; node: (id: string) => void;
  edge: (id: string, memberIds?: string[]) => void; clear: () => void };
const KNOWLEDGE_MATERIAL_EXTENT = 1.12;
const CAPTION_RISE = 2.5;

function paintKnowledgeCaption(ctx: CanvasRenderingContext2D, text: string, x: number, y: number,
  sphereRadius: number, font: number, glyphWidths: Map<string, number>) {
  const width = ctx.measureText(text).width;
  const radius = Math.max(sphereRadius + font, width * 0.95, width * width / (8 * CAPTION_RISE));
  const halfAngle = width / (2 * radius);
  const rise = radius * (1 - Math.cos(halfAngle));
  const glyphs = Array.from(text.normalize('NFC')).map(glyph => {
    let advance = glyphWidths.get(glyph);
    if (advance === undefined) {
      advance = ctx.measureText(glyph).width;
      glyphWidths.set(glyph, advance);
    }
    return { glyph, advance };
  });
  const rawWidth = glyphs.reduce((sum, item) => sum + item.advance, 0);
  if (!rawWidth || !width) return;
  const spacing = width / rawWidth;
  let offset = -width / 2;
  for (const { glyph, advance } of glyphs) {
    const step = advance * spacing;
    const angle = (offset + step / 2) / radius;
    offset += step;
    if (!glyph.trim()) continue;
    ctx.save();
    ctx.translate(x + width / 2 + Math.sin(angle) * radius,
      y + rise / 2 - radius * (1 - Math.cos(angle)));
    ctx.textAlign = 'center';
    ctx.strokeText(glyph, 0, 0);
    ctx.fillText(glyph, 0, 0);
    ctx.restore();
  }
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
  camera.up.set(0, 0, 1);
  camera.position.set(0, -0.000001, 110);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false;
  controls.zoomSpeed = 0.75;

  const sphere = new SphereGeometry(1, 14, 10);
  // Same four vertices as the Engraphis 2D directional arrow, in unit coordinates.
  const head = new Shape();
  head.moveTo(0, 0.5);
  head.lineTo(-1 / 3.2, -0.5);
  head.lineTo(0, -0.3);
  head.lineTo(1 / 3.2, -0.5);
  head.closePath();
  const arrowGeometry = new ShapeGeometry(head);
  const arrowNormal = new Vector3(), arrowSide = new Vector3(), arrowUp = new Vector3();
  const arrowBasis = new Matrix4();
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
  let perspective: GalaxyPerspective | null = 'top';
  const knowledgeTextures = new Map<string, CanvasTexture>();
  const prefersReducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

  type MeshShape = Mesh<BufferGeometry, MeshPhongMaterial | MeshBasicMaterial>;
  type VisibleNode = { node: SpatialNode; mesh: MeshShape; rim: Mesh<BufferGeometry, MeshBasicMaterial> | null };
  type VisibleLink = { id: string; from: VisibleNode; to: VisibleNode; width: number; arrowLength: number; arrowPosition: number; line: Line2;
    color: string; bend: number; planeBend: number; arrow: Mesh<BufferGeometry, MeshBasicMaterial>;
    directed: boolean; knowledge: boolean; records: string[]; direction: Vector3; arrowTravel: number;
    join?: { point: Vector3; tangent: Vector3; incoming: boolean };
    branchChoices?: string[]; branchWidth?: number; duplicateBranch?: boolean;
    paintedFrom?: Vector3; paintedTo?: Vector3; paintedJunction?: Vector3;
    path: Vector3[]; drawable: boolean; hasArrow: boolean };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  let activityHomes: readonly GraphActivityHome[] = [];
  const rivers: { line: Line2; path: Vector3[]; members: VisibleLink[]; width: number }[] = [];
  const riverRouteCache: RiverRouteCache = new Map();
  let knowledge: KnowledgePresentation | null = null;
  let layout: ReturnType<typeof createSpatialLayout> | null = null;
  let previousScene: GraphDepthScene | undefined;
  let paintSignature = '';
  let signature = '', frame = 0, layoutStart = 0, ticks = 0, width = 0, height = 0;
  let active = true, settling = false, fitted = false, fittedKnowledge = false, disposed = false, refitOnSettle = false;
  let chronologyInLayout = false;
  let cameraExplored = false;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let corePaint: { id: string; horizon: Mesh<BufferGeometry, MeshBasicMaterial>;
    rim: Mesh<BufferGeometry, MeshBasicMaterial> } | null = null;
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

  function writePath(line: Line2, path: Vector3[]) {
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
    caps.setX(0, 1);
    caps.setY(segments - 1, 1);
    caps.needsUpdate = true;
  }

  function drawSharedStrokes() {
    for (const river of rivers) river.line.visible = false;
    for (const link of links) {
      link.join = undefined;
      link.branchChoices = undefined;
      link.branchWidth = undefined;
      link.duplicateBranch = false;
      delete link.arrow.userData.choices;
    }
    const available = links.filter(link => link.directed && link.knowledge
      && (knowledge?.linkOpacity.get(link.id) ?? 1) > 0);
    const groups = selectRiverTrunks(available, chronologyInLayout ? KNOWLEDGE_INNER_RADIUS : 0, riverRouteCache);
    groups.forEach((group, index) => {
      let river = rivers[index];
      if (!river) {
        const material = group.leader.line.material.clone();
        material.onBeforeCompile = group.leader.line.material.onBeforeCompile;
        river = { line: new Line2(new LineGeometry(), material), path: [], members: [], width: 0 };
        content.add(river.line);
        rivers.push(river);
      }
      river.members = group.members;
      river.width = group.width;
      river.line.material.linewidth = group.width;
      river.line.material.color.set(group.leader.color);
      if (river.path !== group.path) {
        river.path = group.path;
        if (chronologyInLayout) clearSampledOpening(river.path, KNOWLEDGE_INNER_RADIUS);
        writePath(river.line, river.path);
      }
      river.line.visible = true;
      for (const link of group.members) link.join = { point: group.junction, tangent: group.tangent, incoming: group.incoming };
      const branches = new Map<string, VisibleLink[]>();
      for (const link of group.members) {
        const end = (group.incoming ? link.from : link.to).node.id;
        const branch = branches.get(end);
        if (branch) branch.push(link);
        else branches.set(end, [link]);
      }
      for (const members of branches.values()) if (members.length > 1) {
        const lead = members.reduce((best, link) => link.width > best.width ? link : best);
        lead.branchChoices = members.map(link => link.id);
        lead.branchWidth = sharedRelationshipWidth(members);
        if (!group.incoming) lead.arrow.userData.choices = lead.branchChoices;
        for (const link of members) link.duplicateBranch = link !== lead;
      }
      if (group.incoming) {
        const leader = group.leader;
        leader.arrow.userData.choices = group.members.map(link => link.id);
        leader.direction.copy(group.heading).negate();
        leader.arrowTravel = leader.arrowLength;
        leader.arrow.position.copy(group.path[0]).addScaledVector(leader.direction, leader.arrowTravel / 2);
      }
    });
    canvas.dataset.rivers = String(groups.length);
    canvas.dataset.arrivalRivers = String(groups.filter(group => group.incoming).length);
    canvas.dataset.bundledRelationships = String(groups.reduce((sum, group) => sum + group.members.length, 0));
  }

  function moveObjects() {
    for (const { node, mesh, rim } of nodes) {
      mesh.position.set(node.x, -node.y, node.z);
      rim?.position.copy(mesh.position);
    }
    drawSharedStrokes();
    for (const link of links) {
      const { id, from, to, arrowLength, arrowPosition, line, bend, planeBend, arrow, join } = link;
      if (link.duplicateBranch) {
        link.drawable = link.hasArrow = line.visible = arrow.visible = false;
        link.paintedFrom = undefined;
        continue;
      }
      if (link.paintedFrom?.equals(from.mesh.position) && link.paintedTo?.equals(to.mesh.position)
        && link.paintedJunction === join?.point) continue;
      (link.paintedFrom ??= new Vector3()).copy(from.mesh.position);
      (link.paintedTo ??= new Vector3()).copy(to.mesh.position);
      link.paintedJunction = join?.point;
      const a = join && !join.incoming ? join.point : from.mesh.position;
      const b = join?.incoming ? join.point : to.mesh.position;
      curve.v0.copy(a);
      curve.v2.copy(b);
      curve.v1.copy(a).lerp(b, 0.5);
      if (planeBend) {
        curve.v1.x -= (b.y - a.y) * planeBend;
        curve.v1.y += (b.x - a.x) * planeBend;
      }
      if (bend) {
        perpendicular.set(a.y - b.y, b.x - a.x, 0);
        if (!perpendicular.lengthSq()) perpendicular.set(1, 0, 0);
        curve.v1.addScaledVector(perpendicular.normalize(), bend);
      }
      const path = join ? branchCurve(join.incoming ? a : b, join.point, join.tangent, join.incoming)
        : chronologyInLayout ? routeAroundOpening(curve, KNOWLEDGE_INNER_RADIUS) : curve;
      const divisions = path !== curve ? 24 : planeBend || bend ? 16 : 1;
      path.arcLengthDivisions = divisions === 1 ? 1 : 32;
      path.updateArcLengths();
      const arc = path.getLength();
      const start = join && !join.incoming ? 0 : from.node.radius;
      const end = Math.max(start, arc - (join?.incoming ? 0 : to.node.radius));
      link.drawable = end > start;
      const individualArrow = !join?.incoming && link.directed && arrowLength > 0 && end - start >= arrowLength;
      link.hasArrow = individualArrow || Boolean(join?.incoming && arrow.userData.choices);
      if (individualArrow) {
        const tip = start + arrowLength + (end - start - arrowLength) * arrowPosition;
        path.getPointAt(tip / arc, arrow.position);
        path.getPointAt((tip - arrowLength) / arc, perpendicular);
        link.direction.subVectors(arrow.position, perpendicular);
        link.arrowTravel = link.direction.length();
        link.direction.normalize();
        arrow.position.lerp(perpendicular, 0.5);
      }
      link.path.length = divisions + 1;
      for (let i = 0; i <= divisions; i++) {
        link.path[i] = path.getPointAt(arc ? Math.min(1, (start + (end - start) * i / divisions) / arc) : 0, link.path[i]);
      }
      if (chronologyInLayout) clearSampledOpening(link.path, KNOWLEDGE_INNER_RADIUS);
      writePath(line, link.path);
      const available = (knowledge?.linkOpacity.get(id) ?? 1) > 0;
      line.visible = available && link.drawable;
      arrow.visible = available && link.hasArrow;
    }
  }

  function pixelsPerUnit(position: Vector3): number {
    const depth = -scratch.copy(position).applyMatrix4(camera.matrixWorldInverse).z;
    return height / (2 * Math.max(camera.near, depth) * Math.tan(camera.fov * Math.PI / 360));
  }

  function sizeStrokes() {
    const distance = camera.position.distanceTo(controls.target);
    const overhead = distance ? Math.max(0, camera.position.z - controls.target.z) / distance : 0;
    for (const river of rivers) if (river.line.visible) {
      // Recover the saved 00e0d8e1a common-stroke treatment in Top. Blend it
      // out as the camera turns to Front; individual Jev strokes stay in pixels.
      const center = river.path[Math.floor(river.path.length / 2)];
      const topScale = Math.max(1.85, Math.min(2.35, pixelsPerUnit(center)));
      river.line.material.linewidth = river.width * (1 + overhead * (topScale - 1));
      const emphasis = !neighbours.size || river.members.some(member => member.id === focus.edge
        || member.from.node.id === focus.node || member.to.node.id === focus.node);
      const strength = Math.max(...river.members.map(member => member.line.material.opacity));
      river.line.material.opacity = Math.min(1, strength * (1 + (emphasis ? 0.95 * overhead : 0)));
      const head = river.members.find(member => member.join?.incoming && member.arrow.userData.choices);
      if (head) setOpacity(head.arrow, river.line.material.opacity);
    }
    arrowNormal.set(0, 0, 1).applyQuaternion(camera.quaternion);
    for (const link of links) if (link.arrow.visible) {
      arrowSide.crossVectors(link.direction, arrowNormal);
      const span = arrowSide.length() * link.arrowTravel;
      if (!span) continue;
      arrowSide.normalize();
      arrowUp.crossVectors(arrowNormal, arrowSide);
      link.arrow.quaternion.setFromRotationMatrix(arrowBasis.makeBasis(arrowSide, arrowUp, arrowNormal));
      link.arrow.scale.setScalar(span);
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
    if (active && fitted && !cameraExplored) fit();
    schedule();
  }

  const captionGlyphWidths = new Map<string, number>();
  let captionFont = 0;
  function drawLabels() {
    if (!labelCtx || !width || !height) return;
    labelCtx.clearRect(0, 0, width, height);
    if (!focus.labels) return;
    const font = Math.max(12, focus.font || 13);
    if (captionFont !== font) {
      captionGlyphWidths.clear();
      captionFont = font;
    }
    labelCtx.font = `500 ${font}px system-ui`;
    labelCtx.textBaseline = 'middle';
    const reserved: { left: number; right: number; top: number; bottom: number }[] = [];
    if (chronologyInLayout && perspective === 'top') {
      // Keep knowledge names out of the same fixed opening as the routes.
      // Individual worker locations never decide which subject name can fit.
      const radius = KNOWLEDGE_INNER_RADIUS * pixelsPerUnit(scratch.set(0, 0, 0));
      const origin = scratch.set(0, 0, 0).project(camera);
      const x = (origin.x + 1) * width / 2, y = (1 - origin.y) * height / 2;
      const last = origin.z >= -1 && origin.z <= 1 ? Math.min(height, y + radius) : 0;
      for (let top = Math.max(0, y - radius); top < last; top += font + 3) {
        const bottom = Math.min(top + font + 3, y + radius);
        const dy = Math.max(0, top - y, y - bottom);
        const half = Math.sqrt(Math.max(0, radius * radius - dy * dy));
        reserved.push({ left: x - half, right: x + half, top, bottom });
      }
    }
    for (const { node, mesh } of nodes) {
      if (!node.layout_anchor?.curveRadius) continue;
      const radius = Math.max(8, node.radius * pixelsPerUnit(mesh.position));
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) continue;
      const x = (p.x + 1) * width / 2, y = (1 - p.y) * height / 2;
      const half = Math.max(radius, labelCtx.measureText(node.label || '').width / 2 + 4);
      reserved.push({ left: x - half, right: x + half, top: y - radius, bottom: y + radius + font });
    }
    const ordered = nodes.filter(entry => !entry.node.layout_anchor).sort((a, b) => Number(b.node.id === focus.node) - Number(a.node.id === focus.node)
      || Number(neighbours.has(b.node.id)) - Number(neighbours.has(a.node.id))
      || Math.max(b.node.nodeImportance?.value ?? 0, b.node.visual_jev_weight ?? 0)
      - Math.max(a.node.nodeImportance?.value ?? 0, a.node.visual_jev_weight ?? 0)
      || b.node.radius - a.node.radius);
    const candidates = ordered.flatMap(({ node, mesh }, rank) => {
      if (!mesh.visible) return [];
      const offset = node.radius * pixelsPerUnit(mesh.position);
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) return [];
      const x = (p.x + 1) * width / 2, y = (1 - p.y) * height / 2;
      const text = node.label || node.id;
      const isHilite = node.id === focus.node;
      const curved = offset >= Math.max(5, font * 0.42)
        && node.authority !== 'codegraph' && node.authority !== 'agentgraph';
      const captionWidth = Math.min(width / 3, isHilite ? 220 : 160, labelCtx.measureText(text).width);
      return [{ id: node.id,
        x: curved ? Math.max(0, Math.min(width - captionWidth, x - captionWidth / 2)) : x + offset + 1.6,
        y: curved ? y + offset + font / 2 + CAPTION_RISE + 2 : y,
        r: curved ? undefined : offset, sphereRadius: offset, curved, text, rank, isHilite,
        opacity: mesh.material.opacity }];
    });
    const labelLimit = Math.max(1, focus.labelDensity || 40);
    const priority = candidates.filter(candidate => candidate.isHilite || neighbours.has(candidate.id));
    const priorityIds = new Set(priority.map(candidate => candidate.id));
    const bounded = [...priority, ...candidates.filter(candidate => !priorityIds.has(candidate.id))]
      .slice(0, Math.max(labelLimit * 4, priority.length));
    const labels = window.EngraphisGraph.fitEntityLabels(bounded, (x, y) => ({ x, y }),
      text => labelCtx.measureText(text).width, width, height, font + 2 * CAPTION_RISE, 1, reserved);
    for (const { x, y, text, opacity, curved, sphereRadius } of labels.slice(0, labelLimit)) {
      labelCtx.globalAlpha = opacity;
      labelCtx.strokeStyle = '#0b161c'; labelCtx.lineWidth = 3;
      labelCtx.fillStyle = '#e0eded';
      if (curved) paintKnowledgeCaption(labelCtx, text, x, y, sphereRadius, font, captionGlyphWidths);
      else { labelCtx.strokeText(text, x, y); labelCtx.fillText(text, x, y); }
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
    cameraExplored = false;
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
        const ratios = layout.links.flatMap(({ edge, source, target }) =>
          edge.layer !== 'agentgraph' && !source.layout_anchor && !target.layout_anchor && edge.rest_length && edge.rest_length > 0
            ? [Math.hypot(source.x - target.x, source.y - target.y) / edge.rest_length] : []);
        ratios.sort((a, b) => a - b);
        if (ratios.length) canvas.dataset.planarDistanceRatios = JSON.stringify({
          count: ratios.length, low: ratios[Math.floor((ratios.length - 1) * 0.1)],
          median: ratios[Math.floor((ratios.length - 1) / 2)], high: ratios[Math.ceil((ratios.length - 1) * 0.9)],
          compressed: ratios.filter(ratio => ratio < 0.75).length,
          stretched: ratios.filter(ratio => ratio > 1.5).length,
        });
        else delete canvas.dataset.planarDistanceRatios;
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
      const commonStrokes = rivers.filter(river => river.line.visible).map(river => river.line.material.linewidth);
      canvas.dataset.riverPixels = commonStrokes.length
        ? `${Math.min(...commonStrokes).toFixed(2)},${Math.max(...commonStrokes).toFixed(2)}` : '';
      if (knowledge?.depth) {
        const observed = nodes.filter(({ mesh, node }) => mesh.visible && !node.layout_anchor);
        const workers = nodes.filter(({ node }) => node.layout_anchor && !node.layout_anchor.curveRadius);
        canvas.dataset.innerKnowledgeRim = String(Math.round(Math.min(...observed.map(({ node }) =>
          Math.hypot(node.x, node.y) - node.radius))));
        canvas.dataset.outerWorkerHome = String(Math.round(Math.max(0, ...workers.map(({ node }) => Math.hypot(node.x, node.y)))));
        const surface = observed.filter(({ node }) => node.z === 0);
        canvas.dataset.visibleDepthLevels = String(new Set(observed.map(({ node }) => Math.round(node.z))).size);
        canvas.dataset.surfaceNodes = String(surface.length);
        canvas.dataset.submergedNodes = String(observed.length - surface.length);
        canvas.dataset.surfaceMinOpacity = surface.length
          ? String(surface.reduce((minimum, { mesh }) => Math.min(minimum, mesh.material.opacity), 1)) : '';
      }
      const selectedNode = nodes.find(({ node }) => node.id === focus.node);
      const selectedLink = links.find(link => link.id === focus.edge);
      const selectedEdge = layout?.links.find(({ edge }) => edge.id === focus.edge)?.edge;
      if (selectedLink && selectedEdge) canvas.dataset.relationshipMetrics = JSON.stringify({
        id: selectedEdge.id, weight: selectedEdge.relationship_strength, distance: selectedEdge.rest_length,
        settledDistance: Math.hypot(selectedLink.from.node.x - selectedLink.to.node.x, selectedLink.from.node.y - selectedLink.to.node.y),
        spring: selectedEdge.spring_strength, baseWidth: selectedLink.width,
        paintedWidth: selectedLink.line.material.linewidth, arrowLength: selectedLink.arrowLength,
        arrowPosition: selectedLink.arrowPosition, arrowAspect: 1.6,
      });
      else delete canvas.dataset.relationshipMetrics;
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
      const { id, line, arrow, from, to, color, drawable, hasArrow } = link;
      const selected = id === focus.edge || Boolean(focus.edge && link.branchChoices?.includes(focus.edge));
      const matches = from.node.id === focus.node || to.node.id === focus.node;
      const available = knowledge?.linkOpacity.get(id) ?? 1;
      const muted = neighbours.size > 0;
      const emphasis = selected ? 0.96 : matches ? 0.85 : muted ? 0.06 : 0.4;
      const opacity = emphasis * available * Math.min(depthOpacity(from.node), depthOpacity(to.node));
      line.visible = available > 0 && drawable;
      arrow.visible = available > 0 && hasArrow;
      line.material.color.set(selected ? '#eff7f7' : color);
      // Use the same focus and selection treatment that Engraphis applies after the Jev transfer.
      const baseWidth = link.branchWidth ?? link.width;
      const width = focus.node ? matches ? baseWidth * 1.7 : Math.max(0.25, baseWidth * 0.35) : baseWidth;
      line.material.linewidth = selected ? Math.max(2, width * 1.6) : width;
      line.material.opacity = opacity;
      arrow.material.color.copy(line.material.color);
      setOpacity(arrow, opacity);
    }
    for (const river of rivers) if (river.line.visible) {
      river.line.material.opacity = Math.max(...river.members.map(member => member.line.material.opacity));
      river.line.material.color.set(river.members.some(member => member.id === focus.edge) ? '#eff7f7' : river.members[0].color);
      const head = river.members.find(member => member.join?.incoming && member.arrow.userData.choices);
      if (head) {
        head.arrow.material.color.copy(river.line.material.color);
        setOpacity(head.arrow, river.line.material.opacity);
      }
    }
    if (corePaint) {
      const opacity = !neighbours.size || neighbours.has(corePaint.id) ? 1 : 0.12;
      setOpacity(corePaint.horizon, opacity);
      setOpacity(corePaint.rim, opacity * 0.35);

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
    const nextPaint = JSON.stringify([scene.nodes.map(n => [n.id, n.label, n.authority, n.color, n.material_kind,
      n.material_role, n.material_surface, n.material_blue, n.material_orange, n.material_code_present,
      n.material_think_active, n.material_know_active, n.nodeImportance?.value, n.visual_jev_weight]),
    scene.links.map(e => [e.id, e.visual_width, e.material_color, e.material_authority, e.layer, e.layout_bend,
      galaxyRelationshipDirected(e), e.directional_arrow_length, e.directional_arrow_rel_pos, e.underlying_edge_ids])]);
    if (!changed && nextPaint === paintSignature) return;
    paintSignature = nextPaint;
    signature = nextSignature;
    const oldPositions = new Map(nodes.map(({ node }) => [node.id, { x: node.x, y: node.y, z: node.z }]));
    clearObjects();
    corePaint = null;
    layout = createSpatialLayout(scene, oldPositions, settling ? undefined : previousScene);
    previousScene = scene;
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
      // The capture already applied the user multiplier to the Jev transfer.
      const width = edge.visual_width ?? 1;
      const wire = new LineMaterial({ color, linewidth: width, transparent: true, depthWrite: false });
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
      const arrow = new Mesh(arrowGeometry, new MeshBasicMaterial({ color, transparent: true, depthWrite: false, side: DoubleSide }));
      arrow.userData.edge = edge.id;
      content.add(line, arrow);
      const pair = JSON.stringify([edge.source, edge.target].sort());
      const index = parallel.get(pair) ?? 0;
      parallel.set(pair, index + 1);
      const planeBend = scene.sharedPlane || scene.knowledgeDepth ? edge.layout_bend ?? 0 : 0;
      const bend = (index % 2 ? 1 : -1) * (edge.source < edge.target ? 1 : -1) * Math.min(8, 3 * Math.ceil(index / 2));
      return { id: edge.id, from: byId.get(edge.source)!, to: byId.get(edge.target)!, width,
        arrowLength: Math.max(0, edge.directional_arrow_length ?? 0.625),
        arrowPosition: Math.min(1, Math.max(0, edge.directional_arrow_rel_pos ?? 1)),
        direction: new Vector3(), arrowTravel: 0,
        knowledge: edge.layer !== 'agentgraph',
        records: (edge.underlying_edge_ids?.length ? edge.underlying_edge_ids : [edge.id])
          .map(id => `${edge.material_authority ?? edge.layer}:${id}`),
        line, color, bend, planeBend, arrow, directed: galaxyRelationshipDirected(edge), path: [],
        drawable: false, hasArrow: false };
    });
    moveObjects();
    refreshActivityHomes();
    updateFocus(focus);
    if (changed || settling) { ticks = 0; settling = !scene.sharedPlane && layout.nodes.length > 0; layoutStart = performance.now(); }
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

  // The original camera, Fit and label projection still read the same pinned
  // positions. Only the saved knowledge scene can start or replace a simulation.
  function refreshActivityHomes() {
    for (const entry of nodes) if (entry.node.layout_anchor) {
      content.remove(entry.mesh);
      entry.mesh.material.dispose();
    }
    nodes = nodes.filter(entry => !entry.node.layout_anchor);
    if (corePaint) {
      for (const mesh of [corePaint.horizon, corePaint.rim]) { content.remove(mesh); mesh.material.dispose(); }
      corePaint = null;
    }
    for (const { id, label, anchor } of activityHomes) {
      const node: SpatialNode = { id, label, authority: 'agentgraph', layout_anchor: anchor,
        x: anchor.x, y: anchor.y, z: 0, radius: anchor.radius };
      const mesh = new Mesh(sphere, new MeshBasicMaterial());
      mesh.visible = false;
      mesh.position.set(node.x, -node.y, node.z);
      content.add(mesh);
      nodes.push({ node, mesh, rim: null });
    }
    const core = nodes.find(({ node }) => node.layout_anchor?.curveRadius);
    if (core) {
      const horizon = new Mesh(sphere, new MeshBasicMaterial({ color: MAGNETIC_HORIZON_COLOR, transparent: true }));
      const rim = new Mesh(sphere, new MeshBasicMaterial({ color: 0x8660cb, side: BackSide, transparent: true }));
      horizon.scale.setScalar(core.node.radius * MAGNETIC_HORIZON_RATIO);
      rim.scale.setScalar(core.node.radius * (MAGNETIC_HORIZON_RATIO + 0.017));
      for (const mesh of [horizon, rim]) { mesh.position.copy(core.mesh.position); content.add(mesh); }
      corePaint = { id: core.node.id, horizon, rim };
    }
  }

  function setActivityHomes(next: readonly GraphActivityHome[]) {
    const prior = new Map(activityHomes.map(home => [home.id, home]));
    const sameRoster = next.length === prior.size && next.every(home => prior.has(home.id)
      && Boolean(prior.get(home.id)!.anchor.curveRadius) === Boolean(home.anchor.curveRadius));
    if (sameRoster && next.every(home => {
      const old = prior.get(home.id)!;
      return home.label === old.label && home.anchor.radius === old.anchor.radius;
    })) return;
    activityHomes = sameRoster ? next.map(home => {
      const { x, y } = prior.get(home.id)!.anchor;
      return { ...home, anchor: { ...home.anchor, x, y } };
    }) : next;
    refreshActivityHomes();
    paintFocus();
    canvas.dataset.nodes = String(nodes.length);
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
    for (const river of rivers) if (river.line.visible) consider(river.path, river.members.map(link => link.id), river.line.material.opacity);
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
    const ids = picked?.userData.choices ?? (typeof picked?.userData.edge === 'string' ? [picked.userData.edge] : nearbyLink());
    if (ids.length) callbacks.edge(ids[0], ids); else callbacks.clear();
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

  const projectActivityNodes: GraphActivityPositions = (ids, angles) => {
    const points = new Map<string, GraphActivityPoint>();
    if (active) for (const { node, mesh } of nodes) {
      if ((!mesh.visible && !node.layout_anchor) || !ids.includes(node.id)) continue;
      activityPoint.copy(mesh.position);
      const angle = node.layout_anchor && angles?.get(node.id);
      if (angle) {
        const { x, y } = activityPoint;
        activityPoint.set(x * Math.cos(angle) - y * Math.sin(angle), x * Math.sin(angle) + y * Math.cos(angle), activityPoint.z);
      }
      activityPoint.project(camera);
      if (activityPoint.z < -1 || activityPoint.z > 1) continue;
      const scale = pixelsPerUnit(mesh.position);
      points.set(node.id, { x: (activityPoint.x + 1) * width / 2, y: (1 - activityPoint.y) * height / 2,
        scale, radius: node.radius * scale, sceneCore: node.id === corePaint?.id,
      });
    }
    return points;
  };

  return {
    setScene, setActivityHomes, updateFocus, setKnowledgePresentation, projectActivityNodes, fit, zoom,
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
      clearObjects(); sphere.dispose(); arrowGeometry.dispose(); renderer.dispose();
    },
  };
}
