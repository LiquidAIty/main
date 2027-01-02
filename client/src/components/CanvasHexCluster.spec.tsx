// @vitest-environment jsdom
// Entity: Application Shell
// Relationship: Verifies the supplied four-hexagon Crown geometry, proportional transparent paths, independent hit targets and state colors.
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  CANVAS_HEX_CELLS, CANVAS_HEX_OUTLINE_STROKE_WIDTH, CANVAS_HEX_GLYPH_STROKE_WIDTH,
  CANVAS_HEX_ORDER, CANVAS_HEX_VIEWBOX, CanvasHexButton, CanvasHexCluster,
  type CanvasHexCellKey, type CanvasHexState,
} from './CanvasHexCluster';

const palette = { inactive: '#D0D0D0', selected: '#DDA77D', running: '#4FA2AD' } as const;
const inactive: Readonly<Record<CanvasHexCellKey, CanvasHexState>> =
  { graphs: 'inactive', agents: 'inactive', home: 'inactive', codeforest: 'inactive' };

afterEach(cleanup);

function Crown({ states = inactive, clicks = {
  graphs: vi.fn(), agents: vi.fn(), home: vi.fn(), codeforest: vi.fn(),
} }: {
  states?: Readonly<Record<CanvasHexCellKey, CanvasHexState>>;
  clicks?: Record<CanvasHexCellKey, ReturnType<typeof vi.fn>>;
}) {
  const labels = { graphs: 'Graphs', agents: 'Agents', home: 'Project Home', codeforest: 'CodeForest' } as const;
  return <>
    <CanvasHexCluster states={states} palette={palette} width={40.5}>
      {CANVAS_HEX_ORDER.map(key => (
        <CanvasHexButton key={key} cell={key} state={states[key]} color={palette[states[key]]}
          aria-label={labels[key]} title={labels[key]} onClick={clicks[key]} />
      ))}
    </CanvasHexCluster>
  </>;
}

