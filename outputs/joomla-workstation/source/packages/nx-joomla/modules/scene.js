// Entity: Projects
// Relationship: Displays an embedded-resource GLB from Joomla media with local orbit and zoom controls.
import { AmbientLight, Box3, DirectionalLight, LoadingManager, PerspectiveCamera, Scene, Vector3, WebGLRenderer } from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

async function display(host) {
  const url = new URL(host.dataset.projectScene, location.href);
  if (url.origin !== location.origin) throw new Error('Local model required');
  const response = await fetch(url, { redirect: 'error', credentials: 'same-origin' });
  if (!response.ok) throw new Error('Model unavailable');
  const bytes = await response.arrayBuffer();
  if (bytes.byteLength > 32 * 1024 * 1024 || new DataView(bytes).getUint32(0, true) !== 0x46546c67)
    throw new Error('Invalid GLB');
  const manager = new LoadingManager();
  manager.setURLModifier(resource => {
    if (!resource.startsWith('blob:') && !resource.startsWith('data:')) throw new Error('External GLB dependency');
    return resource;
  });
  const model = (await new GLTFLoader(manager).parseAsync(bytes, '')).scene;
  const box = new Box3().setFromObject(model);
  const size = box.getSize(new Vector3()).length();
  if (!Number.isFinite(size) || !size) throw new Error('Empty model');
  model.position.sub(box.getCenter(new Vector3()));
  const scene = new Scene();
  const sun = new DirectionalLight(0xffffff, 2.2);
  sun.position.set(3, 5, 4);
  scene.add(model, sun, new AmbientLight(0xffffff, 1.4));
  const camera = new PerspectiveCamera(40, 1, size / 1000, size * 100);
  camera.position.set(size, size * 0.7, size * 1.4);
  const renderer = new WebGLRenderer({ alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(2, devicePixelRatio));
  const canvas = renderer.domElement;
  canvas.style.cssText = 'display:block;width:100%;height:clamp(240px,42vh,640px)';
  canvas.setAttribute('aria-label', host.textContent.trim());
  host.prepend(canvas);
  const orbit = new OrbitControls(camera, canvas);
  orbit.minDistance = size * 0.05;
  orbit.maxDistance = size * 12;
  const draw = () => renderer.render(scene, camera);
  orbit.addEventListener('change', draw);
  const resize = new ResizeObserver(() => {
    if (!canvas.clientWidth || !canvas.clientHeight) return;
    camera.aspect = canvas.clientWidth / canvas.clientHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    draw();
  });
  resize.observe(canvas);
  window.addEventListener('pagehide', event => {
    if (event.persisted) return;
    resize.disconnect();
    orbit.dispose();
    model.traverse(o => {
      o.geometry?.dispose();
      for (const material of [o.material].flat().filter(Boolean)) {
        for (const value of Object.values(material)) if (value?.isTexture) value.dispose();
        material.dispose();
      }
    });
    renderer.dispose();
  });
}

for (const host of document.querySelectorAll('[data-project-scene]')) {
  display(host).catch(() => host.append(document.createTextNode('3D model unavailable.')));
}
