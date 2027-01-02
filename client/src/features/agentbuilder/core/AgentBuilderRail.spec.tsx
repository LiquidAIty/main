// @vitest-environment jsdom

/**
 * Entity: Agent Builder
 * Relationship: This file verifies rail destinations, callbacks, saved-Card entry, shared lunar styling, and absence of retired task-board or terminal launchers.
 */

import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SOLARPUNK_PALETTE } from '../../../components/graph/graphVisualTokens';
import AgentBuilderRail, { ProfessionalGlyph } from './AgentBuilderRail';
import { WorldcyclerOrb, worldcyclerLight, worldcyclerSurfaceLight } from './BuilderRailWorldView';
import { watDate, worldcyclerEclipses, worldcyclerFrameAt, worldcyclerReference, worldViewMoonPhase } from './WorldcyclerTiming';

it('keeps Sol and the two intercalary dates outside lunar phase calculations', () => {
  expect(watDate(2026, 4, 27)).toBe('Day Out of Time, 2026');
  expect(watDate(2028, 2, 29)).toBe('Leap Day, 2028');
  expect(watDate(2026, 6, 19)).toBe('1 Sol 2026');
  expect(watDate(2100, 12, 31)).toBe('28 December 2100');
});

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const baseVisibility = {
  showKnowledge: true,
  showWorldview: false,
  showTrading: false,
};

const baseProps = {
  colors: { panel: '#000', border: '#111', primary: '#0af', text: '#ccc' },
  workspaceView: 'canvas',
  moonOrb: null,
  onShowWorldviewWorkspace: () => undefined,
  onShowCanvasWorkspace: () => undefined,
  onOpenAddAgent: () => undefined,
  onShowKnowledgeWorkspace: () => undefined,
  onShowTradingWorkspace: () => undefined,
  onOpenNavigationDrawer: () => undefined,
};

let container: HTMLDivElement | null = null;
let mountedRoot: Root | null = null;

afterEach(() => {
  vi.restoreAllMocks();
  if (mountedRoot) {
    act(() => mountedRoot?.unmount());
    mountedRoot = null;
  }
  if (container) {
    container.remove();
    container = null;
  }
});

function render(node: React.ReactElement) {
  container = document.createElement('div');
  document.body.appendChild(container);
  mountedRoot = createRoot(container);
  act(() => {
    mountedRoot?.render(node);
  });
  return container;
}

