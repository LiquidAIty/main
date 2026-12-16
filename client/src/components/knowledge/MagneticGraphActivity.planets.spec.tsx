// @vitest-environment jsdom
/**
 * Entity: Project Knowledge Graph
 * Relationship: Verifies star sizes, full one-way orbits, vertical clearance and shared label placement.
 */
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import MagneticGraphActivity, { advanceOrbit, agentStarRadius, fitPlanetCaption, horizonRadius, magneticLayoutAnchors, orbitalPosition, planetPixels } from './MagneticGraphActivity';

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
  expect(homes[6].z! + 10).toBeCloseTo(center + horizonRadius);
  expect(homes[0].z! - 10).toBeCloseTo(center - horizonRadius);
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
    for (let step = 0; step <= 360; step++) {
      const position = orbitalPosition(home, step * Math.PI / 180);
      expect(position.z).toBeCloseTo(z);
      expect(Math.abs(position.z - center) + 10).toBeLessThanOrEqual(horizonRadius + 1e-8);
    }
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
    expect(caption(x)).toEqual(caption(70));
    expect(caption(x).text).toBe('Agent');
  }
});

it('bounds a long planet caption near the edge and keeps its path for focused inspection', () => {
  const reserved: { left: number; right: number; top: number; bottom: number }[] = [];
  const name = 'A very long saved Card title';
  const caption = fitPlanetCaption({ x: 128, y: 74 }, 21, name, t => t.length * 8, 140, 110, reserved);
  expect(caption.text).toMatch(/…$/);
  expect(caption.radius).toBeGreaterThan(0);
  expect(caption.y).toBeLessThan(74);
  expect(reserved[0].left).toBeGreaterThanOrEqual(0);
  expect(reserved[0].right).toBeLessThanOrEqual(140);
  expect(reserved[0].bottom).toBeLessThan(74);
});

it('uses WebGL for all workers, scales by Work count and orbits only during execution', () => {
  vi.useFakeTimers();
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => window.setTimeout(() => callback(performance.now()), 16));
  vi.stubGlobal('cancelAnimationFrame', (id: number) => window.clearTimeout(id));
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(700);
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(500);
  const workers = [
    { id: 'a', cardId: 'a', profile: 'signal-analyst', title: 'Analyst', diameter: 22, task: undefined },
    { id: 'b', cardId: 'b', profile: 'trading', title: 'Trader', diameter: 42, task: undefined, workCount: 36, executing: true },
  ];
  const phases: number[] = [];
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  vi.stubGlobal('matchMedia', () => ({ matches: false }));
  render(<MagneticGraphActivity magnetic={{ id: 'core', title: 'Magnetic' }} workers={workers} arrows={[]}
    selectedId={null} foregroundIds={null} onSubject={vi.fn()} onAgent={vi.fn()} onMagnetic={vi.fn()} onWorker={vi.fn()}
    getPositions={(_, angles) => {
      expect(angles?.has('a')).toBe(false);
      if (angles?.has('b')) phases.push(angles.get('b')!);
      return new Map([['core', { x: 300, y: 220, scale: 2.25 }],
        ['a', { x: 220, y: 200, scale: 2.25 }], ['b', { x: 390, y: 260, scale: 2.25 }]]);
    }} />);
  act(() => { vi.advanceTimersByTime(80); });
  const small = screen.getByRole('button', { name: 'Inspect Analyst' });
  const large = screen.getByRole('button', { name: 'Inspect Trader' });
  expect(parseFloat(small.style.width)).toBeGreaterThan(39);
  expect(parseFloat(large.style.width) / parseFloat(small.style.width)).toBeLessThan(1.2);
  for (const button of [small,large]) {
    expect(button.querySelector('svg, canvas, .graph-worker-star')).toBeNull();
    expect(button.querySelector('.graph-worker-planet, .graph-worker-glyph, img')).toBeNull();
  }
  expect(agentStarRadius(36, 36)).toBe(10);
  expect(agentStarRadius(0, 36)).toBeCloseTo(7.4);
  expect(small.getAttribute('aria-busy')).toBe('false');
  expect(large.getAttribute('aria-busy')).toBe('true');
  act(() => { vi.advanceTimersByTime(61_000); });
  expect(phases.at(-1)).toBeGreaterThan(2 * Math.PI);
  expect(phases.every((v, i) => i === 0 || v > phases[i-1])).toBe(true);
});

it('eases into a minute orbit and slows without snapping back or reversing', () => {
  const origin = { angle: 0, speed: 0 };
  const first = advanceOrbit(origin, true, 16);
  const second = advanceOrbit(first, true, 16);
  expect(second.angle - first.angle).toBeGreaterThan(first.angle);
  const cruising = advanceOrbit(origin, true, 5000);
  expect(advanceOrbit(cruising, true, 60000).angle - cruising.angle).toBeCloseTo(2 * Math.PI);
  const slowing = advanceOrbit(cruising, false, 100);
  expect(slowing.speed).toBeLessThan(cruising.speed);
  expect(slowing.angle).toBeGreaterThan(cruising.angle);
  const stopped = advanceOrbit(slowing, false, 5000);
  expect(stopped.speed).toBe(0);
  expect(advanceOrbit(stopped, false, 1000).angle).toBe(stopped.angle);
  expect(advanceOrbit(stopped, true, 16).angle).toBeGreaterThan(stopped.angle);
});
