/**
 * Entity: Project Knowledge Graph
 * Relationship: Projects the shared galaxy into WebGL, animates relevance depth, and owns 3D camera interaction and picking.
 */

import {
  AmbientLight, BackSide, Box3, BufferGeometry, CanvasTexture, Color, ConeGeometry,
  DirectionalLight, DoubleSide, Group, InstancedBufferAttribute, Mesh, MeshBasicMaterial, MeshPhongMaterial, MOUSE, Plane, PlaneGeometry,
  PerspectiveCamera, QuadraticBezierCurve3, Quaternion, Raycaster, Scene, ShaderMaterial, SphereGeometry, Spherical, SRGBColorSpace, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { Line2 } from 'three/addons/lines/Line2.js';
import { LineGeometry } from 'three/addons/lines/LineGeometry.js';
import { LineMaterial } from 'three/addons/lines/LineMaterial.js';
import { CODE_GRAPH_LAYER_COLOR, DEFAULT_SOLARPUNK_COLORS } from './knowledgeGraphProjection';
import { galaxyDepthOpacity, type KnowledgePresentation } from './knowledgeRange';
import {
  MAGNETIC_HORIZON_COLOR, MAGNETIC_HORIZON_RATIO, MAGNETIC_STREAM_STARTS, MAGNETIC_STREAM_SWEEP,
  MAGNETIC_STREAM_INNER_RADIUS, MAGNETIC_STREAM_SPACING, MAGNETIC_STREAM_RADIAL_SPAN,
} from './MagneticGraphActivity';
import { magneticWireCurvature, type GraphActivityPoint, type GraphActivityPositions } from './MagneticGraphActivity';
import { createSpatialLayout, galaxyRelationshipWidth, spatialLayoutChanges, type GalaxyLink, type GraphDepthScene, type SpatialNode, type SpatialPosition } from './knowledgeGraphSpatialLayout';

type Focus = { node: string | null; edge: string | null; labels: boolean; font?: number; labelDensity?: number };
export type GalaxyPerspective = 'top' | 'side';
export type GalaxyCameraState = {
  eye: [number, number, number]; target: [number, number, number];
  positions: Map<string, { x: number; y: number; z: number }>;
  minDistance?: number; maxDistance?: number; paperScale?: number;
};
type Callbacks = { selectNode: (id: string) => void; node: (id: string) => void; edge: (id: string) => void; clear: () => void;
  camera?: (paper: { x: number; y: number; zoom: number }, perspective: GalaxyPerspective | null) => void };
const KNOWLEDGE_MATERIAL_EXTENT = 1.12;
const POINTER_DRAG_THRESHOLD = 5;

function accretionMaterial() {
  return new ShaderMaterial({
    side: DoubleSide, transparent: true, depthWrite: false,
    uniforms: { energy: { value: 1 }, emphasis: { value: 1 }, phase: { value: 0 }, horizonRadius: { value: 0 } },
    vertexShader: `
      varying vec2 diskPoint;
      varying vec3 diskView;
      varying vec3 coreView;
      varying float facing;
      void main() {
        diskPoint = position.xy;
        coreView = (modelViewMatrix * vec4(0.0, 0.0, 0.0, 1.0)).xyz;
        facing = abs(dot(normalize(normalMatrix * vec3(0.0, 0.0, 1.0)), normalize(coreView)));
        vec3 warped = position;
        float r = length(diskPoint);
        float stretch = (r - 0.59) / 0.23;
        float lift = exp(-stretch * stretch);
        float lensHeight = mix(0.10, 1.0, smoothstep(0.02, 0.75, facing));
        warped.z = -0.44 * lensHeight * lift * diskPoint.y / max(r, 0.01);
        diskView = (modelViewMatrix * vec4(warped, 1.0)).xyz;
        gl_Position = projectionMatrix * vec4(diskView, 1.0);
      }`,
    fragmentShader: `
      varying vec2 diskPoint;
      varying vec3 diskView;
      varying vec3 coreView;
      varying float facing;
      uniform float energy;
      uniform float emphasis;
      uniform float phase;
      uniform float horizonRadius;
      float streamLight(float r, float angle, float start, float index) {
        float sweep = mod(angle - start + 6.2831853, 6.2831853);
        float progress = sweep / ${MAGNETIC_STREAM_SWEEP};
        float reach = smoothstep(0.0, 0.05, progress) * (1.0 - smoothstep(0.92, 1.0, progress));
        float radius = ${MAGNETIC_STREAM_INNER_RADIUS} + index * ${MAGNETIC_STREAM_SPACING}
          + progress * ${MAGNETIC_STREAM_RADIAL_SPAN};
        float distance = abs(r - radius);
        return reach * (0.18 * exp(-distance * distance / 0.0019)
          + 0.27 * exp(-distance * distance / 0.00025));
      }
      void main() {
        if (length(cross(normalize(diskView), coreView)) < horizonRadius) discard;
        float r = length(diskPoint);
        float a = atan(diskPoint.y, diskPoint.x);
        float body = smoothstep(0.46, 0.55, r) * (1.0 - smoothstep(0.63, 1.0, r));
        float filaments = 0.71 + 0.18 * sin(r * 82.0 - a * 2.0 + phase)
          + 0.11 * sin(r * 138.0 + a * 3.0 - phase);
        float band = (r - 0.56) / 0.041;
        float inner = exp(-band * band);
        float shear = 0.77 + 0.23 * sin(a - 0.6);
        vec3 violet = mix(vec3(0.27, 0.095, 0.65), vec3(0.78, 0.58, 1.0), inner * 0.76);
        float halo = 0.11 * smoothstep(0.49, 0.69, r) * (1.0 - smoothstep(0.78, 1.0, r));
        float streams = ${MAGNETIC_STREAM_STARTS.map((start, index) =>
          `streamLight(r, -a - phase * 0.09, ${start.toFixed(2)}, ${index.toFixed(1)})`).join(' + ')};
        float spiral = streams * smoothstep(0.45, 0.96, facing);
        float sideLight = mix(0.23, 1.0, smoothstep(0.01, 0.77, facing));
        violet = mix(violet, vec3(0.62, 0.42, 0.89), spiral * 0.43);
        gl_FragColor = vec4(violet, clamp((body * filaments * shear + halo + spiral * 0.38) * sideLight * energy * emphasis, 0.0, 0.88));
        #include <colorspace_fragment>
      }`,
  });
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
  controls.mouseButtons.LEFT = MOUSE.PAN;

  const sphere = new SphereGeometry(1, 14, 10);
  const accretionDisk = new PlaneGeometry(2, 2, 42, 42);
  const cone = new ConeGeometry(1, 1, 9);
  const up = new Vector3(0, 1, 0);
  const orbitFrame = new Quaternion().setFromUnitVectors(camera.up, up);
  const worldFrame = orbitFrame.clone().invert();
  const scratch = new Vector3();
  const cameraRotation = new Quaternion();
  const curve = new QuadraticBezierCurve3();
  const perpendicular = new Vector3();
  const raycaster = new Raycaster();
  const dragPlane = new Plane();
  const dragOffset = new Vector3();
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
    members?: GalaxyLink['members']; availability: number; records: Set<string>; opacity: number; branch?: Vector3;
    color: string; bend: number; planeBend: number; river?: Parameters<Window['EngraphisGraph']['relationshipRiverCurvature']>[1];
    arrow: Mesh<BufferGeometry, MeshBasicMaterial>;
    path: Vector3[]; drawable: boolean; hasArrow: boolean };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  const riverLines: Line2[] = [];
  const risingAttention = new Map<string, number>();
  const textureKeys = new Set<string>();
  let riversDirty = false;
  let knowledge: KnowledgePresentation | null = null;
  let layout: ReturnType<typeof createSpatialLayout> | null = null;
  let layoutScene: GraphDepthScene | undefined;
  const rememberedPositions = new Map<string, SpatialPosition>();
  let frame = 0, layoutStart = 0, ticks = 0, width = 0, height = 0;
  let active = true, settling = false, fitted = false, fittedKnowledge = false, disposed = false, refitOnSettle = false;
  let paperScale = 0;
  let lastCamera = '';
  let transition: { start: number; angle: Quaternion; initial: Vector3; distance: number;
    startZ: number; targetZ: number } | null = null;
  let cameraExplored = false;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let coreAnchor: SpatialNode['layout_anchor'];
  let corePaint: { id: string; horizon: Mesh<BufferGeometry, MeshBasicMaterial>;
    rim: Mesh<BufferGeometry, MeshBasicMaterial>; disk: Mesh<BufferGeometry, ShaderMaterial> } | null = null;
  let coordinating = false, diskEnergy = 1, diskPhase = 0;
  let down: { id: number; x: number; y: number; moved: boolean; node?: VisibleNode;
    rotation?: { x: number; y: number } } | null = null;
  let nodeClick: { id: string; paired: boolean; button?: HTMLButtonElement } | null = null;

  function material(color: string) {
    return new MeshPhongMaterial({ color: new Color(color), emissive: color, emissiveIntensity: 0.12,
      specular: '#bdebf3', shininess: 30, transparent: true });
  }
  function knowledgeMaterial(node: SpatialNode, fallback: string, style = 'solarpunk') {
    if (node.layout_anchor || (style === 'solarpunk' && (node.material_kind !== 'joined-cyber' || !node.material_role))) return material(fallback);
    const key = JSON.stringify([node.material_role, node.material_blue, node.material_orange, node.material_surface,
      node.material_code_present, style, fallback, node.turn_heat_active ? node.turn_heat : 0]);
    textureKeys.add(key);
    let texture = knowledgeTextures.get(key);
    if (!texture) {
      const artwork = document.createElement('canvas');
      artwork.width = artwork.height = 256;
      const ctx = artwork.getContext('2d');
      if (!ctx || !window.EngraphisGraph.paintKnowledgeMaterial(ctx, 128, 128, 104, { ...node, color: fallback }, style)) return material(fallback);
      texture = new CanvasTexture(artwork);
      texture.colorSpace = SRGBColorSpace;
      knowledgeTextures.set(key, texture);
    }
    // The Engraphis sprite already carries the lighting. Sample it in the projected
    // plane so its thin concentric rings keep their shape on the depth-tested mesh.
    const paint = new MeshBasicMaterial({ transparent: true, toneMapped: false });
    paint.userData.knowledgePaint = true;
    const materialTone = { value: 1 };
    paint.userData.materialTone = materialTone;
    paint.onBeforeCompile = shader => {
      shader.uniforms.knowledgePaint = { value: texture };
      shader.uniforms.materialTone = materialTone;
      const projection = 'varying vec3 knowledgePoint;\nvarying vec4 knowledgeCenter;\n';
      shader.vertexShader = projection + shader.vertexShader.replace('#include <project_vertex>', `
        #include <project_vertex>
        knowledgePoint = mvPosition.xyz;
        knowledgeCenter = vec4(modelViewMatrix[3].xyz, length(modelViewMatrix[0].xyz));
      `);
      shader.fragmentShader = 'uniform sampler2D knowledgePaint;\nuniform float materialTone;\n' + projection + shader.fragmentShader.replace(
        '#include <map_fragment>', `
        vec2 onPlane = knowledgePoint.xy * (knowledgeCenter.z / knowledgePoint.z) - knowledgeCenter.xy;
        vec2 materialUV = vec2(0.5) + onPlane * (${KNOWLEDGE_MATERIAL_EXTENT * 104 / 256} / knowledgeCenter.w);
        vec4 pigment = texture2D(knowledgePaint, materialUV);
        if (pigment.a < 0.012) discard;
        diffuseColor *= pigment;
        diffuseColor.rgb *= materialTone;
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
    riverLines.length = 0;
  }

  function updateRivers() {
    for (const river of riverLines) river.visible = false;
    for (const link of links) link.branch = undefined;
    if (neighbours.size) return;
    const byOrigin = new Map<VisibleNode, Array<{ links: VisibleLink[]; heading: Vector3 }>>();
    for (const link of links) {
      if (!link.availability) continue;
      const origin = link.from.mesh.position;
      const heading = new Vector3().subVectors(link.to.mesh.position, origin);
      if (heading.length() < link.from.node.radius + link.to.node.radius + 22) continue;
      if (coreAnchor?.curveRadius && magneticWireCurvature(link.from.node, link.to.node,
        { ...coreAnchor, radius: coreAnchor.curveRadius })) continue;
      heading.normalize();
      const groups = byOrigin.get(link.from) ?? [];
      const group = groups.find(item => item.links[0].color === link.color && item.heading.dot(heading) >= 0.94);
      if (group) group.links.push(link);
      else {
        groups.push({ links: [link], heading });
        byOrigin.set(link.from, groups);
      }
    }
    let index = 0;
    for (const [from, groups] of byOrigin) for (const group of groups) {
      if (group.links.length < 2) continue;
      const origin = from.mesh.position;
      const heading = new Vector3();
      let length = Infinity;
      for (const link of group.links) {
        const offset = new Vector3().subVectors(link.to.mesh.position, origin);
        length = Math.min(length, offset.length() - from.node.radius - link.to.node.radius);
        heading.add(offset.normalize());
      }
      heading.normalize();
      const start = origin.clone().addScaledVector(heading, from.node.radius);
      const junction = start.clone().addScaledVector(heading, Math.min(22, length * 0.28));
      if (coreAnchor?.curveRadius && junction.length() <= coreAnchor.curveRadius + 3) continue;
      let river = riverLines[index++];
      if (!river) {
        river = new Line2(new LineGeometry(), group.links[0].line.material.clone());
        river.material.onBeforeCompile = group.links[0].line.material.onBeforeCompile;
        riverLines.push(river);
        content.add(river);
      }
      const records = new Set(group.links.flatMap(link => [...link.records]));
      const width = group.links[0].width * galaxyRelationshipWidth(records.size);
      river.userData.width = width;
      river.userData.center = start.clone().lerp(junction, 0.5);
      river.material.color.set(group.links[0].color);
      river.material.opacity = Math.max(...group.links.map(link => link.line.material.opacity));
      const geometry = river.geometry;
      river.geometry = new LineGeometry().setPositions([...start.toArray(), ...junction.toArray()]);
      river.geometry.setAttribute('pathCaps', new InstancedBufferAttribute(new Float32Array([1, 0]), 2));
      geometry.dispose();
      river.visible = true;
      for (const link of group.links) link.branch = junction;
    }
  }
  function moveObjects() {
    for (const { node, mesh, rim } of nodes) {
      mesh.position.set(node.x, -node.y, node.z);
      rim?.position.copy(mesh.position);
    }
    updateRivers();
    riversDirty = false;
    for (const link of links) {
      const { from, to, width, line, bend, arrow } = link;
      const a = link.branch ?? from.mesh.position, b = to.mesh.position;
      const length = a.distanceTo(b);
      const planeBend = (coreAnchor?.curveRadius
        ? magneticWireCurvature(from.node, to.node, { ...coreAnchor, radius: coreAnchor.curveRadius })
        : undefined) ?? window.EngraphisGraph.relationshipRiverCurvature({ source: from.node, target: to.node }, link.river)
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
      const arrowLength = Math.min(4.6, Math.max(2.8, 1.5 + width));
      link.drawable = length > 0.01;
      link.hasArrow = length > (link.branch ? 0 : from.node.radius) + to.node.radius + arrowLength + 0.7;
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
      const divisions = planeBend || bend ? 16 : 1;
      link.path.length = divisions + 1;
      for (let i = 0; i <= divisions; i++) {
        link.path[i] = curve.getPoint(start + (end - start) * i / divisions, link.path[i]);
      }
      const starts = line.geometry.getAttribute('instanceStart'), ends = line.geometry.getAttribute('instanceEnd');
      if (starts?.count === divisions && ends?.count === divisions) {
        for (let i = 0; i < divisions; i++) {
          const start = link.path[i], end = link.path[i + 1];
          starts.setXYZ(i, start.x, start.y, start.z);
          ends.setXYZ(i, end.x, end.y, end.z);
        }
        starts.needsUpdate = true;
        line.geometry.computeBoundingSphere();
      } else {
        line.geometry.dispose();
        line.geometry = new LineGeometry().setPositions(link.path.flatMap(point => point.toArray()));
        const caps = new Float32Array(divisions * 2);
        caps[caps.length - 1] = 1;
        line.geometry.setAttribute('pathCaps', new InstancedBufferAttribute(caps, 2));
      }
      const caps = line.geometry.getAttribute('pathCaps');
      caps.setX(0, link.branch ? 0 : 1);
      caps.needsUpdate = true;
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
    for (const river of riverLines) if (river.visible) {
      river.material.linewidth = river.userData.width * screenScale(river.userData.center);
    }
    for (const link of links) {
      if (link.line.visible) {
        const middle = (link.path.length - 1) / 2;
        const center = perpendicular.copy(link.path[Math.floor(middle)]).lerp(link.path[Math.ceil(middle)], 0.5);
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
    let peripheral = 0;
    const ordered = [...nodes].sort((a, b) => Number(b.node.id === focus.node) - Number(a.node.id === focus.node)
      || Number(neighbours.has(b.node.id)) - Number(neighbours.has(a.node.id))
      || Math.max(b.node.nodeImportance?.value ?? 0, b.node.visual_jev_weight ?? 0)
      - Math.max(a.node.nodeImportance?.value ?? 0, a.node.visual_jev_weight ?? 0)
      || b.node.radius - a.node.radius);
    const candidates = ordered.flatMap(({ node, mesh }, rank) => {
      if (!mesh.visible) return [];
      const subdued = mesh.material.opacity < 0.45;
      if (subdued && peripheral++ >= 5) return [];
      const offset = node.radius * pixelsPerUnit(mesh.position);
      if (offset < 5 && !neighbours.has(node.id) && rank > (focus.labelDensity || 40) / 2) return [];
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) return [];
      return [{ x: (p.x + 1) * width / 2 + offset + 1.6, y: (1 - p.y) * height / 2,
        r: offset, text: node.label || node.id, rank, isHilite: node.id === focus.node, opacity: mesh.material.opacity }];
    });
    const labels = window.EngraphisGraph.fitEntityLabels(candidates, (x, y) => ({ x, y }),
      text => labelCtx.measureText(text).width, width, height, font + 3, 1, reserved);
    for (const { x, y, text, opacity } of labels.slice(0, focus.labelDensity || 40)) {
      labelCtx.globalAlpha = opacity;
      labelCtx.strokeStyle = '#0b161c'; labelCtx.lineWidth = 3; labelCtx.strokeText(text, x, y);
      labelCtx.fillStyle = '#e0eded'; labelCtx.fillText(text, x, y);
    }
    labelCtx.globalAlpha = 1;
  }

  function fit() {
    if (!nodes.length || !width || !height) return;
    transition = null;
    const visible = nodes.filter(({ mesh, node }) => mesh.visible || node.layout_anchor);
    if (!visible.length) return;
    const surface = visible.filter(({ node }) => node.z >= -12 || neighbours.has(node.id) || node.layout_anchor);
    const candidates = surface.length >= 8 ? surface : visible;
    const median = (values: number[]) => values.sort((a, b) => a - b)[Math.floor(values.length / 2)];
    box.makeEmpty();
    for (const { mesh, node } of candidates) {
      box.expandByPoint(scratch.copy(mesh.position).addScalar(node.radius));
      box.expandByPoint(scratch.copy(mesh.position).addScalar(-node.radius));
    }
    const direction = scratch.copy(camera.position).sub(controls.target).normalize().clone();
    const sideOn = Math.abs(direction.z) < 0.06;
    if (candidates.length >= 8) controls.target.set(median(candidates.map(entry => entry.mesh.position.x)),
      median(candidates.map(entry => entry.mesh.position.y)), median(candidates.map(entry => entry.mesh.position.z)));
    else box.getCenter(controls.target);
    if (sideOn) controls.target.z = 0;
    camera.position.copy(controls.target).add(direction);
    camera.lookAt(controls.target);
    cameraRotation.copy(camera.quaternion).invert();
    const viewport = canvas.getBoundingClientRect();
    const rail = canvas.parentElement?.querySelector('.knowledge-viewport-tools')?.getBoundingClientRect();
    const drawer = canvas.closest('.knowledge-authority-graph')?.querySelector('aside')?.getBoundingClientRect();
    const left = rail ? Math.max(0, rail.right - viewport.left + 6) : 0;
    const right = drawer && drawer.width > 0 && drawer.right > viewport.left
      ? Math.max(0, Math.min(width * 0.52, viewport.right - drawer.left + 6)) : 0;
    const usable = Math.max(width * 0.38, width - left - right);
    const tangentY = Math.tan(camera.fov * Math.PI / 360) * 0.86;
    const tangentX = tangentY * camera.aspect * usable / width;
    let essentialDistance = 24;
    const bounds: number[] = [];
    for (const { mesh, node } of candidates) {
      const offset = scratch.copy(mesh.position).sub(controls.target).applyQuaternion(cameraRotation);
      const limit = offset.z + node.radius + Math.max(
        (Math.abs(offset.x) + node.radius) / tangentX, (Math.abs(offset.y) + node.radius) / tangentY);
      if (node.layout_anchor?.curveRadius || neighbours.has(node.id)) essentialDistance = Math.max(essentialDistance, limit);
      bounds.push(limit);
    }
    bounds.sort((a, b) => a - b);
    const deepest = sideOn ? Math.max(0, ...visible.map(({ node }) => -node.z)) : 0;
    const distance = Math.max(essentialDistance, bounds[Math.ceil(bounds.length * 0.9) - 1],
      deepest / (1.32 * Math.tan(camera.fov * Math.PI / 360)));
    if (sideOn) controls.target.z = sideTargetZ(distance);
    controls.minDistance = Math.max(3, distance * 0.07);
    controls.maxDistance = distance * 3;
    const shift = (left - right) * distance * Math.tan(camera.fov * Math.PI / 360) / height;
    controls.target.addScaledVector(perpendicular.set(1, 0, 0).applyQuaternion(camera.quaternion), -shift);
    camera.position.copy(controls.target).addScaledVector(direction, distance);
    camera.far = Math.max(4000, distance * 8);
    camera.updateProjectionMatrix();
    controls.update();
    paperScale = 0;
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
      if (changed) paintFocus();
    }
    if (!fitted && nodes.length && (!prefersReducedMotion || !settling)) {
      fit();
      refitOnSettle = settling;
    }
    if (!prefersReducedMotion || !settling) {
      if (riversDirty) moveObjects();
      camera.updateMatrixWorld();
      const eye = scratch.copy(camera.position).sub(controls.target);
      const angle = Math.atan2(Math.hypot(eye.x, eye.y), Math.abs(eye.z)) * 180 / Math.PI;
      const presetTone = 1 - 0.08 * (1 - Math.min(1, angle / 20)) - 0.18 * Math.max(0, (angle - 65) / 25);
      for (const { mesh, node } of nodes) {
        const tone = mesh.material.userData.materialTone;
        if (tone) tone.value = neighbours.has(node.id) || node.turn_heat_active
          || node.material_think_active || node.material_know_active ? 1 : presetTone;
      }
      sizeStrokes();
      if (risingAttention.size) {
        let fading = false;
        for (const link of links) {
          const expires = Math.max(risingAttention.get(link.from.node.id) ?? 0, risingAttention.get(link.to.node.id) ?? 0);
          const amount = Math.max(0, (expires - began) / 1700);
          link.line.material.opacity = Math.min(0.94, link.opacity * (1 + 0.48 * amount));
          link.arrow.material.opacity = link.line.material.opacity;
        }
        for (const [id, expires] of risingAttention) {
          if (began >= expires) risingAttention.delete(id);
          else fading = true;
        }
        if (fading) schedule();
      }
      renderer.render(graph, camera);
      drawLabels();
      canvas.dataset.drawMs = String(Math.round((performance.now() - began) * 10) / 10);
      canvas.dataset.drawCalls = String(renderer.info.render.calls);
      canvas.dataset.geometries = String(renderer.info.memory.geometries);
      canvas.dataset.camera = camera.position.toArray().map(value => value.toFixed(3)).join(',');
      canvas.dataset.cameraTarget = controls.target.toArray().map(value => value.toFixed(3)).join(',');
      canvas.dataset.overheadAngle = angle.toFixed(1);
      const scale = pixelsPerUnit(controls.target);
      paperScale ||= scale;
      const stamp = [canvas.dataset.camera, ...controls.target.toArray(), scale / paperScale].join(',');
      if (stamp !== lastCamera) {
        lastCamera = stamp;
        callbacks.camera?.({ x: -controls.target.x * scale, y: controls.target.y * scale, zoom: scale / paperScale },
          angle <= 0.05 && camera.position.z > controls.target.z ? 'top' : angle >= 89.95 ? 'side' : null);
      }
      canvas.dataset.zoomRatio = String(controls.maxDistance / Math.max(1, camera.position.distanceTo(controls.target)));
      const diameter = nodes.map(({ node, mesh }) => node.radius * 2 * pixelsPerUnit(mesh.position));
      const strokes = links.filter(link => link.line.visible).map(({ line }) => line.material.linewidth);
      canvas.dataset.rivers = String(riverLines.filter(line => line.visible).length);
      canvas.dataset.connected = String(neighbours.size);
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
    if (corePaint) {
      const target = coordinating ? 1.31 : 1;
      const delta = target - diskEnergy;
      diskEnergy = prefersReducedMotion || Math.abs(delta) < 0.005 ? target : diskEnergy + delta * 0.12;
      if (coordinating && !prefersReducedMotion) diskPhase += 0.035;
      corePaint.disk.material.uniforms.energy.value = diskEnergy;
      corePaint.disk.material.uniforms.phase.value = diskPhase;
      if (diskEnergy !== target || (coordinating && !prefersReducedMotion)) schedule();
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
      const selected = id === focus.edge;
      const matches = from.node.id === focus.node || to.node.id === focus.node;
      const records = new Set<string>();
      let available = 0;
      for (const member of link.members ?? [{ id, records: [id] }]) {
        const opacity = knowledge?.linkOpacity.get(member.id) ?? 1;
        if (opacity > 0) for (const record of member.records) records.add(record);
        available = Math.max(available, opacity);
      }
      link.availability = available;
      link.records = records;
      const muted = neighbours.size > 0;
      const emphasis = selected ? 0.96 : matches ? 0.85 : muted ? 0.06 : 0.4;
      const opacity = emphasis * available * Math.min(depthOpacity(from.node), depthOpacity(to.node));
      line.visible = available > 0 && drawable;
      arrow.visible = available > 0 && hasArrow;
      line.material.color.set(color);
      link.paintWidth = width * galaxyRelationshipWidth(records.size);
      link.opacity = opacity;
      line.material.opacity = opacity;
      arrow.material.color.copy(line.material.color);
      setOpacity(arrow, opacity);
    }
    if (corePaint) {
      const opacity = !neighbours.size || neighbours.has(corePaint.id) ? 1 : 0.12;
      setOpacity(corePaint.horizon, opacity);
      setOpacity(corePaint.rim, opacity * 0.35);
      corePaint.disk.material.uniforms.emphasis.value = opacity;
    }
    riversDirty = true;
  }

  function setKnowledgePresentation(value: KnowledgePresentation) {
    if (!prefersReducedMotion && knowledge?.depth && value.depth) {
      const expires = performance.now() + 1700;
      for (const [id, target] of value.depth) {
        const before = knowledge.depth.get(id);
        if (before !== undefined && before < -5 && target - before > 5 && (value.nodeOpacity.get(id) ?? 1) > 0) {
          risingAttention.set(id, expires);
        }
      }
    }
    knowledge = value;
    updateFocus(focus);
  }

  function setScene(scene: GraphDepthScene) {
    for (const { node } of nodes) rememberedPositions.set(node.id, { x: node.x, y: node.y, z: node.z });
    // An arriving provider can temporarily omit the other layer. Keep its landmarks
    // available for the next projection without letting the cache grow indefinitely.
    while (rememberedPositions.size > 4000) rememberedPositions.delete(rememberedPositions.keys().next().value!);
    const local = layoutScene ? spatialLayoutChanges(layoutScene, scene) : rememberedPositions.size
      ? new Set(scene.nodes.filter(node => !rememberedPositions.has(node.id)).map(node => node.id)) : undefined;
    const changed = !local || local.size > 0;
    layoutScene = scene;
    clearObjects();
    corePaint = null;
    const priorAlpha = layout?.simulation.alpha() ?? 1;
    layout = createSpatialLayout(scene, rememberedPositions, local);
    if (!changed) layout.simulation.alpha(priorAlpha);
    coreAnchor = layout.nodes.find(node => node.layout_anchor?.curveRadius)?.layout_anchor;
    textureKeys.clear();
    nodes = layout.nodes.map(node => {
      const isKnow = node.material_role === 'KNOW_MATERIAL' || node.authority === 'knowgraph' || node.authority === 'graphiti';
      const paired = node.material_role === 'PAIRED_CYBER_MATERIAL';
      const amber = node.material_orange || DEFAULT_SOLARPUNK_COLORS.know;
      const color = node.authority === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : isKnow ? amber
          : node.material_blue || node.color || DEFAULT_SOLARPUNK_COLORS.think;
      const paint = knowledgeMaterial(node, color, scene.style);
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
    if (knowledgeTextures.size > 96) for (const [key, texture] of knowledgeTextures) {
      if (!textureKeys.has(key)) { texture.dispose(); knowledgeTextures.delete(key); }
    }
    if (!fittedKnowledge && !cameraExplored && nodes.some(({ node }) => !node.layout_anchor)) fitted = false;
    const byId = new Map(nodes.map(node => [node.node.id, node]));
    const rivers = coreAnchor ? window.EngraphisGraph.relationshipRiverGuides(layout.nodes, scene.links) : undefined;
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
      const planeBend = edge.layout_bend ?? scene.curve ?? 0;
      const bend = (index % 2 ? 1 : -1) * (edge.source < edge.target ? 1 : -1) * Math.min(16, 4 * Math.ceil(index / 2));
      const width = edge.visual_width ?? 1;
      return { id: edge.id, from: byId.get(edge.source)!, to: byId.get(edge.target)!, width, paintWidth: width,
        line, color, bend, planeBend, arrow, members: edge.members, availability: 1, opacity: 0, records: new Set<string>(),
        river: rivers?.get(edge.id), path: [], drawable: false, hasArrow: false };
    });
    moveObjects();
    const core = nodes.find(({ node }) => node.layout_anchor?.curveRadius);
    if (core) {
      const horizon = new Mesh(sphere, new MeshBasicMaterial({ color: MAGNETIC_HORIZON_COLOR, transparent: true }));
      const rim = new Mesh(sphere, new MeshBasicMaterial({ color: 0x8660cb, side: BackSide, transparent: true }));
      const disk = new Mesh(accretionDisk, accretionMaterial());
      horizon.scale.setScalar(core.node.radius * MAGNETIC_HORIZON_RATIO);
      rim.scale.setScalar(core.node.radius * (MAGNETIC_HORIZON_RATIO + 0.017));
      disk.scale.setScalar(core.node.radius);
      disk.material.uniforms.horizonRadius.value = core.node.radius * MAGNETIC_HORIZON_RATIO;
      for (const mesh of [horizon, rim, disk]) { mesh.position.copy(core.mesh.position); content.add(mesh); }
      corePaint = { id: core.node.id, horizon, rim, disk };
    }
    updateFocus(focus);
    if (changed) { ticks = 0; settling = nodes.length > 0 && nodes.length <= 800; layoutStart = performance.now(); }
    canvas.dataset.layoutScope = local ? String(scene.nodes.filter(node => local.has(node.id)).length) : 'full';
    canvas.dataset.settled = String(!settling);
    canvas.dataset.nodes = String(nodes.length);
    canvas.dataset.links = String(links.length);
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
  function nearbyLink(): string | null {
    let nearest: string | null = null, best = 6;
    for (const link of links) {
      if (!link.line.visible) continue;
      segmentStart.copy(link.path[0]).project(camera);
      for (let i = 1; i < link.path.length; i++) {
        segmentEnd.copy(link.path[i]).project(camera);
        if (segmentStart.z <= 1 && segmentEnd.z <= 1 && segmentStart.z >= -1 && segmentEnd.z >= -1) {
          const dx = (segmentEnd.x - segmentStart.x) * width / 2, dy = (segmentEnd.y - segmentStart.y) * height / 2;
          const x = (pointer.x - segmentStart.x) * width / 2, y = (pointer.y - segmentStart.y) * height / 2;
          const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (dx * dx + dy * dy || 1)));
          const distance = Math.hypot(x - t * dx, y - t * dy) + (link.line.material.opacity < 0.2 ? 2 : 0);
          if (distance < best) { nearest = link.id; best = distance; }
        }
        segmentStart.copy(segmentEnd);
      }
    }
    return nearest;
  }
  function pointRay(event: MouseEvent) {
    const rect = canvas.getBoundingClientRect();
    pointer.set((event.clientX - rect.left) * 2 / width - 1, 1 - (event.clientY - rect.top) * 2 / height);
    raycaster.setFromCamera(pointer, camera);
  }
  function hitObject(event: MouseEvent) {
    pointRay(event);
    return raycaster.intersectObjects(content.children.filter(child => child instanceof Mesh && child.visible
      && (child.userData.node || child.userData.edge)), false)[0]?.object;
  }
  function pick(event: PointerEvent) {
    const start = down;
    if (!start || start.id !== event.pointerId) return;
    start.moved ||= Math.hypot(start.x - event.clientX, start.y - event.clientY) > POINTER_DRAG_THRESHOLD;
    finishGesture(event);
    if (start.moved || event.button !== 0) { nodeClick = null; return; }
    const agents = canvas.closest('.knowledge-authority-canvas')?.querySelectorAll<HTMLButtonElement>(
      '.magnetic-graph-activity button:not([hidden]):not([aria-hidden="true"])');
    for (const button of [...(agents ?? [])].reverse()) {
      const rect = button.getBoundingClientRect();
      const x = (event.clientX - rect.left) * 2 / rect.width - 1;
      const y = (event.clientY - rect.top) * 2 / rect.height - 1;
      const id = button.dataset.entityId;
      if (id && x * x + y * y <= 1) { selectClick(id, button); return; }
    }
    const picked = hitObject(event);
    if (typeof picked?.userData.node === 'string') { selectClick(picked.userData.node); return; }
    nodeClick = null;
    const edge = typeof picked?.userData.edge === 'string' ? picked.userData.edge : nearbyLink();
    if (edge) callbacks.edge(edge); else callbacks.clear();
  }
  function selectClick(id: string, button?: HTMLButtonElement) {
    nodeClick = { id, button, paired: nodeClick?.id === id && nodeClick.button === button };
    callbacks.selectNode(id);
  }
  function inspectDoubleClick(event: MouseEvent) {
    const clicked = nodeClick;
    nodeClick = null;
    if (event.button !== 0 || !clicked?.paired) return;
    if (clicked.button?.isConnected) clicked.button.click();
    else callbacks.node(clicked.id);
  }
  function focusEntity(id: string) {
    const selected = nodes.find(entry => entry.node.id === id);
    if (!selected) return;
    transition = null;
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
  function remember(event: PointerEvent) {
    if (down) { down.moved = true; return; }
    down = { id: event.pointerId, x: event.clientX, y: event.clientY, moved: false };
    if (event.pointerType !== 'mouse') return;
    if (event.button === 2 || (event.button === 0 && event.shiftKey)) {
      down.rotation = { x: event.clientX, y: event.clientY };
      transition = null;
      cameraExplored = true;
      refitOnSettle = false;
      controls.enabled = false;
      canvas.setPointerCapture(event.pointerId);
      return;
    }
    if (event.button !== 0 || !event.altKey) return;
    const id = hitObject(event)?.userData.node;
    const entry = nodes.find(item => item.node.id === id && !item.node.layout_anchor);
    if (!entry) return;
    dragPlane.setFromNormalAndCoplanarPoint(camera.getWorldDirection(scratch), entry.mesh.position);
    if (!raycaster.ray.intersectPlane(dragPlane, scratch)) return;
    dragOffset.subVectors(entry.mesh.position, scratch);
    down.node = entry;
    transition = null;
    controls.enabled = false;
    canvas.setPointerCapture(event.pointerId);
  }
  function trackGesture(event: PointerEvent) {
    if (!down || down.id !== event.pointerId) return;
    down.moved ||= Math.hypot(down.x - event.clientX, down.y - event.clientY) > POINTER_DRAG_THRESHOLD;
    if (!down.moved) {
      if (event.pointerType === 'mouse') event.stopPropagation();
      return;
    }
    if (down.rotation) {
      const dx = event.clientX - down.rotation.x;
      const dy = event.clientY - down.rotation.y;
      down.rotation.x = event.clientX; down.rotation.y = event.clientY;
      const distance = Math.hypot(dx, dy);
      if (!distance) return;
      // Screen-space axes let any drag leave the pole. OrbitControls' fixed world-up
      // azimuth cannot tilt a perfectly overhead camera for a horizontal drag.
      perpendicular.set(dy, dx, 0).normalize().applyQuaternion(camera.quaternion);
      scratch.subVectors(camera.position, controls.target)
        .applyAxisAngle(perpendicular, -2 * Math.PI * distance / Math.max(1, height));
      camera.position.copy(controls.target).add(scratch);
      controls.update();
      schedule();
      return;
    }
    if (!down.node) return;
    pointRay(event);
    if (!raycaster.ray.intersectPlane(dragPlane, scratch)) return;
    scratch.add(dragOffset);
    const { node } = down.node;
    node.x = scratch.x; node.y = -scratch.y;
    cameraExplored = true;
    refitOnSettle = settling = false;
    canvas.dataset.settled = 'true';
    moveObjects();
    schedule();
  }
  function finishGesture(event: PointerEvent) {
    if (!down || down.id !== event.pointerId) return;
    if (down.moved || event.type === 'pointercancel') nodeClick = null;
    if (down.node || down.rotation) controls.enabled = active;
    down = null;
  }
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
    transition = null;
    cameraExplored = true;
    event.preventDefault();
    refitOnSettle = false;
    const view = new Spherical().setFromVector3(scratch.subVectors(camera.position, controls.target).applyQuaternion(orbitFrame));
    view.theta += axis[0] * 0.09;
    view.phi += axis[1] * 0.09;
    camera.position.copy(controls.target).add(scratch.setFromSpherical(view.makeSafe()).applyQuaternion(worldFrame));
    controls.update(); schedule();
  }
  const observer = new ResizeObserver(resize);
  const suppressContextMenu = (event: MouseEvent) => event.preventDefault();
  observer.observe(canvas);
  canvas.addEventListener('wheel', pinch, { capture: true, passive: false });
  canvas.addEventListener('pointerdown', remember, true);
  canvas.addEventListener('pointermove', trackGesture);
  canvas.addEventListener('pointercancel', finishGesture);
  canvas.addEventListener('lostpointercapture', finishGesture);
  canvas.addEventListener('contextmenu', suppressContextMenu);
  canvas.addEventListener('pointerup', pick);
  canvas.addEventListener('dblclick', inspectDoubleClick);
  canvas.addEventListener('keydown', keyboard);
  controls.addEventListener('change', schedule);
  controls.addEventListener('start', () => { transition = null; cameraExplored = true; refitOnSettle = false; });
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
    setScene, updateFocus, setKnowledgePresentation, projectActivityNodes, focusEntity, fit, zoom,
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
    captureView(): GalaxyCameraState {
      return { eye: camera.position.toArray(), target: controls.target.toArray(),
        positions: new Map(nodes.map(({ node }) => [node.id, { x: node.x, y: node.y, z: node.z }])),
        minDistance: controls.minDistance, maxDistance: controls.maxDistance, paperScale };
    },
    restoreView(state: GalaxyCameraState) {
      transition = null;
      cameraExplored = fitted = true;
      refitOnSettle = settling = false;
      canvas.dataset.settled = 'true';
      for (const [id, position] of state.positions) rememberedPositions.set(id, position);
      for (const { node } of nodes) {
        const position = state.positions.get(node.id);
        if (position && !node.layout_anchor) Object.assign(node, position);
      }
      camera.position.fromArray(state.eye);
      controls.target.fromArray(state.target);
      controls.minDistance = state.minDistance ?? controls.minDistance;
      controls.maxDistance = state.maxDistance ?? controls.maxDistance;
      paperScale = state.paperScale ?? 0;
      controls.update();
      moveObjects();
      schedule();
    },
    setCoordinationActive(value: boolean) { coordinating = value; schedule(); },
    setActive(value: boolean) {
      active = value; controls.enabled = value;
      if (value) { resize(); schedule(); }
      else { cancelAnimationFrame(frame); frame = 0; }
    },
    destroy() {
      disposed = true; cancelAnimationFrame(frame); observer.disconnect(); controls.dispose();
      canvas.removeEventListener('wheel', pinch, true);
      canvas.removeEventListener('pointerdown', remember, true); canvas.removeEventListener('pointerup', pick);
      canvas.removeEventListener('pointermove', trackGesture); canvas.removeEventListener('pointercancel', finishGesture);
      canvas.removeEventListener('lostpointercapture', finishGesture);
      canvas.removeEventListener('contextmenu', suppressContextMenu);
      canvas.removeEventListener('dblclick', inspectDoubleClick);
      canvas.removeEventListener('keydown', keyboard);
      clearObjects(); sphere.dispose(); accretionDisk.dispose(); cone.dispose(); renderer.dispose();
      for (const texture of knowledgeTextures.values()) texture.dispose();
      knowledgeTextures.clear();
    },
  };
}