describe('AgentBuilderRail Add Agent control', () => {
  it('opens CodeForest from its own rail icon', () => {
    const open=vi.fn();
    const host=render(<AgentBuilderRail {...baseProps} visibleRailItems={baseVisibility}
      workspaceView="codeforest" onShowCodeForestWorkspace={open}/>);
    const button=host.querySelector<HTMLButtonElement>('[aria-label="CodeForest"]')!;
    expect(button.getAttribute('aria-pressed')).toBe('true');
    const cell=host.querySelector('[data-canvas="codeforest"]')!;
    expect(cell.getAttribute('data-icon-state')).toBe('selected');
    expect(button.style.color).toBe('rgb(96, 217, 149)');
    expect(cell.querySelector('.canvas-cell-outline')?.getAttribute('d'))
      .toBe('M80 97 99.9186 108.5V131.5L80 143 60.0814 131.5V108.5Z');
    expect(cell.querySelector('.canvas-cell-glyph')?.getAttribute('d'))
      .toBe('m76 111-4 18m16-18-4 18M69 117h22m-24 7h22');
    act(()=>button.click());
    expect(open).toHaveBeenCalledOnce();
  });
  it.each([
    [false, 'inactive', 'rgb(208, 208, 208)'],
    [true, 'running', 'rgb(96, 217, 149)'],
  ])('gives the CodeForest hex its own color when running is %s', (codeForestRunning,state,color) => {
    const host=render(<AgentBuilderRail {...baseProps} visibleRailItems={baseVisibility}
      workspaceView="canvas" codeForestRunning={codeForestRunning} onShowCodeForestWorkspace={()=>{}}/>);
    const hex=host.querySelector<SVGGElement>('[data-canvas="codeforest"]')!;
    const button=host.querySelector<HTMLButtonElement>('[aria-label="CodeForest"]')!;
    expect(hex.getAttribute('data-icon-state')).toBe(state);
    expect(hex.style.color).toBe(color);
    expect(button.style.color).toBe(color);
  });
  it('opens Presentation Home from the right hex and keeps its equals mark', () => {
    const onShowHomeWorkspace = vi.fn();
    const props = {...baseProps, visibleRailItems:baseVisibility, onShowHomeWorkspace};
    const host = render(<AgentBuilderRail {...props}/>);
    const home = host.querySelector<HTMLButtonElement>('[aria-label="Project Home"]')!;
    expect(home.style.color).toBe('rgb(208, 208, 208)');
    expect(host.querySelector('[data-canvas="presentation"] .canvas-cell-glyph')?.getAttribute('d'))
      .toBe('M92.9186 81h14m-14 9h14');
    act(() => home.click());
    expect(onShowHomeWorkspace).toHaveBeenCalledOnce();
    act(() => mountedRoot?.render(<AgentBuilderRail {...props} workspaceView="home"/>));
    expect(home.getAttribute('aria-pressed')).toBe('true');
    expect(home.style.color).toBe('rgb(221, 167, 125)');
    expect(host.querySelector('[data-canvas="presentation"]')?.getAttribute('data-icon-state')).toBe('selected');
  });
  it('keeps the Presenter Card and Property glyphs independent of the rail', () => {
    const host = render(<>
      <AgentBuilderRail {...baseProps} visibleRailItems={baseVisibility} onShowHomeWorkspace={() => undefined} />
      <ProfessionalGlyph icon="presenter" size={20} inheritColor />
      <ProfessionalGlyph icon="home" size={20} />
    </>);
    const rail = host.querySelector('[data-testid="rail-canvas-cluster"] svg');
    const presenter = host.querySelector('svg[data-professional-icon="presenter"][width="20"]');
    expect(presenter?.querySelector('circle')?.getAttribute('r')).toBe('14');
    expect(presenter?.querySelector('path')?.getAttribute('d')).toBe('M9.5 13h13 M9.5 19h13');
    expect(rail?.getAttribute('viewBox')).toBe('38 8 84 137');
    expect(host.querySelector('[data-professional-icon="home"] circle')).toBeNull();
  });
  it('keeps Agent Canvas but hides disconnected optional icons even in an open workspace', () => {
    const host = render(<AgentBuilderRail {...baseProps} workspaceView="knowledge"
      visibleRailItems={{ showKnowledge: false, showWorldview: false, showTrading: false }} />);
    expect(host.querySelector('[aria-label="Agents"]')).not.toBeNull();
    for (const label of ['WorldView', 'Graphs', 'Trading', 'World']) {
      expect(host.querySelector(`[aria-label="${label}"]`)).toBeNull();
    }
  });

  it('shows the Hex × Agents control with CalmTech gray, orange and blue states', () => {
    const rail = (workspaceView: string, agentsRunning = false) => (
      <AgentBuilderRail
        {...baseProps}
        workspaceView={workspaceView}
        agentsRunning={agentsRunning}
        visibleRailItems={baseVisibility}
      />
    );
    const host = render(rail('home'));
    const button = host.querySelector('[data-testid="rail-plus-button"]') as HTMLButtonElement;
    expect(button).not.toBeNull();
    expect(button.getAttribute('aria-label')).toBe('Agents');
    expect(host.querySelector('[data-canvas="agent-canvas"] .canvas-cell-glyph')?.getAttribute('d'))
      .toBe('m54.0814 79.5 12 12m0-12-12 12');
    expect(button.dataset.iconState).toBe('inactive');
    expect(button.style.color).toBe('rgb(208, 208, 208)');

    act(() => mountedRoot?.render(rail('canvas')));
    expect(button.dataset.iconState).toBe('selected');
    expect(button.style.color).toBe('rgb(221, 167, 125)');

    act(() => mountedRoot?.render(rail('canvas', true)));
    expect(button.dataset.iconState).toBe('running');
    expect(button.style.color).toBe('rgb(79, 162, 173)');

    act(() => mountedRoot?.render(rail('home', true)));
    expect(button.dataset.iconState).toBe('running');

    act(() => mountedRoot?.render(rail('home', false)));
    expect(button.dataset.iconState).toBe('inactive');
    expect(button.style.color).toBe('rgb(208, 208, 208)');
  });

  it('opens the one Add Agent chooser when clicked on the canvas', () => {
    const onOpenAddAgent = vi.fn();
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        workspaceView="canvas"
        visibleRailItems={baseVisibility}
        onOpenAddAgent={onOpenAddAgent}
      />,
    );
    const button = host.querySelector('[data-testid="rail-plus-button"]') as HTMLButtonElement;
    act(() => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(onOpenAddAgent).toHaveBeenCalledTimes(2);
  });

  it('switches to the canvas first when clicked from another workspace', () => {
    const onOpenAddAgent = vi.fn();
    const onShowCanvas = vi.fn();
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        workspaceView="knowledge"
        visibleRailItems={baseVisibility}
        onOpenAddAgent={onOpenAddAgent}
        onShowCanvasWorkspace={onShowCanvas}
      />,
    );
    const button = host.querySelector('[data-testid="rail-plus-button"]') as HTMLButtonElement;
    act(() => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(onOpenAddAgent).not.toHaveBeenCalled();
    expect(onShowCanvas).toHaveBeenCalledOnce();
  });
});

