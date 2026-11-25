/**
 * Entity: Project Knowledge Graph
 * Relationship: This file draws the shared graph geometry and acquisition emphasis in WebGL and owns 3D camera interaction and picking.
 */

import {
  AmbientLight, BackSide, Box3, BufferGeometry, Color, ConeGeometry, CylinderGeometry,
  DirectionalLight, Group, Mesh, MeshBasicMaterial, MeshPhongMaterial,
  PerspectiveCamera, Quaternion, Raycaster, Scene, SphereGeometry, Spherical, Vector2, Vector3, WebGLRenderer,
} from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CODE_GRAPH_LAYER_COLOR, DEFAULT_SOLARPUNK_COLORS } from './knowledgeGraphProjection';
import type { KnowledgePresentation } from './knowledgeRange';
import type { GraphActivityPositions } from './MagneticGraphActivity';
import { createSpatialLayout, spatialLayoutSignature, type GraphDepthScene, type SpatialNode } from './knowledgeGraphSpatialLayout';

type Focus = { node: string | null; edge: string | null; labels: boolean; font?: number; labelDensity?: number };
type Callbacks = { node: (id: string) => void; edge: (id: string) => void; clear: () => void };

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
  camera.position.set(25, -25, 110);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = false;
  controls.zoomSpeed = 0.75;

  const sphere = new SphereGeometry(1, 14, 10);
  const cylinder = new CylinderGeometry(1, 1, 1, 7);
  const cone = new ConeGeometry(1, 1, 9);
  const up = new Vector3(0, 1, 0);
  const scratch = new Vector3();
  const cameraRotation = new Quaternion();
  const midpoint = new Vector3();
  const perpendicular = new Vector3();
  const raycaster = new Raycaster();
  const pointer = new Vector2();
  const segmentStart = new Vector3();
  const segmentEnd = new Vector3();
  const activityPoint = new Vector3();
  const labelCtx = labelCanvas.getContext('2d');
  const box = new Box3();
  const zoomDirection = new Vector3(0.33, -0.29, 1).normalize();
  const prefersReducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

  type MeshShape = Mesh<BufferGeometry, MeshPhongMaterial>;
  type VisibleNode = { node: SpatialNode; mesh: MeshShape; rim: Mesh<BufferGeometry, MeshBasicMaterial> | null };
  type VisibleLink = { id: string; from: VisibleNode; to: VisibleNode; width: number; mesh: MeshShape; second: MeshShape | null; bend: number; arrow: MeshShape };
  let nodes: VisibleNode[] = [], links: VisibleLink[] = [];
  let knowledge: KnowledgePresentation | null = null;
  let layout: ReturnType<typeof createSpatialLayout> | null = null;
  let signature = '', frame = 0, layoutStart = 0, ticks = 0, width = 0, height = 0;
  let active = true, settling = false, fitted = false, disposed = false, refitOnSettle = false;
  let focus: Focus = { node: null, edge: null, labels: true };
  let neighbours = new Set<string>();
  let down: { x: number; y: number } | null = null;

  function material(color: string) {
    return new MeshPhongMaterial({ color: new Color(color), emissive: color, emissiveIntensity: 0.12,
      specular: '#bdebf3', shininess: 30, transparent: true });
  }
  function setOpacity(mesh: Mesh<BufferGeometry, MeshPhongMaterial | MeshBasicMaterial>, opacity: number) {
    mesh.material.opacity = opacity;
    mesh.material.depthWrite = opacity > 0.8;
  }
  function clearObjects() {
    for (const child of content.children) {
      if (child instanceof Mesh) child.material.dispose();
    }
    content.clear();
  }
  function translation(mesh: MeshShape, from: Vector3, to: Vector3) {
    scratch.subVectors(to, from);
    const length = scratch.length();
    mesh.visible = length > 0.01;
    if (!mesh.visible) return;
    mesh.position.copy(from).lerp(to, 0.5);
    mesh.scale.y = length;
    mesh.quaternion.setFromUnitVectors(up, scratch.divideScalar(length));
  }

  function moveObjects() {
    for (const { node, mesh, rim } of nodes) {
      mesh.position.set(node.x, -node.y, node.z);
      rim?.position.copy(mesh.position);
    }
    for (const { id, from, to, width, mesh, second, bend, arrow } of links) {
      const a = from.mesh.position, b = to.mesh.position;
      let arrowFrom = a;
      if (second) {
        perpendicular.subVectors(b, a).cross(up);
        if (perpendicular.lengthSq() < 0.0001) perpendicular.set(1, 0, 0);
        midpoint.copy(a).lerp(b, 0.5).addScaledVector(perpendicular.normalize(), bend);
        translation(mesh, a, midpoint);
        translation(second, midpoint, b);
        arrowFrom = midpoint;
      } else translation(mesh, a, b);
      const length = a.distanceTo(b);
      arrow.visible = length > from.node.radius + to.node.radius + 2;
      if (arrow.visible) {
        const arrowLength = Math.min(4.6, Math.max(2.8, 1.5 + width));
        scratch.subVectors(b, arrowFrom).normalize();
        arrow.position.copy(b).addScaledVector(scratch, -to.node.radius - arrowLength / 2 - 0.35);
        arrow.quaternion.setFromUnitVectors(up, scratch);
        arrow.scale.set(1 + width * 0.18, arrowLength, 1 + width * 0.18);
      }
      if ((knowledge?.linkOpacity.get(id) ?? 1) === 0) {
        mesh.visible = arrow.visible = false;
        if (second) second.visible = false;
      }
    }
  }

  function pixelsPerUnit(position: Vector3): number {
    const depth = -scratch.copy(position).applyMatrix4(camera.matrixWorldInverse).z;
    return height / (2 * Math.max(camera.near, depth) * Math.tan(camera.fov * Math.PI / 360));
  }

  function sizeStrokes() {
    // The 2D stroke is in CSS pixels. Calibrate each tube at its projected midpoint.
    for (const link of links) {
      for (const mesh of [link.mesh, link.second]) {
        if (!mesh?.visible) continue;
        const radius = link.width / (2 * pixelsPerUnit(mesh.position));
        mesh.scale.x = radius;
        mesh.scale.z = radius;
      }
      if (link.arrow.visible) {
        const radius = (1.25 + link.width * 0.5) / pixelsPerUnit(link.arrow.position);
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
    let peripheral = 0;
    const placed: { x: number; y: number; w: number }[] = [];
    const ordered = [...nodes].sort((a, b) => Number(b.node.id === focus.node) - Number(a.node.id === focus.node)
      || Number(neighbours.has(b.node.id)) - Number(neighbours.has(a.node.id)) || b.node.radius - a.node.radius);
    for (const { node, mesh } of ordered) {
      if (placed.length >= (focus.labelDensity || 40)) break;
      const subdued = mesh.material.opacity < 0.45;
      if (subdued && peripheral >= 5) continue;
      const offset = node.radius * pixelsPerUnit(mesh.position);
      const p = scratch.copy(mesh.position).project(camera);
      if (p.z < -1 || p.z > 1) continue;
      const centerX = (p.x + 1) * width / 2, y = (1 - p.y) * height / 2;
      const label = (node.label || node.id).slice(0, 33) + ((node.label || node.id).length > 33 ? '…' : '');
      const w = labelCtx.measureText(label).width;
      if (y < font / 2 || y > height - font / 2) continue;
      const x = [centerX + offset + 3, centerX - offset - 3 - w].find(candidate =>
        candidate >= 0 && candidate + w <= width && !placed.some(item =>
          Math.abs(item.y - y) < font + 3 && item.x < candidate + w + 4 && item.x + item.w + 4 > candidate));
      if (x === undefined) continue;
      placed.push({ x, y, w });
      if (subdued) peripheral += 1;
      labelCtx.globalAlpha = subdued ? 0.42 : 1;
      labelCtx.strokeStyle = '#0b161c'; labelCtx.lineWidth = 3; labelCtx.strokeText(label, x, y);
      labelCtx.fillStyle = '#e0eded'; labelCtx.fillText(label, x, y);
    }
    labelCtx.globalAlpha = 1;
  }

  function fit() {
    if (!nodes.length || !width || !height) return;
    box.makeEmpty();
    for (const { mesh, node } of nodes) {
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
    for (const { mesh, node } of nodes) {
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
      canvas.dataset.zoomRatio = String(controls.maxDistance / Math.max(1, camera.position.distanceTo(controls.target)));
      const diameter = nodes.map(({ node, mesh }) => node.radius * 2 * pixelsPerUnit(mesh.position));
      const strokes = links.filter(link => link.mesh.visible).map(({ mesh }) => mesh.scale.x * 2 * pixelsPerUnit(mesh.position));
      if (diameter.length) canvas.dataset.nodePixels = `${Math.min(...diameter).toFixed(1)},${Math.max(...diameter).toFixed(1)}`;
      if (strokes.length) canvas.dataset.linkPixels = `${Math.min(...strokes).toFixed(2)},${Math.max(...strokes).toFixed(2)}`;
    }
    if (settling) schedule();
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
    for (const entry of nodes) {
      const selected = entry.node.id === next.node;
      const available = knowledge?.nodeOpacity.get(entry.node.id) ?? 1;
      const opacity = available * (selected ? 1 : neighbours.size && !neighbours.has(entry.node.id) ? 0.19 : 0.98);
      entry.mesh.visible = available > 0;
      setOpacity(entry.mesh, opacity);
      if (entry.rim) { entry.rim.visible = entry.mesh.visible; setOpacity(entry.rim, opacity * 0.9); }
    }
    for (const { id, mesh, second, arrow, from, to } of links) {
      const matches = id === next.edge || from.node.id === next.node || to.node.id === next.node;
      const available = knowledge?.linkOpacity.get(id) ?? 1;
      const muted = neighbours.size > 0;
      mesh.visible = available > 0 && mesh.scale.y > 0.01;
      if (second) second.visible = available > 0 && second.scale.y > 0.01;
      arrow.visible = available > 0 && from.mesh.position.distanceTo(to.mesh.position) > from.node.radius + to.node.radius + 2;
      setOpacity(mesh, available * (matches ? 1 : muted ? 0.10 : 0.6));
      if (second) setOpacity(second, mesh.material.opacity);
      setOpacity(arrow, available * (matches ? 1 : muted ? 0.10 : 0.7));
    }
    schedule();
  }

  function setKnowledgePresentation(value: KnowledgePresentation) {
    knowledge = value;
    updateFocus(focus);
  }

  function setScene(scene: GraphDepthScene) {
    const nextSignature = spatialLayoutSignature(scene);
    const changed = signature !== nextSignature;
    signature = nextSignature;
    const oldPositions = new Map(nodes.map(({ node }) => [node.id, { x: node.x, y: node.y, z: node.z }]));
    clearObjects();
    layout = createSpatialLayout(scene, oldPositions);
    nodes = layout.nodes.map(node => {
      const isKnow = node.material_role === 'KNOW_MATERIAL' || node.authority === 'knowgraph' || node.authority === 'graphiti';
      const color = node.authority === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : isKnow ? node.material_orange || DEFAULT_SOLARPUNK_COLORS.know
          : node.material_blue || node.color || DEFAULT_SOLARPUNK_COLORS.think;
      const mesh = new Mesh(sphere, material(color));
      mesh.scale.setScalar(node.radius);
      mesh.userData.node = node.id;
      content.add(mesh);
      const paired = node.material_role === 'PAIRED_CYBER_MATERIAL';
      const rim = isKnow || paired ? new Mesh(sphere, new MeshBasicMaterial({
        color: node.material_orange || DEFAULT_SOLARPUNK_COLORS.know, side: BackSide, transparent: true,
      })) : null;
      if (rim) { rim.scale.setScalar(node.radius * 1.055); content.add(rim); }
      return { node, mesh, rim };
    });
    const byId = new Map(nodes.map(node => [node.node.id, node]));
    const parallel = new Map<string, number>();
    links = layout.links.map(({ edge }) => {
      const color = edge.material_color || (edge.layer === 'codegraph' ? CODE_GRAPH_LAYER_COLOR
        : edge.layer === 'knowgraph' ? DEFAULT_SOLARPUNK_COLORS.knowRelationship : DEFAULT_SOLARPUNK_COLORS.thinkRelationship);
      const mesh = new Mesh(cylinder, material(color)), arrow = new Mesh(cone, material(color));
      mesh.userData.edge = edge.id; arrow.userData.edge = edge.id;
      content.add(mesh, arrow);
      const pair = JSON.stringify([edge.source, edge.target].sort());
      const index = parallel.get(pair) ?? 0;
      parallel.set(pair, index + 1);
      const second = index ? new Mesh(cylinder, material(color)) : null;
      if (second) { second.userData.edge = edge.id; content.add(second); }
      const bend = (index % 2 ? 1 : -1) * (edge.source < edge.target ? 1 : -1) * Math.min(16, 4 * Math.ceil(index / 2));
      return { id: edge.id, from: byId.get(edge.source)!, to: byId.get(edge.target)!, width: edge.visual_width ?? 1,
        mesh, second, bend, arrow };
    });
    moveObjects();
    updateFocus(focus);
    if (changed || settling) { ticks = 0; settling = nodes.length > 0; layoutStart = performance.now(); }
    canvas.dataset.settled = String(!settling);
    canvas.dataset.nodes = String(nodes.length);
    canvas.dataset.links = String(links.length);
    schedule();
  }

  function zoom(factor: number) {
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
    for (const link of links) for (const mesh of [link.mesh, link.second]) {
      if (!mesh?.visible) continue;
      segmentStart.copy(up).applyQuaternion(mesh.quaternion).multiplyScalar(mesh.scale.y / 2);
      segmentEnd.copy(mesh.position).add(segmentStart).project(camera);
      segmentStart.negate().add(mesh.position).project(camera);
      if (segmentStart.z > 1 || segmentEnd.z > 1 || segmentStart.z < -1 || segmentEnd.z < -1) continue;
      const dx = (segmentEnd.x - segmentStart.x) * width / 2, dy = (segmentEnd.y - segmentStart.y) * height / 2;
      const x = (pointer.x - segmentStart.x) * width / 2, y = (pointer.y - segmentStart.y) * height / 2;
      const t = Math.max(0, Math.min(1, (x * dx + y * dy) / (dx * dx + dy * dy || 1)));
      const distance = Math.hypot(x - t * dx, y - t * dy) + (mesh.material.opacity < 0.2 ? 2 : 0);
      if (distance < best) { nearest = link.id; best = distance; }
    }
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
    const edge = typeof picked?.userData.edge === 'string' ? picked.userData.edge : nearbyLink();
    if (edge) callbacks.edge(edge); else callbacks.clear();
  }
  function focusNode(event: MouseEvent) {
    const id = hitObject(event)?.userData.node;
    const selected = nodes.find(entry => entry.node.id === id);
    if (!selected) return;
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
  controls.addEventListener('start', () => { refitOnSettle = false; });
  resize();

  const projectActivityNodes: GraphActivityPositions = ids => {
    const points = new Map<string, { x: number; y: number }>();
    if (active) for (const { node, mesh } of nodes) {
      if (!mesh.visible || !ids.includes(node.id)) continue;
      activityPoint.copy(mesh.position).project(camera);
      if (activityPoint.z < -1 || activityPoint.z > 1) continue;
      points.set(node.id, { x: (activityPoint.x + 1) * width / 2, y: (1 - activityPoint.y) * height / 2 });
    }
    return points;
  };

  return {
    setScene, updateFocus, setKnowledgePresentation, projectActivityNodes, fit, zoom,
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
      clearObjects(); sphere.dispose(); cylinder.dispose(); cone.dispose(); renderer.dispose();
    },
  };
}
