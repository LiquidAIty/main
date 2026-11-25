// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: Verifies pointer routing around the galaxy camera's overhead pole.
 */

import { afterEach, expect, it, vi } from 'vitest';
import { createKnowledgeGraphWebGL } from './knowledgeGraphWebGL';

vi.mock('three', async importOriginal => ({
  ...await importOriginal<typeof import('three')>(),
  WebGLRenderer: class {
    info = { render: { calls: 0 }, memory: { geometries: 0 } };
    setPixelRatio() {}
    getPixelRatio() { return 1; }
    setSize() {}
    render() {}
    dispose() {}
  },
}));

afterEach(() => { vi.unstubAllGlobals(); document.body.replaceChildren(); });

it.each([
  { button: 2, shiftKey: false, dx: 32, dy: 0 },
  { button: 0, shiftKey: true, dx: 0, dy: 32 },
])('tilts the overhead view with an explicit mouse rotation gesture (%j)', ({ button, shiftKey, dx, dy }) => {
  const frames = new Map<number, FrameRequestCallback>();
  let frameId = 0;
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
    frames.set(++frameId, callback);
    return frameId;
  });
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id));
  function draw() {
    const pending = [...frames.values()];
    frames.clear();
    for (const callback of pending) callback(performance.now());
  }
  const canvas = document.createElement('canvas');
  const labels = document.createElement('canvas');
  Object.defineProperties(canvas, { clientWidth: { value: 640 }, clientHeight: { value: 480 } });
  canvas.setPointerCapture = vi.fn();
  canvas.releasePointerCapture = vi.fn();
  labels.getContext = vi.fn(() => null);
  document.body.append(canvas, labels);
  const callbacks = { selectNode: vi.fn(), node: vi.fn(), edge: vi.fn(), clear: vi.fn() };
  const galaxy = createKnowledgeGraphWebGL(canvas, labels, callbacks);
  try {
    draw();
    expect(canvas.dataset.overheadAngle).toBe('0.0');
    const target = canvas.dataset.cameraTarget;
    const emit = (kind: string, x: number, y: number, mouseButton = button, shift = shiftKey) => {
      const event = new MouseEvent(kind, { button: mouseButton, shiftKey: shift, clientX: x, clientY: y, bubbles: true });
      Object.assign(event, { pointerId: 1, pointerType: 'mouse' });
      canvas.dispatchEvent(event);
    };
    emit('pointerdown', 220, 200);
    emit('pointermove', 220 + dx, 200 + dy);
    emit('pointerup', 220 + dx, 200 + dy);
    draw();
    expect(Number(canvas.dataset.overheadAngle)).toBeGreaterThan(20);
    expect(canvas.dataset.cameraTarget).toBe(target);
    const angle = canvas.dataset.overheadAngle;
    emit('pointerdown', 220, 200, 0, false);
    emit('pointermove', 248, 216, 0, false);
    emit('pointerup', 248, 216, 0, false);
    draw();
    expect(canvas.dataset.overheadAngle).toBe(angle);
    expect(canvas.dataset.cameraTarget).not.toBe(target);
    expect(callbacks.selectNode).not.toHaveBeenCalled();
    expect(callbacks.node).not.toHaveBeenCalled();
    expect(callbacks.clear).not.toHaveBeenCalled();
  } finally { galaxy.destroy(); }
});