describe('AgentBuilderRail product destinations', () => {
  it('keeps the WorldView moon orb and omits the retired WorldSignals launcher', () => {
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        moonOrb={<WorldcyclerOrb />}
        visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      />,
    );
    const world = host.querySelector('[data-testid="rail-world-button"]') as HTMLButtonElement;
    const worldview = host.querySelector('[data-testid="rail-worldview-button"]') as HTMLButtonElement;
    expect(world).toBeNull();
    const orb = worldview.querySelector('canvas')!;
    expect(orb.style.width).toBe('28px');
    expect(orb.style.height).toBe('28px');
    expect(worldview.querySelector('svg')).toBeNull();
    expect(worldview.getAttribute('aria-label')).toBe('WorldView');
    expect(worldview.title).toBe('Open WorldView');
  });

  it('shows the WorldView orb in grayscale until its workspace is selected', () => {
    const railAt = (workspaceView: string) => (
      <AgentBuilderRail
        {...baseProps}
        workspaceView={workspaceView}
        moonOrb={<WorldcyclerOrb />}
        visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      />
    );
    const host = render(railAt('canvas'));
    const worldview = host.querySelector(
      '[data-testid="rail-worldview-button"]',
    ) as HTMLButtonElement;
    const wrapper = worldview.firstElementChild as HTMLDivElement;
    const orb = wrapper.querySelector('canvas');
    expect(wrapper.style.filter).toBe('grayscale(1) brightness(1.20) contrast(1.16)');
    expect(wrapper.style.animation).toBe('');

    expect(worldview.dataset.iconState).toBe('inactive');
    act(() => mountedRoot?.render(railAt('worldview')));
    expect(worldview.dataset.iconState).toBe('selected');
    expect(wrapper.style.filter).toBe('');
    expect(wrapper.querySelector('canvas')).toBe(orb);

    expect(wrapper.style.boxShadow).toContain(`${SOLARPUNK_PALETTE.sea}24`);
    expect(wrapper.style.boxShadow).toContain(`${SOLARPUNK_PALETTE.sun}14`);
    expect(wrapper.style.boxShadow).not.toMatch(
      /rgba\(125,\s*105,\s*180|#7d69b4/i,
    );
  });

  it('uses the astronomical phase estimate for the held Moon face', () => {
    const observedAt = new Date('2026-11-22T08:00:00Z');
    const phase = worldViewMoonPhase(observedAt);
    const illumination = (1 - Math.cos(2 * Math.PI * phase)) * 50;
    // NASA SVS 5587 lists 92.62% at this hour.
    expect(Math.abs(illumination - 92.62)).toBeLessThan(.25);
    expect(worldViewMoonPhase(new Date('2026-11-24T14:53:00Z'))).toBeCloseTo(.5, 3);
  });

  it('keeps Earth readable by day and mirrors waxing and waning across the phase cycle', () => {
    for (let sample = 0; sample < 28; sample++) {
      const phase01 = sample / 28;
      const mirror = ((28 - sample) % 28) / 28;
      for (const [x, y] of [[-.99, 0], [-.45, .27], [.09, -.4], [.99, 0]]) {
        const night = worldcyclerLight(x, y, { phase01, day: false });
        expect(night).toBeCloseTo(worldcyclerLight(-x, y, { phase01: mirror, day: false }));
        expect(worldcyclerLight(x, y, { phase01, day: true }))
          .toBeCloseTo(worldcyclerLight(-x, y, { phase01: mirror, day: true }));
      }
      expect(worldcyclerLight(0, 0, { phase01, day: true })).toBe(1);
    }
    for (const phase01 of [0, .5]) {
      expect(worldcyclerLight(-.99, 0, { phase01, day: true })).toBe(1);
      expect(worldcyclerLight(.99, 0, { phase01, day: true })).toBe(1);
    }
    expect(worldcyclerLight(0, 0, { phase01: 0, day: false })).toBe(0);
    expect(worldcyclerLight(0, 0, { phase01: .5, day: false })).toBe(1);
    expect(worldcyclerLight(.82, 0, { phase01: .25, day: true })).toBe(0);
    expect(worldcyclerLight(-.82, 0, { phase01: .25, day: true })).toBe(1);
  });

  it('reveals the shadowed Moon with earthshine without lighting Earth or a total eclipse', () => {
    const quarter = { phase01: .25, day: false };
    expect(worldcyclerLight(-.8, 0, quarter)).toBe(0);
    expect(worldcyclerSurfaceLight(-.8, 0, quarter)).toBeGreaterThan(0);
    expect(worldcyclerSurfaceLight(-.8, 0, quarter)).toBeLessThan(.25);
    expect(worldcyclerSurfaceLight(.8, 0, quarter)).toBe(1);
    const day = { phase01: .25, day: true };
    expect(worldcyclerSurfaceLight(.8, 0, day)).toBe(worldcyclerLight(.8, 0, day));
    const eclipse = { phase01: 0, day: false, eclipse: { progress: .5, sunrise: false } };
    expect(worldcyclerSurfaceLight(0, 0, eclipse)).toBe(0);
  });

  it.each(['America/New_York', 'America/Detroit'])('shows Earth after sunrise near Full Moon in %s', (timeZone) => {
    const at = Date.parse('2026-11-25T12:52:00Z');
    const frame = worldcyclerFrameAt(at, worldcyclerEclipses(at, worldcyclerReference(timeZone)!), false);
    expect(frame.day).toBe(true);
    expect(frame.eclipse).toBeUndefined();
    expect(Math.cos(frame.phase01 * 2 * Math.PI)).toBeLessThan(-.95);
    expect(worldcyclerLight(0, 0, frame)).toBe(1);
    expect(worldcyclerLight(.8, 0, frame)).toBe(1);
    expect(worldcyclerLight(-.8, 0, frame)).toBe(1);
  });

  it('uses browser time-zone references, including aliases and fractional offsets', () => {
    const browserOptions = new Intl.DateTimeFormat().resolvedOptions();
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ ...browserOptions, timeZone: 'Asia/Kathmandu' });
    expect(worldcyclerReference()).toMatchObject({ timeZone: 'Asia/Kathmandu' });
    const canonical = worldcyclerReference('America/New_York')!;
    expect(worldcyclerReference('US/Eastern')).toMatchObject({
      latitude: canonical.latitude, longitude: canonical.longitude,
    });
    expect(worldcyclerReference('UTC')).toBeUndefined();
    expect(worldcyclerReference('Etc/GMT+5')).toBeUndefined();
  });

  it.each([
    ['America/Detroit', '2026-03-08'], ['America/Detroit', '2026-11-01'],
    ['Asia/Kathmandu', '2026-11-24'], ['Australia/Lord_Howe', '2026-10-04'],
    ['Pacific/Chatham', '2026-11-24'], ['Pacific/Kiritimati', '2026-11-24'],
  ])(
    'centers each 30-minute eclipse and holds the transition phase in %s on %s', (zone, date) => {
      const epoch = Date.parse(`${date}T06:00:00Z`);
      const eclipses = worldcyclerEclipses(epoch, worldcyclerReference(zone)!);
      const sunrise = eclipses.find(event => event.sunrise && event.at > epoch)!;
      const sunset = eclipses.find(event => !event.sunrise && event.at > sunrise.at)!;
      const nextSunrise = eclipses.find(event => event.sunrise && event.at > sunset.at)!;
      for (const event of [sunrise, sunset]) {
        expect(event.at - event.start).toBe(15 * 60_000);
        expect(event.end - event.at).toBe(15 * 60_000);
      }
      expect(worldcyclerFrameAt(sunset.start - 1, eclipses, false)).toMatchObject({
        phase01: sunrise.phase01, day: true, nextAt: sunset.start,
      });
      const mid = worldcyclerFrameAt((sunset.start + sunset.end) / 2, eclipses, false);
      expect(mid).toMatchObject({ phase01: sunset.phase01, day: false, eclipse: { progress: .5, sunrise: false } });
      expect(worldcyclerLight(-.8, 0, mid)).toBe(0);
      expect(worldcyclerLight(.8, 0, mid)).toBe(0);
      const late = worldcyclerFrameAt(sunset.end + 60_000, eclipses, false);
      expect(late).toEqual({ day: false, phase01: sunset.phase01, nextAt: nextSunrise.start });
      expect(worldcyclerFrameAt(sunset.end + 5 * 3_600_000, eclipses, false)).toEqual(late);
      expect(worldcyclerFrameAt(nextSunrise.end + 60_000, eclipses, false)).toMatchObject({
        day: true, phase01: nextSunrise.phase01,
      });
      expect(worldcyclerFrameAt(sunset.at - 1, eclipses, true).eclipse).toBeUndefined();
      expect(worldcyclerFrameAt(sunset.at + 1, eclipses, true).day).toBe(false);
    },
  );

  it.each([
    ['Arctic/Longyearbyen', '2026-06-21', true],
    ['Arctic/Longyearbyen', '2026-12-21', false],
    ['Antarctica/McMurdo', '2026-12-21', true],
    ['Antarctica/McMurdo', '2026-06-21', false],
  ] as const)('holds the face through a polar interval in %s on %s', (zone, date, daylight) => {
    const epoch = Date.parse(`${date}T12:00:00Z`);
    const reference = worldcyclerReference(zone)!;
    const later = epoch + 3 * 86_400_000;
    const frame = worldcyclerFrameAt(epoch, worldcyclerEclipses(epoch, reference), false);
    expect(frame.day).toBe(daylight);
    expect(frame.eclipse).toBeUndefined();
    expect(frame.nextAt).toBeGreaterThan(later);
    expect(worldcyclerFrameAt(later, worldcyclerEclipses(later, reference), false).phase01).toBe(frame.phase01);
  });

  it('opens Combined Graph with the original Hex + and CalmTech state color', () => {
    const onOpen = vi.fn();
    const host = render(
      <AgentBuilderRail {...baseProps} workspaceView="knowledge" visibleRailItems={baseVisibility}
        onShowKnowledgeWorkspace={onOpen} />,
    );
    const button = host.querySelector('[data-testid="rail-graphs-button"]') as HTMLButtonElement;
    expect(button).not.toBeNull();
    expect(button.getAttribute('aria-label')).toBe('Graphs');
    expect(button.getAttribute('title')).toBe('Knowledge');
    expect(button.dataset.iconState).toBe('selected');
    expect(button.style.color).toBe('rgb(221, 167, 125)');
    const glyph = host.querySelector('[data-testid="rail-canvas-cluster"] svg');
    expect(glyph?.getAttribute('width')).toBe('40.5');
    expect(parseFloat(glyph?.getAttribute('height') || '0')).toBeCloseTo(40.5 * 137 / 84, 4);
    const graphs = host.querySelector('[data-canvas="combined-graph"]')!;
    expect(graphs.getAttribute('data-icon-state')).toBe('selected');
    expect(graphs.querySelector('.canvas-cell-outline')?.getAttribute('stroke')).toBe('currentColor');
    expect(graphs.querySelector('.canvas-cell-outline')?.getAttribute('d'))
      .toBe('M80 10 107.7128 26V58L80 74 52.2872 58V26Z');
    expect(graphs.querySelector('.canvas-cell-glyph')?.getAttribute('d')).toBe('M68 42h24M80 30v24');
    act(() => button.click());
    expect(onOpen).toHaveBeenCalledOnce();

    act(() => mountedRoot?.render(<AgentBuilderRail {...baseProps} workspaceView="canvas"
      visibleRailItems={baseVisibility} />));
    expect(button.dataset.iconState).toBe('inactive');
    expect(button.style.color).toBe('rgb(208, 208, 208)');
  });

  it('replaces the four hex buttons with the shared 75%-width cluster and keeps WorldView next', () => {
    const host = render(<AgentBuilderRail {...baseProps}
      visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      onShowHomeWorkspace={() => undefined} onShowCodeForestWorkspace={() => undefined} />);
    const rail = host.querySelector('aside')!;
    const cluster = rail.firstElementChild as HTMLElement;
    expect(cluster.getAttribute('data-testid')).toBe('rail-canvas-cluster');
    expect(cluster.style.width).toBe('40.5px');
    expect(parseFloat(cluster.style.height)).toBeCloseTo(40.5 * 137 / 84, 4);
    expect(cluster.style.marginTop).toBe('');
    expect(cluster.style.marginBottom).toBe('');
    expect(rail.style.paddingTop).toBe('16px');
    const svg = cluster.querySelector('svg')!;
    expect(svg.getAttribute('viewBox')).toBe('38 8 84 137');
    expect(svg.getAttribute('width')).toBe('40.5');
    expect(Number(cluster.style.width.replace('px', ''))).toBeCloseTo(parseFloat(rail.style.width) * 0.75, 2);
    expect(svg.querySelector('path')?.getAttribute('d')?.startsWith('M80 10 107.7128 26V58L80 74')).toBe(true);
    expect(svg.querySelector('g')?.getAttribute('stroke-width')).toBe('2.3');
    expect(cluster.querySelector('[data-canvas="codeforest"] .canvas-cell-glyph')?.getAttribute('stroke-width')).toBe('2.8');
    expect(host.innerHTML).not.toContain('drop-shadow');
    expect(Array.from(cluster.querySelectorAll('[data-canvas]')).map(cell => cell.getAttribute('data-canvas')))
      .toEqual(['combined-graph', 'agent-canvas', 'presentation', 'codeforest']);
    expect(Array.from(cluster.querySelectorAll('button')).map(button => button.getAttribute('aria-label')))
      .toEqual(['Graphs', 'Agents', 'Project Home', 'CodeForest']);
    const agentGroup = cluster.nextElementSibling as HTMLElement;
    expect(agentGroup?.getAttribute('data-testid')).toBe('rail-agent-group');
    expect(agentGroup.firstElementChild?.getAttribute('aria-label')).toBe('WorldView');
    expect(rail.style.width).toBe('54px');
    expect(Number(cluster.style.width.replace('px', ''))).toBeLessThan(parseFloat(rail.style.width));
    expect(rail.classList.contains('gap-3')).toBe(true);
    expect(rail.style.scrollbarWidth).toBe('none');
    expect(rail.lastElementChild?.getAttribute('data-testid')).toBe('rail-three-lines-button');
    expect((rail.lastElementChild as HTMLElement).style.marginTop).toBe('auto');
    expect(rail.lastElementChild?.previousElementSibling?.getAttribute('data-testid')).toBe('rail-agent-group');
  });

  it('keeps MoonEarthCycler first in the agent section and all existing icons in order after the cluster', () => {
    const host = render(<AgentBuilderRail {...baseProps}
      visibleRailItems={{ showKnowledge: true, showWorldview: true, showTrading: true, showQuant: true, showAnalyst: true, showHedger: true, showDesigner: true }}
      onShowHomeWorkspace={() => undefined} onShowCodeForestWorkspace={() => undefined}
      onShowAnalystWorkspace={() => undefined} onShowHedgerWorkspace={() => undefined}
      onShowDesignerWorkspace={() => undefined} onShowQuantWorkspace={() => undefined} />);
    const rail = host.querySelector('aside')!;
    const order = Array.from(rail.children).map(child => child.getAttribute('data-testid') === 'rail-canvas-cluster'
      ? 'cluster' : child.getAttribute('data-testid') === 'rail-agent-group'
        ? Array.from(child.children).map(button => button.getAttribute('aria-label')).join(',')
        : child.getAttribute('aria-label'));
    expect(order).toEqual(['cluster', 'WorldView,Analyst,Hedger Screener,Designer,Trading,Quant', 'Menu']);
    expect((rail.lastElementChild as HTMLElement).style.marginTop).toBe('auto');
    for (const testId of ['rail-analyst-button', 'rail-hedger-button', 'rail-designer-button', 'rail-trading-button', 'rail-quant-button']) {
      expect(rail.querySelector(`[data-testid="${testId}"]`)?.className).toContain('p-2');
    }
  });

  it('uses one fixed 44px slot and 50px centre pitch for every agent icon, with extra air under the cluster', () => {
    const host = render(<AgentBuilderRail {...baseProps}
      visibleRailItems={{ showKnowledge: true, showWorldview: true, showTrading: true, showQuant: true, showAnalyst: true, showHedger: true, showDesigner: true }}
      onShowHomeWorkspace={() => undefined} onShowCodeForestWorkspace={() => undefined}
      onShowAnalystWorkspace={() => undefined} onShowHedgerWorkspace={() => undefined}
      onShowDesignerWorkspace={() => undefined} onShowQuantWorkspace={() => undefined} />);
    const rail = host.querySelector('aside')!;
    const group = rail.querySelector('[data-testid="rail-agent-group"]') as HTMLElement;
    expect(group.style.gap).toBe('6px');
    expect(group.style.marginTop).toBe('6px');
    expect(group.style.alignItems).toBe('center');
    const slots = Array.from(group.children) as HTMLElement[];
    expect(slots.map(button => button.getAttribute('aria-label')))
      .toEqual(['WorldView', 'Analyst', 'Hedger Screener', 'Designer', 'Trading', 'Quant']);
    for (const slot of slots) {
      expect(slot.style.height).toBe('44px');
      expect(slot.style.display).toBe('flex');
      expect(slot.style.alignItems).toBe('center');
      expect(slot.style.justifyContent).toBe('center');
    }
  });
  it('uses gray, orange selection/focus, blue running and restores state on rail glyphs', () => {
    const rail = (workspaceView: string, running = false, identities: any = {}) => (
      <AgentBuilderRail
        {...baseProps}
        workspaceView={workspaceView}
        visibleRailItems={{ ...baseVisibility, showTrading: true }}
        identities={{ trading: { icon: 'trading', running }, ...identities }}
        onShowTradingWorkspace={() => undefined}
      />
    );
    const host = render(rail('canvas'));
    const button = host.querySelector('[data-testid="rail-trading-button"]') as HTMLButtonElement;
    expect(button.dataset.iconState).toBe('inactive');
    expect(getComputedStyle(button.querySelector('[data-professional-icon="trading"]')!).color)
      .toBe('rgb(208, 208, 208)');
    expect(button.style.color).toBe('rgb(208, 208, 208)');

    act(() => button.dispatchEvent(new FocusEvent('focusin', { bubbles: true })));
    expect(button.dataset.iconState).toBe('selected');
    expect(button.style.color).toBe('rgb(221, 167, 125)');
    act(() => button.dispatchEvent(new FocusEvent('focusout', { bubbles: true })));
    expect(button.dataset.iconState).toBe('inactive');

    act(() => mountedRoot?.render(rail('trading')));
    expect(button.dataset.iconState).toBe('selected');
    act(() => mountedRoot?.render(rail('trading', true)));
    expect(button.dataset.iconState).toBe('running');
    expect(button.style.color).toBe('rgb(79, 162, 173)');
    act(() => mountedRoot?.render(rail('canvas', true)));
    expect(button.dataset.iconState).toBe('running');
    act(() => mountedRoot?.render(rail('trading', false)));
    expect(button.dataset.iconState).toBe('selected');
    expect(button.style.color).toBe('rgb(221, 167, 125)');
    act(() => mountedRoot?.render(rail('canvas', false)));
    expect(button.dataset.iconState).toBe('inactive');
  });

  it('renders the configured worker glyph and keeps the Combined Graph hex', () => {
    const onDesigner = vi.fn();
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        visibleRailItems={{ ...baseVisibility, showDesigner: true, showKnowledge: true }}
        identities={{
          designer: { icon: 'presenter' },
          knowledge: { icon: undefined },
        }}
        onShowDesignerWorkspace={onDesigner}
      />,
    );
    const designer = host.querySelector('[data-testid="rail-designer-button"]') as HTMLButtonElement;
    expect(designer.querySelector('[data-professional-icon="presenter"]')).not.toBeNull();
    expect(designer.dataset.iconState).toBe('inactive');
    const graphs = host.querySelector('[data-testid="rail-graphs-button"]') as HTMLButtonElement;
    expect(host.querySelector('[data-testid="rail-canvas-cluster"] svg')?.getAttribute('width')).toBe('40.5');
    expect(graphs.querySelector('[data-professional-icon="knowledge"]')).toBeNull();
    expect(graphs.dataset.iconState).toBe('inactive');
    act(() => designer.dispatchEvent(new MouseEvent('click', { bubbles: true })));
    expect(onDesigner).toHaveBeenCalledOnce();
  });

  it('shows the connected Trading Agent app icon', () => {
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        visibleRailItems={{ ...baseVisibility, showTrading: true }}
      />,
    );
    expect(host.querySelector('[data-testid="rail-trading-button"]')).not.toBeNull();
  });

  it('opens the Trading Agent app from its rail icon', () => {
    const onOpen = vi.fn();
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        visibleRailItems={{ ...baseVisibility, showTrading: true }}
        onShowTradingWorkspace={onOpen}
      />,
    );
    const button = host.querySelector(
      '[data-testid="rail-trading-button"]',
    ) as HTMLButtonElement;
    act(() => {
      button.dispatchEvent(new MouseEvent('click', { bubbles: true }));
    });
    expect(onOpen).toHaveBeenCalledOnce();
  });

  it('opens the connected WorldView app from its rail icon', () => {
    const onOpen = vi.fn();
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        visibleRailItems={{ ...baseVisibility, showWorldview: true }}
        onShowWorldviewWorkspace={onOpen}
      />,
    );
    const button = host.querySelector('[data-testid="rail-worldview-button"]') as HTMLButtonElement;
    act(() => button.dispatchEvent(new MouseEvent('click', { bubbles: true })));
    expect(onOpen).toHaveBeenCalledOnce();
  });

  it('exposes no task-board product or runtime terminal launcher in the rail', () => {
    const host = render(
      <AgentBuilderRail
        {...baseProps}
        visibleRailItems={baseVisibility}
      />,
    );
    expect(host.querySelector('[data-testid="rail-task-board-button"]')).toBeNull();
    expect(host.querySelector('[data-testid="rail-runtime-terminal-button"]')).toBeNull();
  });
});
