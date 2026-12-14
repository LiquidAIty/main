// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: Verifies planet sizes, inclined orbital homes, horizon clearance and shared label placement.
 */
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import MagneticGraphActivity, { fitPlanetCaption, horizonRadius, magneticLayoutAnchors, orbitalPosition, planetPixels } from './MagneticGraphActivity';

vi.mock('../../features/agentbuilder/core/AgentBuilderRail', () => ({ ProfessionalGlyph: () => null }));
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it('places planet homes outward along a spiral around the unchanged core', () => {
  const workers = Array.from({ length: 5 }, (_, i) => ({ id: `agent${i}`, diameter: 22 }));
  const anchors = magneticLayoutAnchors('core', workers);
  expect(anchors.get('core')).toMatchObject({ x: 0, y: 0, radius: 44 });
  const distances = workers.map(worker => {
    const point = anchors.get(worker.id)!;
    return Math.hypot(point.x, point.y);
  });
  for (let i = 1; i < distances.length; i++) expect(distances[i]).toBeGreaterThan(distances[i - 1]);
});

it('spans the raised horizon in stable ascending order independently of knowledge counts', () => {
  const workers = Array.from({length: 7}, (_, i) => ({ id: String(i), diameter: 22 }));
  const before = magneticLayoutAnchors('core', workers);
  const resized = magneticLayoutAnchors('core', workers.map(w => ({ ...w, diameter: 42 })));
  const homes = workers.map(w => before.get(w.id)!);
  homes.forEach((home, i) => {
    const phase = Math.PI * (1 / 3 + 2.16 * (i / 6) ** 1.1);
    const distance = Math.hypot(home.x, home.y);
    expect(home.x / distance).toBeCloseTo(Math.cos(phase), 8);
    expect(home.y / distance).toBeCloseTo(Math.sin(phase), 8);
  });
  const center = before.get('core')!.z!;
  expect(center - horizonRadius).toBeCloseTo(0.15 * horizonRadius);
  expect(homes[6].z).toBeCloseTo(center + horizonRadius);
  expect(homes[0].z! - homes[0].planetRadius!).toBeGreaterThan(0);
  expect(homes.slice(1).every((p, i) => p.z! > homes[i].z!)).toBe(true);
  expect(Math.hypot(homes[6].x, homes[6].y)).toBeLessThan(6 * horizonRadius);
  for (const home of resized.values()) {
    if (!home.curveRadius) expect(Math.hypot(home.x, home.y)).toBeGreaterThan(resized.get('core')!.radius + home.radius);
  }
  for (const [i, home] of homes.entries()) for (const other of homes.slice(i + 1)) {
    expect(Math.hypot(home.x - other.x, home.y - other.y)).toBeGreaterThan(home.planetRadius! + other.planetRadius! + 10);
  }
  for (const home of homes) {
    const { x, y, z } = orbitalPosition(home, 0);
    expect({ x, y }).toEqual({ x: home.x, y: home.y });
    expect(z).toBeCloseTo(home.z!);
    const far = orbitalPosition(home, Math.PI);
    expect(Math.hypot(far.x, far.y)).toBeGreaterThan(Math.hypot(x, y));
    expect(orbitalPosition(home, Math.PI / 2).z).not.toBeCloseTo(z);
  }
  for (const { id } of workers) {
    const {x,y,z} = before.get(id)!;
    expect(resized.get(id)).toMatchObject({ x, y, z });
  }
  expect(Math.hypot(homes[6].x, homes[6].y)).toBeGreaterThan(2 * Math.hypot(homes[0].x, homes[0].y));
  const turns = homes.slice(1).map((p, i) => Math.atan2(homes[i].x * p.y - homes[i].y * p.x,
    homes[i].x * p.x + homes[i].y * p.y));
  expect(turns.every(turn => turn > 0)).toBe(true);
  expect(turns.reduce((a,b) => a+b, 0)).toBeGreaterThan(2 * Math.PI);
});

it('reserves the actual minimum planet size at Fit without enlarging the physics anchor', () => {
  const home = magneticLayoutAnchors('core', [{ id: 'worker', diameter: 22 }]).get('worker')!;
  expect(home.radius).toBeCloseTo(6.6);
  expect(planetPixels(home.planetRadius!, 1)).toBeCloseTo(19.6875);
  expect(planetPixels(home.planetRadius!, 4)).toBeCloseTo(35);
});

it('places a caption above an occupied lower arc and keeps its space for the Entity label pass', () => {
  const reserved = [{ left: 115, right: 155, top: 124, bottom: 150 }];
  const fit = () => fitPlanetCaption({ x: 130, y: 100 }, 20, 'Analyst', t => t.length * 7, 320, 240, reserved);
  expect(fit()).toMatchObject({ text: 'Analyst', visible: true });
  expect(reserved[1].bottom).toBeLessThan(80);
  expect(fit().visible).toBe(false);
  expect(reserved).toHaveLength(2);
});

it('keeps the same curved name on the planet as it pans through either edge', () => {
  const caption = (x: number) => fitPlanetCaption({ x, y: 74 }, 21, 'Agent', t => t.length * 8, 140, 160, []);
  for (const x of [-7, 8, 130, 146]) {
    expect(caption(x).path).toBe(caption(70).path);
    expect(caption(x).text).toBe('Agent');
  }
});

it('bounds a long planet caption near the edge and keeps its path for focused inspection', () => {
  const reserved: { left: number; right: number; top: number; bottom: number }[] = [];
  const name = 'A very long saved Card title';
  const caption = fitPlanetCaption({ x: 128, y: 74 }, 21, name, t => t.length * 8, 140, 110, reserved);
  expect(caption.text).toMatch(/…$/);
  expect(caption.path).toContain(' Q ');
  expect(reserved[0].left).toBeGreaterThanOrEqual(0);
  expect(reserved[0].right).toBeLessThanOrEqual(140);
  expect(reserved[0].bottom).toBeLessThan(74);
});

it('keeps the largest and smallest planets close in size and uses the approved artwork', () => {
  vi.useFakeTimers();
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 1));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => window.clearTimeout(id));
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(700);
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(500);
  const workers = [
    { id: 'a', cardId: 'a', profile: 'signal-analyst', title: 'Analyst', diameter: 22, task: undefined },
    { id: 'b', cardId: 'b', profile: 'trading', title: 'Trader', diameter: 42, task: undefined },
  ];
  render(<MagneticGraphActivity magnetic={{ id: 'core', title: 'Magnetic' }} workers={workers} arrows={[]}
    selectedId={null} foregroundIds={null} onSubject={vi.fn()} onAgent={vi.fn()} onMagnetic={vi.fn()} onWorker={vi.fn()}
    getPositions={() => new Map([['core', { x: 300, y: 220, scale: 2.25 }],
      ['a', { x: 220, y: 200, scale: 2.25 }], ['b', { x: 390, y: 260, scale: 2.25 }]])} />);
  act(() => { vi.advanceTimersByTime(80); });
  const small = screen.getByRole('button', { name: 'Inspect Analyst' });
  const large = screen.getByRole('button', { name: 'Inspect Trader' });
  expect(parseFloat(small.style.width)).toBeGreaterThan(39);
  expect(parseFloat(large.style.width) / parseFloat(small.style.width)).toBeLessThan(1.2);
  expect(small.querySelector<HTMLElement>('.graph-worker-planet')?.style.backgroundPosition).toBe('50% 0%');
  expect(large.querySelector<HTMLElement>('.graph-worker-planet')?.style.backgroundPosition).toBe('50% 50%');
});