describe('LiquidAIty Crown canvas selector', () => {
  it('uses the supplied viewBox and outline paths, with a 32-unit top hexagon and 23-unit secondary hexagons', () => {
    expect(CANVAS_HEX_VIEWBOX).toEqual({ x: 38, y: 8, width: 84, height: 137 });
    expect(CANVAS_HEX_ORDER.map(key => CANVAS_HEX_CELLS[key].outline)).toEqual([
      'M80 10 107.7128 26V58L80 74 52.2872 58V26Z',
      'M60.0814 62.5 80 74V97L60.0814 108.5 40.1628 97V74Z',
      'M99.9186 62.5 119.8372 74V97L99.9186 108.5 80 97V74Z',
      'M80 97 99.9186 108.5V131.5L80 143 60.0814 131.5V108.5Z',
    ]);
    expect(CANVAS_HEX_ORDER.map(key => CANVAS_HEX_CELLS[key].glyph)).toEqual([
      'M68 42h24M80 30v24',
      'm54.0814 79.5 12 12m0-12-12 12',
      'M92.9186 81h14m-14 9h14',
      'm76 111-4 18m16-18-4 18M69 117h22m-24 7h22',
    ]);
    expect(CANVAS_HEX_OUTLINE_STROKE_WIDTH).toBe(2.3);
    expect(CANVAS_HEX_GLYPH_STROKE_WIDTH).toBe(2.8);
    const { graphs, agents, home, codeforest } = CANVAS_HEX_CELLS;
    expect(graphs.box).toEqual({ left: 52.2872, top: 10, width: 55.4256, height: 64 });
    expect(agents.box).toEqual({ left: 40.1628, top: 62.5, width: 39.8372, height: 46 });
    expect(home.box.left).toBe(80);
    expect(home.box.top).toBe(62.5);
    expect(home.box.width).toBeCloseTo(39.8372, 5);
    expect(home.box.height).toBe(46);
    expect(codeforest.box.left).toBe(60.0814);
    expect(codeforest.box.top).toBe(97);
    expect(codeforest.box.width).toBeCloseTo(39.8372, 5);
    expect(codeforest.box.height).toBe(46);
    expect(graphs.box.height / 2).toBe(32);
    expect(agents.box.height / 2).toBe(23);
    expect(home.box.height / 2).toBe(23);
    expect(codeforest.box.height / 2).toBe(23);
  });

  it('scales proportionally and paints transparent contours with separate outline and glyph strokes', () => {
    const { container } = render(<Crown />);
    const svg = container.querySelector('[data-testid="rail-canvas-cluster"] svg')!;
    expect(svg.getAttribute('viewBox')).toBe('38 8 84 137');
    expect(svg.getAttribute('width')).toBe('40.5');
    expect(Number(svg.getAttribute('height'))).toBeCloseTo(40.5 * 137 / 84, 6);
    expect(container.querySelector('img')).toBeNull();
    expect(svg.querySelector('g')?.getAttribute('fill')).toBe('none');
    expect(svg.querySelector('g')?.getAttribute('stroke-width')).toBe('2.3');
    for (const key of CANVAS_HEX_ORDER) {
      const cell = container.querySelector(`[data-canvas="${CANVAS_HEX_CELLS[key].canvas}"]`)!;
      expect(cell.querySelector('.canvas-cell-outline')).toBeNull();
      const glyph = cell.querySelector('.canvas-cell-glyph')!;
      expect(glyph.getAttribute('fill')).toBe('none');
      expect(glyph.getAttribute('stroke-width')).toBe('2.8');
    }
  });

  it('uses the top hexagons larger box for its independent hit target without shifting the other three', () => {
    render(<Crown />);
    const expected = {
      Graphs: { left: 17.0086, top: 1.4599, width: 65.9829, height: 46.7153 },
      Agents: { left: 2.5748, top: 39.781, width: 47.4252, height: 33.5766 },
      'Project Home': { left: 50, top: 39.781, width: 47.4252, height: 33.5766 },
      CodeForest: { left: 26.2874, top: 64.9635, width: 47.4252, height: 33.5766 },
    } as const;
    for (const [label, box] of Object.entries(expected)) {
      const button = screen.getByRole('button', { name: label });
      expect(button.getAttribute('type')).toBe('button');
      expect(button.getAttribute('title')).toBe(label);
      expect(parseFloat(button.style.left)).toBeCloseTo(box.left, 3);
      expect(parseFloat(button.style.top)).toBeCloseTo(box.top, 3);
      expect(parseFloat(button.style.width)).toBeCloseTo(box.width, 3);
      expect(parseFloat(button.style.height)).toBeCloseTo(box.height, 3);
      expect(button.style.background).toBe('transparent');
      expect(button.style.clipPath).toBe('polygon(50% 0, 100% 25%, 100% 75%, 50% 100%, 0 75%, 0 25%)');
    }
  });

  it('keeps each destination independently clickable and colors only the active hexagon', () => {
    const clicks = { graphs: vi.fn(), agents: vi.fn(), home: vi.fn(), codeforest: vi.fn() };
    const { container, unmount } = render(<Crown clicks={clicks} />);
    for (const label of ['Graphs', 'Agents', 'Project Home', 'CodeForest']) {
      fireEvent.click(screen.getByRole('button', { name: label }));
    }
    expect(CANVAS_HEX_ORDER.map(key => clicks[key].mock.calls.length)).toEqual([1, 1, 1, 1]);
    expect([...container.querySelectorAll<HTMLElement>('.canvas-cell')].every(cell => cell.style.color === 'rgb(208, 208, 208)'))
      .toBe(true);
    unmount();
    const selected = render(<Crown states={{ ...inactive, graphs: 'selected' }} />);
    expect(selected.container.querySelector<SVGGElement>('[data-canvas="combined-graph"]')?.style.color)
      .toBe('rgb(221, 167, 125)');
    const top = selected.container.querySelector('[data-canvas="combined-graph"]')!;
    expect(top.querySelector('.canvas-cell-outline')?.getAttribute('d')).toBe(CANVAS_HEX_CELLS.graphs.outline);
    expect(top.querySelector('.canvas-cell-outline')?.getAttribute('stroke-width')).toBe('2.3');
    for (const canvas of ['agent-canvas', 'presentation', 'codeforest']) {
      const cell = selected.container.querySelector<SVGGElement>(`[data-canvas="${canvas}"]`)!;
      expect(cell.style.color).toBe('rgb(208, 208, 208)');
      expect(cell.querySelector('.canvas-cell-outline')).toBeNull();
    }
  });
});
