/**
 * Entity: Project Knowledge Graph
 * Relationship: Renders knowledge and live Magnetic activity, highlights hovered connections and opens the Inspector on a click.
 * Entity: CodeGraph
 * Relationship: Captures and restores the 3D camera across File navigation without changing the layout or camera of the saved knowledge scene.
 */

import {
  AmbientLight, OrthographicCamera, BackSide, Box3, BufferGeometry, CanvasTexture, Color, DoubleSide,
  DirectionalLight, Group, InstancedBufferAttribute, Matrix4, Mesh, MeshBasicMaterial, MeshPhongMaterial,
  MOUSE, TOUCH, PerspectiveCamera, QuadraticBezierCurve3, Quaternion, Raycaster, Scene, Shape, ShapeGeometry, SphereGeometry, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { CODE_GRAPH_LAYER_COLOR, AGENT_GRAPH_MATERIAL, DEFAULT_SOLARPUNK_COLORS } from './knowledgeGraphProjection';
import { galaxyDepthOpacity, type KnowledgePresentation } from './knowledgeRange';
import {
  agentStarRadius, fitPlanetCaption, horizonRadius, orbitalPosition, MAGNETIC_HORIZON_RATIO, planetPixels,
} from './MagneticGraphActivity';
import type { ActivityArrow, GraphActivityHome, GraphActivityPoint, GraphActivityPositions } from './MagneticGraphActivity';
import {
  createSpatialLayout, galaxyRelationshipDirected, KNOWLEDGE_INNER_RADIUS, spatialLayoutSignature,
  type GraphDepthScene, type SpatialNode,
} from './knowledgeGraphSpatialLayout';
import { branchCurve, clearSampledOpening, riverWidthAt, routeAroundOpening, selectRiverTrunks, sharedRelationshipWidth, type RiverRouteCache } from './knowledgeRiverRoutes';

type Focus = { node: string | null; edge: string | null; subjects?: ReadonlySet<string> | null; labels: boolean; font?: number; labelDensity?: number };
export type GalaxyPerspective = 'top' | 'front' | 'side';
export type GraphCameraView = {
  eye: Vector3; target: Vector3; minDistance: number; maxDistance: number; far: number;
};
type Callbacks = { camera?: (perspective: GalaxyPerspective | null) => void; node: (id: string, details: boolean) => void;
  edge: (id: string, memberIds?: string[]) => void; clear: () => void };
const KNOWLEDGE_MATERIAL_EXTENT = 1.12;
const KNOWLEDGE_STROKE_SCALE = 1.4;

const KNOWLEDGE_ARROW_SCALE = 1.55;

export function createKnowledgeGraphWebGL(canvas: HTMLCanvasElement, labelCanvas: HTMLCanvasElement, callbacks: Callbacks) {
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  const graph = new Scene();
  const content = new Group();
  graph.add(content, new AmbientLight(0xb5d8e0, 1.25));
  const light = new DirectionalLight(0xe2f3ff, 1.65);
  light.position.set(-120, 160, 180);
  graph.add(light);
  // OrbitControls retains its distance zoom and saved views. The inspection
  // camera gives all depths the same scale for the galaxy, labels and picks.
  const inspection = new OrthographicCamera();
  const camera = new PerspectiveCamera(34, 1, 0.1, 4000);
  let projection: PerspectiveCamera | OrthographicCamera = camera;
  const horizonGeometry = new SphereGeometry(1, 64, 36);
  camera.up.set(0, 0, 1);
  camera.position.set(0, -0.000001, 110);
  const controls = new OrbitControls(camera, canvas);
  controls.mouseButtons.LEFT = MOUSE.PAN;
  controls.mouseButtons.RIGHT = MOUSE.ROTATE;
  controls.touches.ONE = TOUCH.PAN;
  controls.touches.TWO = TOUCH.DOLLY_ROTATE;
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
  type VisibleLink = { activityTarget?: string; id: string; from: VisibleNode; to: VisibleNode; width: number; arrowLength: number; arrowPosition: number; line: Line2;
    color: string; bend: number; planeBend: number; arrow: Mesh<BufferGeometry, MeshBasicMaterial>;
    directed: boolean; knowledge: boolean; records: string[]; direction: Vector3; arrowTravel: number;
    join?: { point: Vector3; tangent: Vector3; incoming: boolean };
    branchChoices?: string[]; branchWidth?: number; duplicateBranch?: boolean;
    paintedFrom?: Vector3; paintedTo?: Vector3; paintedJunction?: Vector3;
    path: Vector3[]; drawable: boolean; hasArrow: boolean };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  let activityKey = '';
  let activityHomes: readonly GraphActivityHome[] = [];
  const projectedHomes = new Map<string, GraphActivityPoint>();
  let orbitAngles: ReadonlyMap<string, number> = new Map();
  let lights: ReadonlyMap<string, number> = new Map();
  const intensity = (id: string) => 1 + 0.52 * (lights.get(id) ?? 0);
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
  let landing = true;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let corePaint: { id: string; horizon: Mesh<SphereGeometry, MeshBasicMaterial | MeshPhongMaterial> } | null = null;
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
        vec2 onPlane = knowledgePoint.xy * (isOrthographic ? 1.0 : knowledgeCenter.z / knowledgePoint.z) - knowledgeCenter.xy;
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

  function writePath(line: Line2, path: Vector3[], startCap = true, endCap = true) {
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
      line.geometry.setAttribute('pathCaps', new InstancedBufferAttribute(new Float32Array(segments * 4).fill(1), 4));
      line.userData.endScale = undefined;
    }
    const caps = line.geometry.getAttribute('pathCaps');
    for (let i = 0; i < segments; i++) caps.setXY(i,
      i === 0 && startCap ? 1 : 0, i === segments - 1 && endCap ? 1 : 0);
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
      && !link.from.node.layout_anchor?.curveRadius && !link.to.node.layout_anchor?.curveRadius
      && !lights.has(link.from.node.id) && !lights.has(link.to.node.id)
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
        writePath(river.line, river.path, !group.incoming, false);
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
        leader.arrowTravel = leader.arrowLength * KNOWLEDGE_ARROW_SCALE;
        leader.arrow.position.copy(group.path[0]).addScaledVector(leader.direction, leader.arrowLength - leader.arrowTravel / 2);
      }
    });
    canvas.dataset.rivers = String(groups.length);
    canvas.dataset.arrivalRivers = String(groups.filter(group => group.incoming).length);
    canvas.dataset.bundledRelationships = String(groups.reduce((sum, group) => sum + group.members.length, 0));
  }

  function moveObjects(agentsOnly = false) {
    for (const { node, mesh, rim } of nodes) {
      if (agentsOnly && !node.layout_anchor) continue;
      // The age scale spans 96 units for opacity and time selection. The disk
      // uses half that height in space, independently of planet elevation.
      const height = chronologyInLayout && !node.layout_anchor ? Math.min(0, node.z) * 0.5 : node.z;
      const angle = node.layout_anchor && orbitAngles?.get(node.id);
      if (angle && node.layout_anchor?.eccentricity) {
        const current = orbitalPosition(node.layout_anchor, angle);
        mesh.position.set(current.x, -current.y, current.z);
      } else mesh.position.set(node.x, -node.y, height);
      rim?.position.copy(mesh.position);
    }
    if (!agentsOnly) drawSharedStrokes();
    for (const link of links) {
      if (agentsOnly && !link.activityTarget) continue;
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
      const avoidCore = chronologyInLayout && !from.node.layout_anchor?.curveRadius && !to.node.layout_anchor?.curveRadius;
      if (avoidCore && link.activityTarget && !join) {
        // Bend agent paths toward the outside of the same opening as the
        // knowledge rivers, independent of which end is the author.
        const side = Math.sign(a.y * b.x - a.x * b.y) || 1;
        curve.v1.copy(a).lerp(b, .5);
        curve.v1.x -= (b.y - a.y) * side * .22;
        curve.v1.y += (b.x - a.x) * side * .22;
        curve.v1.z = from.node.layout_anchor ? a.z * .72 + b.z * .28 : b.z * .72 + a.z * .28;
      }
      const path = join ? branchCurve(join.incoming ? a : b, join.point, join.tangent, join.incoming)
        : avoidCore ? routeAroundOpening(curve, KNOWLEDGE_INNER_RADIUS) : curve;
      const divisions = path !== curve ? 24 : planeBend || bend ? 16 : 1;
      path.arcLengthDivisions = divisions === 1 ? 1 : 32;
      path.updateArcLengths();
      const arc = path.getLength();
      const start = join && !join.incoming ? 0 : from.node.layout_anchor?.curveRadius ? horizonRadius : from.node.radius;
      const end = Math.max(start, arc - (join?.incoming ? 0 : to.node.radius));
      link.drawable = end > start;
      const individualArrow = !join?.incoming && link.directed && arrowLength > 0 && end - start >= arrowLength;
      link.hasArrow = individualArrow || Boolean(join?.incoming && arrow.userData.choices);
      if (individualArrow) {
        const tip = start + arrowLength + (end - start - arrowLength) * arrowPosition;
        const length = Math.min(tip - start, arrowLength * (link.knowledge ? KNOWLEDGE_ARROW_SCALE : 1));
        path.getPointAt(tip / arc, arrow.position);
        path.getPointAt((tip - length) / arc, perpendicular);
        link.direction.subVectors(arrow.position, perpendicular);
        link.arrowTravel = link.direction.length();
        link.direction.normalize();
        arrow.position.lerp(perpendicular, 0.5);
      }
      link.path.length = divisions + 1;
      for (let i = 0; i <= divisions; i++) {
        link.path[i] = path.getPointAt(arc ? Math.min(1, (start + (end - start) * i / divisions) / arc) : 0, link.path[i]);
      }
      if (avoidCore) clearSampledOpening(link.path, KNOWLEDGE_INNER_RADIUS);
      writePath(line, link.path, !join || join.incoming, !join || !join.incoming);
      const available = (knowledge?.linkOpacity.get(id) ?? 1) > 0;
      line.visible = available && link.drawable;
      arrow.visible = available && link.hasArrow;
    }
  }

  function pixelsPerUnit(position: Vector3): number {
    if (projection === inspection) return height / (2 * inspection.top);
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
      river.line.material.linewidth = KNOWLEDGE_STROKE_SCALE * river.width * (1 + overhead * (topScale - 1));
      const widest = Math.max(...river.members.map(member => member.line.visible ? member.line.material.linewidth : 0));
      const endScale = widest > 0 ? Math.min(1, widest / river.line.material.linewidth) : 1;
      if (river.line.userData.endScale !== endScale) {
        river.line.userData.endScale = endScale;
        const caps = river.line.geometry.getAttribute('pathCaps');
        for (let i = 0; i < caps.count; i++) {
          caps.setZ(i, riverWidthAt(i / caps.count, 1, endScale));
          caps.setW(i, riverWidthAt((i + 1) / caps.count, 1, endScale));
        }
        caps.needsUpdate = true;
      }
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
    if (active && fitted && !cameraExplored) fit(landing);
    schedule();
  }

  function projectPoint({ node, mesh }: VisibleNode): GraphActivityPoint | undefined {
    activityPoint.copy(mesh.position);
    const scale = pixelsPerUnit(activityPoint);
    activityPoint.project(projection);
    if (activityPoint.z < -1 || activityPoint.z > 1) return;
    const radius = node.layout_anchor?.planetRadius;
    return { x: (activityPoint.x + 1) * width / 2, y: (1 - activityPoint.y) * height / 2, scale,
      radius: radius ? planetPixels(radius, scale) : node.radius * scale, sceneCore: node.id === corePaint?.id };
  }

  function drawLabels() {
    if (!width || !height) return;
    projectedHomes.clear();
    const reserved: { left: number; right: number; top: number; bottom: number }[] = [];
    const knowledgeBodies: typeof reserved = [];
    const selection = focus.subjects ?? neighbours;
    const focused = selection.size > 0;
    for (const entry of nodes) {
      if (!entry.node.layout_anchor && !entry.mesh.visible) continue;
      const point = projectPoint(entry);
      if (!point) continue;
      if (entry.node.layout_anchor) projectedHomes.set(entry.node.id, point);
      const { x, y } = point;
      const radius = point.radius! * (point.sceneCore ? MAGNETIC_HORIZON_RATIO : 1);
      const boxes = entry.node.layout_anchor ? reserved : knowledgeBodies;
      if (!focused || entry.node.layout_anchor || selection.has(entry.node.id))
        boxes.push({ left: x - radius, right: x + radius, top: y - radius, bottom: y + radius });
    }
    if (!labelCtx) return;
    labelCtx.clearRect(0, 0, width, height);
    // Reserve the actual range and compass footprints at the current pointer size.
    const surface = canvas.getBoundingClientRect();
    for (const tool of canvas.parentElement?.querySelectorAll('.knowledge-viewport-tools > *') ?? []) {
      const box = tool.getBoundingClientRect();
      reserved.push({ left: 0, right: box.right - surface.left + 4, top: box.top - surface.top, bottom: box.bottom - surface.top });
    }
    labelCtx.font = '700 13px "Public Sans", system-ui';
    const coreY = corePaint && projectedHomes.get(corePaint.id)?.y;
    for (const { id, label, anchor } of activityHomes) {
      const point = projectedHomes.get(id);
      if (!point || anchor.curveRadius) continue;
      point.caption = fitPlanetCaption(point, point.radius!, label, text => labelCtx.measureText(text).width,
        width, height, reserved, coreY !== undefined && coreY !== null && point.y < coreY);
      point.caption.visible &&= focus.labels;
      if (point.caption.visible) {
        const { text, y, radius, side } = point.caption;
        labelCtx.fillStyle = '#f0faff';
        window.EngraphisGraph.paintCurvedName(labelCtx, { x: point.x, y, text, arc: { radius, side } });
      }
    }
    if (!focus.labels && !focused) return;
    reserved.push(...knowledgeBodies);
    const font = Math.max(12, focus.font || 13);
    labelCtx.font = `500 ${font}px system-ui`;
    labelCtx.textBaseline = 'middle';
    if (chronologyInLayout && perspective === 'top' && !focused) {
      // Keep knowledge names out of the same fixed opening as the routes.
      const radius = KNOWLEDGE_INNER_RADIUS * pixelsPerUnit(scratch.set(0, 0, 0));
      const origin = scratch.set(0, 0, 0).project(projection);
      const x = (origin.x + 1) * width / 2, y = (1 - origin.y) * height / 2;
      const last = origin.z >= -1 && origin.z <= 1 ? Math.min(height, y + radius) : 0;
      for (let top = Math.max(0, y - radius); top < last; top += font + 3) {
        const bottom = Math.min(top + font + 3, y + radius);
        const dy = Math.max(0, top - y, y - bottom);
        const half = Math.sqrt(Math.max(0, radius * radius - dy * dy));
        reserved.push({ left: x - half, right: x + half, top, bottom });
      }
    }
    const ordered = nodes.filter(entry => !entry.node.layout_anchor).sort((a, b) => Number(b.node.id === focus.node) - Number(a.node.id === focus.node)
      || Number(neighbours.has(b.node.id)) - Number(neighbours.has(a.node.id))
      || Math.max(b.node.nodeImportance?.value ?? 0, b.node.visual_jev_weight ?? 0)
      - Math.max(a.node.nodeImportance?.value ?? 0, a.node.visual_jev_weight ?? 0)
      || b.node.radius - a.node.radius);
    const candidates = ordered.flatMap(({ node, mesh }, rank) => {
      if (!mesh.visible || (focused && !selection.has(node.id))) return [];
      const offset = node.radius * pixelsPerUnit(mesh.position);
      const p = scratch.copy(mesh.position).project(projection);
      if (p.z < -1 || p.z > 1) return [];
      const name = Array.from(node.label || node.id);
      const text = !focused && name.length > 12 ? name.slice(0, 12).join('') + '…' : name.join('');
      return [{ id: node.id, x: (p.x + 1) * width / 2 + offset + 1.6, y: (1 - p.y) * height / 2,
        r: offset, text, rank, isHilite: node.id === focus.node, focused,
        opacity: focused ? 1 : mesh.material.opacity }];
    });
    const labelLimit = focused ? candidates.length : Math.max(1, focus.labelDensity || 40);
    const bounded = candidates.slice(0, labelLimit * 4);
    const labels = window.EngraphisGraph.fitEntityLabels(bounded, (x, y) => ({ x, y }),
      text => labelCtx.measureText(text).width, width, height, font + 3, 1, reserved);
    for (const label of labels.slice(0, labelLimit)) {
      const { x, y, text, opacity } = label;
      labelCtx.globalAlpha = opacity;
      if (label.arc) {
        labelCtx.fillStyle = '#edf7f8';
        window.EngraphisGraph.paintCurvedName(labelCtx,label);
        continue;
      }
      labelCtx.strokeStyle = '#0b161c'; labelCtx.lineWidth = 3; labelCtx.strokeText(text, x, y);
      labelCtx.fillStyle = '#e0eded'; labelCtx.fillText(text, x, y);
    }
    labelCtx.globalAlpha = 1;
  }

  function fit(initial = false) {
    if (!nodes.length || !width || !height) return;
    const visible = nodes.filter(({ mesh, node }) => mesh.visible || node.layout_anchor);
    if (!visible.length) return;
    const zoomDirection = camera.position.clone().sub(controls.target).normalize();
    landing = initial;
    const top = chronologyInLayout && zoomDirection.z > 0.9999 && corePaint;
    box.makeEmpty();
    for (const { mesh, node } of visible) {
      box.expandByPoint(scratch.copy(mesh.position).addScalar(node.radius));
      box.expandByPoint(scratch.copy(mesh.position).addScalar(-node.radius));
    }
    box.getCenter(controls.target);
    if (top) controls.target.set(0, 0, controls.target.z);
    camera.position.copy(controls.target).add(zoomDirection);
    camera.lookAt(controls.target);
    cameraRotation.copy(camera.quaternion).invert();
    const tangentY = Math.tan(camera.fov * Math.PI / 360) * 0.86;
    const tangentX = tangentY * camera.aspect;
    let distance = 24;
    const tools = canvas.parentElement?.querySelector<HTMLElement>('.knowledge-viewport-tools');
    const safeX = Math.max(40, width / 2 - (tools?.offsetWidth ?? 0) - 10);
    const safeY = Math.max(40, height / 2 - 10);
    const focal = height / (2 * Math.tan(camera.fov * Math.PI / 360));
    for (const { mesh, node } of visible) {
      const offset = scratch.copy(mesh.position).sub(controls.target).applyQuaternion(cameraRotation);
      if (top) {
        // Preserve the continuous full canvas behind Main. Fit contains the
        // whole graph. Landing gives the outer knowledge fringe some bleed,
        // but never spends the space needed by a planet and its curved name.
        const planet = node.layout_anchor?.planetRadius;
        const radius = planet ?? (node.layout_anchor ? horizonRadius : node.radius);
        const margin = planet ? 18 : 0;
        const fill = initial && !node.layout_anchor ? 1.13 : 1;
        distance = Math.max(distance, focal / fill * Math.max(
          (Math.abs(offset.x) + radius) / (safeX - margin),
          (Math.abs(offset.y) + radius) / (safeY - margin)));
        continue;
      }
      distance = Math.max(distance, (chronologyInLayout ? 0 : offset.z + node.radius) + Math.max(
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
        for (const { node } of nodes) if (!node.layout_anchor) { min = Math.min(min, node.z); max = Math.max(max, node.z); }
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
        if (refitOnSettle) { refitOnSettle = false; fit(landing); }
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
      fit(landing);
      refitOnSettle = settling;
    }
    if (!prefersReducedMotion || !settling) {
      camera.updateMatrixWorld();
      projection = chronologyInLayout ? inspection : camera;
      if (projection === inspection) {
        const half = camera.position.distanceTo(controls.target) * Math.tan(camera.fov * Math.PI / 360);
        inspection.top = half; inspection.bottom = -half;
        inspection.right = half * camera.aspect; inspection.left = -inspection.right;
        inspection.near = -camera.far; inspection.far = camera.far;
        inspection.position.copy(camera.position);
        inspection.quaternion.copy(camera.quaternion);
        inspection.updateProjectionMatrix();
        inspection.updateMatrixWorld();
      }
      canvas.dataset.projection = projection === inspection ? 'orthographic' : 'perspective';
      sizeStrokes();
      renderer.render(graph, projection);
      drawLabels();
      canvas.dataset.drawMs = String(Math.round((performance.now() - began) * 10) / 10);
      canvas.dataset.drawCalls = String(renderer.info.render.calls);
      canvas.dataset.geometries = String(renderer.info.memory.geometries);
      canvas.dataset.camera = camera.position.toArray().map(value => value.toFixed(3)).join(',');
      canvas.dataset.cameraTarget = controls.target.toArray().map(value => value.toFixed(3)).join(',');
      const eye = scratch.copy(camera.position).sub(controls.target);
      const angle = Math.atan2(Math.hypot(eye.x, eye.y), Math.abs(eye.z)) * 180 / Math.PI;
      canvas.dataset.overheadAngle = angle.toFixed(1);
      const direction = eye.normalize();
      const orientation = angle < 1 && eye.z > 0 ? 'top'
        : direction.y < -0.9998 ? 'front' : Math.abs(direction.z) < 0.017 ? 'side' : null;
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
        canvas.dataset.knowledgeTop = String(observed.length ? Math.max(...observed.map(({ mesh }) => mesh.position.z)) : 0);
        canvas.dataset.knowledgeBottom = String(observed.length ? Math.min(...observed.map(({ mesh }) => mesh.position.z)) : 0);
        canvas.dataset.planetHomes = JSON.stringify(workers.map(({ node, mesh }) => [node.label, ...mesh.position.toArray()]));
        canvas.dataset.horizon = corePaint ? JSON.stringify([...corePaint.horizon.position.toArray(), corePaint.horizon.scale.x]) : '';
        canvas.dataset.planetDepth = String(Math.max(0, ...workers.map(({ node }) => Math.abs(node.z))));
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
      entry.mesh.visible = available > 0 && !entry.node.layout_anchor?.curveRadius;
      if (entry.node.layout_anchor && entry.mesh.material.userData.knowledgePaint) {
        entry.mesh.material.color.setScalar(intensity(entry.node.id));
      }
      setOpacity(entry.mesh, opacity);
      if (entry.rim) { entry.rim.visible = entry.mesh.visible; setOpacity(entry.rim, opacity * 0.9); }
    }
    for (const link of links) {
      const { id, line, arrow, from, to, color, drawable, hasArrow } = link;
      const selected = id === focus.edge || Boolean(focus.edge && link.branchChoices?.includes(focus.edge));
      const matches = from.node.id === focus.node || to.node.id === focus.node;
      const available = knowledge?.linkOpacity.get(id) ?? 1;
      const muted = neighbours.size > 0;
      const emphasis = selected ? 0.96 : matches ? 0.85 : muted ? 0.06 : link.activityTarget ? 0.78 : 0.4;
      const opacity = emphasis * available * Math.min(depthOpacity(from.node), depthOpacity(to.node));
      line.visible = available > 0 && drawable;
      arrow.visible = available > 0 && hasArrow;
      line.material.color.set(selected ? '#eff7f7' : color);
      // Use the same focus and selection treatment that Engraphis applies after the Jev transfer.
      const baseWidth = link.branchWidth ?? link.width;
      const width = focus.node ? matches ? baseWidth * 1.7 : Math.max(0.25, baseWidth * 0.35) : baseWidth;
      line.material.linewidth = (selected ? Math.max(2, width * 1.6) : width) * (link.knowledge ? KNOWLEDGE_STROKE_SCALE : 1);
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
      corePaint.horizon.material.opacity = opacity;
      if (corePaint.horizon.material.userData.knowledgePaint) {
        corePaint.horizon.material.color.setScalar(intensity(corePaint.id));
      }
      corePaint.horizon.material.depthWrite = opacity > 0.8;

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
    links = layout.links.map(({ edge }) => makeLink(edge, byId, parallel, !!(scene.sharedPlane || scene.knowledgeDepth)));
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

  function makeLink(edge: GraphDepthScene['links'][number], byId: Map<string, VisibleNode>,
    parallel: Map<string, number>, plane: boolean): VisibleLink {
      const color = edge.material_color || (edge.layer === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : edge.layer === 'knowgraph' ? DEFAULT_SOLARPUNK_COLORS.knowRelationship : DEFAULT_SOLARPUNK_COLORS.thinkRelationship);
      // The capture already applied the user multiplier to the Jev transfer.
      const width = edge.visual_width ?? 1;
      const wire = new LineMaterial({ color, linewidth: width, transparent: true, depthWrite: false });
      wire.onBeforeCompile = shader => {
        shader.vertexShader = 'attribute vec4 pathCaps;\nvarying vec2 vPathCaps;\n'
          + shader.vertexShader.replace('void main() {', 'void main() {\nvPathCaps = pathCaps.xy;')
            .replace('offset *= linewidth;', 'offset *= linewidth * (position.y < 0.5 ? pathCaps.z : pathCaps.w);');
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
      const planeBend = plane ? edge.layout_bend ?? 0 : 0;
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
  }

  // Activity uses the native link meshes without adding edges to the knowledge simulation.
  function updateActivityLinks(arrows: readonly ActivityArrow[]) {
    const key = JSON.stringify(arrows.map(a => [a.from, a.to, a.kind]));
    if (key === activityKey) return false;
    activityKey = key;
    links = links.filter(link => {
      if (!link.activityTarget) return true;
      content.remove(link.line, link.arrow);
      link.line.geometry.dispose(); link.line.material.dispose(); link.arrow.material.dispose();
      return false;
    });
    if (!arrows.length) return true;
    const byId = new Map(nodes.map(entry => [entry.node.id, entry]));
    const parallel = new Map<string, number>();
    // Use the displayed widths after Engraphis applies the user's width control.
    // Assignments have no Jev score. Use a representative visible stroke.
    const widths = links.filter(link => link.knowledge && link.width > 0)
      .map(link => link.width).sort((a, b) => a - b);
    const visualWidth = widths[Math.floor(widths.length * 0.75)] ?? 1;
    for (const { from, to, kind } of arrows) {
      if (!byId.has(from) || !byId.has(to)) continue;
      const link = makeLink({ id: JSON.stringify([kind, from, to]), source: from, target: to,
        predicate: kind, directed: true, material_color: AGENT_GRAPH_MATERIAL.color, layout_bend: .07,
        visual_width: visualWidth, directional_arrow_length: 3, directional_arrow_rel_pos: .9 },
        byId, parallel, true);
      link.activityTarget = kind === 'consumption' ? from : to;
      link.directed = true;
      links.push(link);
    }
    return true;
  }

  // The original camera, Fit and label projection still read the same pinned
  // positions. Only the saved knowledge scene can start or replace a simulation.
  function refreshActivityHomes() {
    activityKey = '';
    updateActivityLinks([]);
    for (const entry of nodes) if (entry.node.layout_anchor) {
      content.remove(entry.mesh);
      entry.mesh.material.dispose();
    }
    nodes = nodes.filter(entry => !entry.node.layout_anchor);
    if (corePaint) {
      content.remove(corePaint.horizon); corePaint.horizon.material.dispose();
      corePaint = null;
    }
    // Planets are presentation anchors, outside all knowledge layout forces.
    const mostWork = Math.max(1, ...activityHomes.map(home => home.workCount ?? 0));
    for (const { id, label, anchor, workCount } of activityHomes) {
      const radius = anchor.curveRadius ? anchor.radius : agentStarRadius(workCount ?? 0, mostWork);
      const node: SpatialNode = { id, label, authority: 'agentgraph', layout_anchor: anchor,
        x: anchor.x, y: anchor.y, z: anchor.z ?? 0, radius };
      const paint = knowledgeMaterial({ ...node, ...AGENT_GRAPH_MATERIAL }, AGENT_GRAPH_MATERIAL.color);
      const mesh = new Mesh(sphere, paint);
      mesh.scale.setScalar(radius * (paint.userData.knowledgePaint ? KNOWLEDGE_MATERIAL_EXTENT : 1));
      mesh.visible = !anchor.curveRadius;
      mesh.userData.node = id;
      mesh.position.set(node.x, -node.y, node.z);
      content.add(mesh);
      nodes.push({ node, mesh, rim: null });
    }
    const core = nodes.find(({ node }) => node.layout_anchor?.curveRadius);
    if (core) {
      const horizon = new Mesh(horizonGeometry, knowledgeMaterial({ ...core.node, ...AGENT_GRAPH_MATERIAL }, AGENT_GRAPH_MATERIAL.color));
      horizon.renderOrder = 2;
      horizon.scale.setScalar(horizonRadius * (horizon.material.userData.knowledgePaint ? KNOWLEDGE_MATERIAL_EXTENT : 1));
      horizon.position.copy(core.mesh.position); content.add(horizon);
      corePaint = { id: core.node.id, horizon };
    }
  }

  function setActivityHomes(next: readonly GraphActivityHome[]) {
    const prior = new Map(activityHomes.map(home => [home.id, home]));
    const sameRoster = next.length === prior.size && next.every(home => prior.has(home.id)
      && Boolean(prior.get(home.id)!.anchor.curveRadius) === Boolean(home.anchor.curveRadius));
    if (sameRoster && next.every(home => {
      const old = prior.get(home.id)!;
      return home.label === old.label && home.workCount === old.workCount && home.anchor.radius === old.anchor.radius;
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
      segmentStart.copy(path[0]).project(projection);
      for (let i = 1; i < path.length; i++) {
        segmentEnd.copy(path[i]).project(projection);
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
    raycaster.setFromCamera(pointer, projection);
    return raycaster.intersectObjects(content.children.filter(child => child instanceof Mesh && child.visible
      && (child.userData.node || child.userData.edge)), false)[0]?.object;
  }
  function pick(event: PointerEvent) {
    const start = down;
    down = null;
    if (!start || event.button !== 0 || Math.hypot(start.x - event.clientX, start.y - event.clientY) > 5) return;
    const picked = hitObject(event);
    if (typeof picked?.userData.node === 'string') { callbacks.node(picked.userData.node, true); return; }
    const ids = picked?.userData.choices ?? (typeof picked?.userData.edge === 'string' ? [picked.userData.edge] : nearbyLink());
    const target = links.find(link => link.id === ids[0])?.activityTarget;
    if (target) callbacks.node(target, true);
    else if (ids.length) callbacks.edge(ids[0], ids); else callbacks.clear();
  }
  function hoverNode(event: PointerEvent) {
    if (event.buttons || event.pointerType === 'touch') return;
    const id = hitObject(event)?.userData.node;
    callbacks.node(typeof id === 'string' ? id : '', false);
  }
  const clearHover = (event: PointerEvent) => {
    if (event.relatedTarget instanceof Element && event.relatedTarget.closest('.magnetic-graph-activity')) return;
    callbacks.node('', false);
  };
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
  canvas.addEventListener('pointermove', hoverNode);
  canvas.addEventListener('pointerleave', clearHover);
  canvas.addEventListener('keydown', keyboard);
  controls.addEventListener('change', schedule);
  controls.addEventListener('start', () => { cameraExplored = true; refitOnSettle = false; });
  resize();

  const projectActivityNodes: GraphActivityPositions = (ids, angles = new Map(), arrows = [], light = new Map()) => {
    const points = new Map<string, GraphActivityPoint>();
    if (!active) return points;
    const changed = updateActivityLinks(arrows);
    const moved = angles.size !== orbitAngles.size || light.size !== lights.size ||
      activityHomes.some(({ id }) => angles.get(id) !== orbitAngles.get(id) || light.get(id) !== lights.get(id));
    if (changed || moved) {
      const regroup = changed || lights.size !== light.size
        || activityHomes.some(({ id }) => lights.has(id) !== light.has(id));
      orbitAngles = angles;
      lights = light;
      moveObjects(!regroup);
      if (regroup) updateFocus(focus);
      else {
        for (const {node, mesh} of nodes) if (node.layout_anchor && mesh.material.userData.knowledgePaint)
          mesh.material.color.setScalar(intensity(node.id));
        if (corePaint?.horizon.material.userData.knowledgePaint)
          corePaint.horizon.material.color.setScalar(intensity(corePaint.id));
        schedule();
      }
    }
    for (const id of ids) {
      const home = projectedHomes.get(id);
      if (home) points.set(id, home);
      else {
        const subject = nodes.find(entry => entry.node.id === id && entry.mesh.visible);
        const point = subject && projectPoint(subject);
        if (point) points.set(id, point);
      }
    }
    return points;
  };

  return {
    setScene, setActivityHomes, updateFocus, setKnowledgePresentation, projectActivityNodes, fit: () => fit(false), zoom,
    captureCamera(): GraphCameraView {
      return { eye: camera.position.clone(), target: controls.target.clone(),
        minDistance: controls.minDistance, maxDistance: controls.maxDistance, far: camera.far };
    },
    restoreCamera(view: GraphCameraView) {
      cameraExplored = fitted = true;
      refitOnSettle = false;
      controls.minDistance = view.minDistance;
      controls.maxDistance = view.maxDistance;
      controls.target.copy(view.target);
      camera.position.copy(view.eye);
      camera.far = view.far;
      camera.updateProjectionMatrix();
      controls.update();
      schedule();
    },
    orient(view: GalaxyPerspective) {
      cameraExplored = true;
      refitOnSettle = false;
      const distance = camera.position.distanceTo(controls.target);
      const direction = view === 'top' ? new Vector3(0, -0.000001, 1).normalize()
        : view === 'front' ? new Vector3(0, -1, 0) : new Vector3(Math.sqrt(3) / 2, 0.5, 0);
      camera.position.copy(controls.target).addScaledVector(direction, distance);
      controls.update();
      fit(view === 'top');
      schedule();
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
      canvas.removeEventListener('pointermove', hoverNode);
      canvas.removeEventListener('pointerleave', clearHover);
      canvas.removeEventListener('keydown', keyboard);
      clearObjects(); sphere.dispose(); horizonGeometry.dispose(); arrowGeometry.dispose(); renderer.dispose();
    },
  };
}
