// @vitest-environment jsdom

/**
 * Entity: Agent Builder
 * Relationship: This file verifies rail destinations, callbacks, saved-Card entry, shared lunar styling, and absence of retired task-board or terminal launchers.
 */

import React, { act } from 'react';
import { createRoot, type Root } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SOLARPUNK_PALETTE } from '../../../components/graph/graphVisualTokens';
import AgentBuilderRail from './AgentBuilderRail';
import { BuilderRailMoonOrb, synodicPhaseFromDate } from './BuilderRailMoonOrb';
import { nightHemisphere, worldViewDaylight, worldViewMoonPhase } from './BuilderRailWorldView';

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
  it('keeps Agent Canvas but hides disconnected optional icons even in an open workspace', () => {
    const host = render(<AgentBuilderRail {...baseProps} workspaceView="knowledge"
      visibleRailItems={{ showKnowledge: false, showWorldview: false, showTrading: false }} />);
    expect(host.querySelector('[aria-label="Agents"]')).not.toBeNull();
    for (const label of ['WorldView', 'Graphs', 'Trading', 'World']) {
      expect(host.querySelector(`[aria-label="${label}"]`)).toBeNull();
    }
  });

  it('shows the hex-plus Agents control', () => {
    const host = render(<AgentBuilderRail {...baseProps} visibleRailItems={baseVisibility} />);
    const button = host.querySelector('[data-testid="rail-plus-button"]') as HTMLButtonElement;
    expect(button).not.toBeNull();
    expect(button.getAttribute('aria-label')).toBe('Agents');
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
        moonOrb={<span data-testid="existing-moon-orb" />}
        visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      />,
    );
    const world = host.querySelector('[data-testid="rail-world-button"]') as HTMLButtonElement;
    const worldview = host.querySelector('[data-testid="rail-worldview-button"]') as HTMLButtonElement;
    expect(world).toBeNull();
    expect(worldview.querySelector('[data-testid="existing-moon-orb"]')).not.toBeNull();
    expect(worldview.querySelector('svg')).toBeNull();
    expect(worldview.getAttribute('aria-label')).toBe('WorldView');
  });

  it('shows the WorldView orb in grayscale until its workspace is selected', () => {
    const railAt = (workspaceView: string) => (
      <AgentBuilderRail
        {...baseProps}
        workspaceView={workspaceView}
        moonOrb={<BuilderRailMoonOrb phase01={0.5} />}
        visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      />
    );
    const host = render(railAt('canvas'));
    const worldview = host.querySelector(
      '[data-testid="rail-worldview-button"]',
    ) as HTMLButtonElement;
    const wrapper = worldview.firstElementChild as HTMLDivElement;
    expect(wrapper.style.filter).toBe('grayscale(1) brightness(1.12)');

    act(() => mountedRoot?.render(railAt('worldview')));
    expect(wrapper.style.filter).toBe('');
    const orb = wrapper.querySelector('svg') as SVGSVGElement;
    const rimColors = Array.from(orb.querySelectorAll('circle[stroke]')).map((circle) =>
      circle.getAttribute('stroke'),
    );
    const gradientColors = Array.from(orb.querySelectorAll('stop')).map((stop) =>
      stop.getAttribute('stop-color'),
    );

    expect(wrapper.style.boxShadow).toContain(`${SOLARPUNK_PALETTE.sea}24`);
    expect(wrapper.style.boxShadow).toContain(`${SOLARPUNK_PALETTE.sun}14`);
    expect(rimColors).toEqual([SOLARPUNK_PALETTE.sun, SOLARPUNK_PALETTE.sea]);
    expect(gradientColors).toContain(SOLARPUNK_PALETTE.sun);
    expect(`${wrapper.style.boxShadow}${orb.innerHTML}`).not.toMatch(
      /rgba\(125,\s*105,\s*180|#7d69b4/i,
    );
  });

  it('renders one bundled sidebar SVG per lunar sample at the existing size and wraps the cycle', () => {
    const worldViewTime = new Date('2026-11-22T08:00:00Z');
    const railAt = (phase01: number) => <AgentBuilderRail {...baseProps}
      visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      moonOrb={<BuilderRailMoonOrb phase01={phase01} worldViewTime={worldViewTime} />} />;
    const host = render(railAt(0));
    const artwork = () => host.querySelector('[data-testid="rail-worldview-button"] img') as HTMLImageElement;
    const checkFrame = (day: number) => {
      const stem = `mooncycler-day-${String(day).padStart(2, '0')}`;
      expect(artwork().getAttribute('src')).toMatch(new RegExp(`${stem}(?:-[\\w-]+)?\\.svg`));
    };
    const newMoonMs = Date.parse('2000-01-06T18:14:37Z');
    for (let sample = 0; sample < 28; sample++) {
      const date = new Date(newMoonMs + (sample / 28) * 29.530588861 * 86400000);
      act(() => mountedRoot?.render(railAt(synodicPhaseFromDate(date))));
      checkFrame(sample + 1);
      expect(host.querySelectorAll('[data-testid="rail-worldview-button"] img')).toHaveLength(1);
      expect(artwork().width).toBe(28);
      expect(artwork().height).toBe(28);
      expect(artwork().draggable).toBe(false);
    }
    for (const phase of [0, 1, -1, 0.99]) {
      act(() => mountedRoot?.render(railAt(phase)));
      checkFrame(1);
    }
    expect(artwork().alt).toBe('Moon phase 0% illuminated (approximate)');
    expect(host.querySelector('[data-testid="rail-worldview-button"] canvas')).not.toBeNull();
    act(() => mountedRoot?.render(railAt(0.5)));
    checkFrame(15);
    expect(artwork().alt).toBe('Moon phase 100% illuminated (approximate)');
    expect(host.querySelector('[data-testid="rail-worldview-button"] canvas')).toBeNull();
  });

  it('follows the November 2026 Moon phase and turns the night hemisphere with UTC', () => {
    const observedAt = new Date('2026-11-22T08:00:00Z');
    const phase = worldViewMoonPhase(observedAt);
    const illumination = (1 - Math.cos(2 * Math.PI * phase)) * 50;
    // NASA SVS 5587 lists 92.62% at this hour. The rail uses a compact approximation.
    expect(Math.abs(illumination - 92.62)).toBeLessThan(.25);
    const fullAt = new Date('2026-11-24T14:53:00Z');
    expect(worldViewMoonPhase(fullAt)).toBeCloseTo(.5, 3);
    const midnightView = nightHemisphere(observedAt);
    const oppositeView = nightHemisphere(new Date('2026-11-22T20:00:00Z'));
    expect(midnightView.latitude).toBeGreaterThan(0);
    expect((midnightView.longitude - oppositeView.longitude) * 180 / Math.PI).toBeCloseTo(180, 1);
  });

  it('uses the daylight at each zone’s reference location across hemispheres and seasons', () => {
    const at = new Date('2026-11-23T12:00:00Z');
    expect(worldViewDaylight(at, 'America/New_York')).toBe(true);
    expect(worldViewDaylight(at, 'America/Los_Angeles')).toBe(false);
    expect(worldViewDaylight(at, 'Africa/Cairo')).toBe(true);
    expect(worldViewDaylight(at, 'Asia/Tokyo')).toBe(false);
    expect(worldViewDaylight(at, 'Australia/Sydney')).toBe(false);
    expect(worldViewDaylight(new Date('2026-06-21T00:00:00Z'), 'Arctic/Longyearbyen')).toBe(true);
    expect(worldViewDaylight(new Date('2026-12-21T12:00:00Z'), 'Arctic/Longyearbyen')).toBe(false);
    expect(worldViewDaylight(at, 'UTC')).toBe(false);
  });

  it.each([
    { name: 'new Moon', phase: 0, frame: '01', earth: true },
    { name: 'first quarter', phase: .25, frame: '08', earth: true },
    { name: 'full Moon', phase: .5, frame: '15', earth: false },
    { name: 'last quarter', phase: .75, frame: '22', earth: true },
  ])('only changes crater visibility for $name across local day and night', ({ phase, frame, earth }) => {
    const options = new Intl.DateTimeFormat().resolvedOptions();
    vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions')
      .mockReturnValue({ ...options, timeZone: 'America/New_York' });
    const railAt = (at: Date, workspaceView = 'canvas') => <AgentBuilderRail {...baseProps}
      workspaceView={workspaceView} visibleRailItems={{ ...baseVisibility, showWorldview: true }}
      moonOrb={<BuilderRailMoonOrb phase01={phase} worldViewTime={at} />} />;
    const beforeSunrise = new Date('2026-11-23T11:40:00Z');
    const afterSunrise = new Date('2026-11-23T12:00:00Z');
    const afterSunset = new Date('2026-11-23T22:00:00Z');
    const host = render(railAt(beforeSunrise));
    const button = host.querySelector('[data-testid="rail-worldview-button"]')!;
    const image = button.querySelector('img')!;
    const nightArtwork = image.getAttribute('src');
    const dayArtwork = phase === 0 ? nightArtwork : `${nightArtwork}#lunar-craters`;
    const label = image.alt;
    const earthLayer = button.querySelector('canvas');
    const nightUrl = new URL(image.src);
    expect(nightUrl.pathname).toMatch(new RegExp(`mooncycler-day-${frame}(?:-[\\w-]+)?\\.svg$`));
    expect(nightUrl.hash).toBe('');
    expect(Boolean(earthLayer)).toBe(earth);

    act(() => mountedRoot?.render(railAt(afterSunrise)));
    expect(image.getAttribute('src')).toBe(dayArtwork);
    act(() => mountedRoot?.render(railAt(afterSunrise, 'worldview')));
    expect(image.getAttribute('src')).toBe(dayArtwork);

    act(() => mountedRoot?.render(railAt(afterSunset, 'worldview')));
    expect(image.getAttribute('src')).toBe(nightArtwork);
    act(() => mountedRoot?.render(railAt(afterSunset)));
    expect(image.getAttribute('src')).toBe(nightArtwork);
    expect(image.alt).toBe(label);
    expect(image.width).toBe(28);
    expect(button.querySelector('canvas')).toBe(earthLayer);
  });

  it('shows the Knowledge Triad in the existing combined graph launcher', () => {
    const onOpen = vi.fn();
    const host = render(
      <AgentBuilderRail {...baseProps} workspaceView="knowledge" visibleRailItems={baseVisibility}
        onShowKnowledgeWorkspace={onOpen} />,
    );
    const button = host.querySelector('[data-testid="rail-graphs-button"]') as HTMLButtonElement;
    expect(button).not.toBeNull();
    expect(button.getAttribute('aria-label')).toBe('Graphs');
    expect(button.getAttribute('title')).toBe('Graphs');
    const triad = button.querySelector('svg');
    expect(triad?.getAttribute('width')).toBe('22');
    expect(triad?.getAttribute('height')).toBe('22');
    expect(triad?.querySelector('path')?.getAttribute('stroke')).toBe('currentColor');
    expect(Array.from(triad?.querySelectorAll('stop[offset=".42"]') ?? [], (stop) =>
      stop.getAttribute('stop-color'))).toEqual(['#57C2CD', '#F1B44D', '#99D6B3']);
    act(() => button.click());
    expect(onOpen).toHaveBeenCalledOnce();

    act(() => mountedRoot?.render(<AgentBuilderRail {...baseProps} workspaceView="canvas"
      visibleRailItems={baseVisibility} />));
    const inactiveTriad = host.querySelector('[data-testid="rail-graphs-button"] svg');
    expect(inactiveTriad?.querySelector('path')?.getAttribute('stroke')).toBe('#FFF');
    expect(Array.from(inactiveTriad?.querySelectorAll('circle') ?? [], (circle) =>
      circle.getAttribute('fill'))).toEqual(['#FFF', '#FFF', '#FFF']);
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
