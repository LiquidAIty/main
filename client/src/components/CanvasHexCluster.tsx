/**
 * Entity: Application Shell
 * Relationship: The shared four-hexagon LiquidAIty mark and canvas selector (+ Combined Graph, × Agent Canvas, = Presentation/Home, # CodeForest) reused across the workspace rail, agent interfaces and web slices.
 */
import type { ButtonHTMLAttributes, CSSProperties, ReactNode } from 'react';

export type CanvasHexCellKey = 'graphs' | 'agents' | 'home' | 'codeforest';
export type CanvasHexState = 'inactive' | 'selected' | 'running';
export type CanvasHexPalette = Readonly<Record<CanvasHexState, string>>;

type CanvasHexCell = {
  canvas: string;
  outline: string;
  glyph: string;
  box: { left: number; top: number; width: number; height: number };
};

/** Supplied LiquidAIty Crown viewBox. */
export const CANVAS_HEX_VIEWBOX = { x: 38, y: 8, width: 84, height: 137 } as const;
/** 51px wide — the 53px rail interior with 1px clearance against each vertical edge. */
export const CANVAS_HEX_CLUSTER_WIDTH = 51;
export const CANVAS_HEX_OUTLINE_STROKE_WIDTH = 2.3;
export const CANVAS_HEX_GLYPH_STROKE_WIDTH = 2.8;

const CANVAS_HEX_CLIP = 'polygon(50% 0, 100% 25%, 100% 75%, 50% 100%, 0 75%, 0 25%)';

function canvasHexBox(outline: string): CanvasHexCell['box'] {
  const tokens = outline.match(/[MLHVZ]|-?\d*\.?\d+/g) ?? [];
  let index = 0, command = '', x = 0, y = 0;
  let left = Infinity, top = Infinity, right = -Infinity, bottom = -Infinity;
  const read = () => Number(tokens[index++]);
  const include = (nextX: number, nextY: number) => {
    x = nextX; y = nextY;
    left = Math.min(left, x); right = Math.max(right, x);
    top = Math.min(top, y); bottom = Math.max(bottom, y);
  };
  while (index < tokens.length) {
    if (/^[MLHVZ]$/.test(tokens[index])) command = tokens[index++];
    if (command === 'M' || command === 'L') {
      include(read(), read());
      if (command === 'M') command = 'L';
    } else if (command === 'V') {
      include(x, read());
    } else if (command === 'H') {
      include(read(), y);
    }
  }
  return { left, top, width: right - left, height: bottom - top };
}

function canvasHexCell(canvas: string, outline: string, glyph: string): CanvasHexCell {
  return { canvas, outline, glyph, box: canvasHexBox(outline) };
}

export const CANVAS_HEX_CELLS: Record<CanvasHexCellKey, CanvasHexCell> = {
  graphs: canvasHexCell(
    'combined-graph',
    'M80 10 107.7128 26V58L80 74 52.2872 58V26Z',
    'M68 42h24M80 30v24',
  ),
  agents: canvasHexCell(
    'agent-canvas',
    'M60.0814 62.5 80 74V97L60.0814 108.5 40.1628 97V74Z',
    'm54.0814 79.5 12 12m0-12-12 12',
  ),
  home: canvasHexCell(
    'presentation',
    'M99.9186 62.5 119.8372 74V97L99.9186 108.5 80 97V74Z',
    'M92.9186 81h14m-14 9h14',
  ),
  codeforest: canvasHexCell(
    'codeforest',
    'M80 97 99.9186 108.5V131.5L80 143 60.0814 131.5V108.5Z',
    'm76 111-4 18m16-18-4 18M69 117h22m-24 7h22',
  ),
};

export const CANVAS_HEX_ORDER: CanvasHexCellKey[] = ['graphs', 'agents', 'home', 'codeforest'];
const CANVAS_HEX_EDGES = CANVAS_HEX_ORDER.map(key => CANVAS_HEX_CELLS[key].outline).join(' ');

export function CanvasHexCluster({ states, palette, cellColors, width = CANVAS_HEX_CLUSTER_WIDTH, style, children }: {
  states: Readonly<Record<CanvasHexCellKey, CanvasHexState>>;
  palette: CanvasHexPalette;
  cellColors?: Partial<Record<CanvasHexCellKey, string>>;
  width?: number;
  style?: CSSProperties;
  children?: ReactNode;
}) {
  const height = (width * CANVAS_HEX_VIEWBOX.height) / CANVAS_HEX_VIEWBOX.width;
  const viewBox = `${CANVAS_HEX_VIEWBOX.x} ${CANVAS_HEX_VIEWBOX.y} ${CANVAS_HEX_VIEWBOX.width} ${CANVAS_HEX_VIEWBOX.height}`;
  return (
    <div data-testid="rail-canvas-cluster"
      style={{ position: 'relative', width, height, flex: 'none', ...style }}>
      <svg width={width} height={height} viewBox={viewBox}
        aria-hidden="true" focusable="false" style={{ display: 'block', overflow: 'visible' }}>
        <g fill="none" stroke={palette.inactive} strokeWidth={CANVAS_HEX_OUTLINE_STROKE_WIDTH} strokeLinejoin="round">
          <path d={CANVAS_HEX_EDGES} />
        </g>
        {CANVAS_HEX_ORDER.map(key => {
          const cell = CANVAS_HEX_CELLS[key];
          const state = states[key];
          const color = cellColors?.[key] ?? palette[state];
          const active = state !== 'inactive';
          return (
            <g key={key} className="canvas-cell" data-canvas={cell.canvas} data-icon-state={state}
              style={{ color }}>
              {active && (
                <path className="canvas-cell-outline" d={cell.outline} fill="none" stroke="currentColor"
                  strokeWidth={CANVAS_HEX_OUTLINE_STROKE_WIDTH} strokeLinejoin="round" />
              )}
              <path className="canvas-cell-glyph" d={cell.glyph} fill="none" stroke="currentColor"
                strokeWidth={CANVAS_HEX_GLYPH_STROKE_WIDTH}
                strokeLinecap="round" strokeLinejoin="round" />
            </g>
          );
        })}
      </svg>
      {children}
    </div>
  );
}

export function CanvasHexButton({ cell, state, color, ...rest }: {
  cell: CanvasHexCellKey;
  state: CanvasHexState;
  color: string;
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'style'>) {
  const { box } = CANVAS_HEX_CELLS[cell];
  return (
    <button
      type="button"
      {...rest}
      data-icon-state={state}
      style={{
        position: 'absolute',
        left: `${((box.left - CANVAS_HEX_VIEWBOX.x) / CANVAS_HEX_VIEWBOX.width) * 100}%`,
        top: `${((box.top - CANVAS_HEX_VIEWBOX.y) / CANVAS_HEX_VIEWBOX.height) * 100}%`,
        width: `${(box.width / CANVAS_HEX_VIEWBOX.width) * 100}%`,
        height: `${(box.height / CANVAS_HEX_VIEWBOX.height) * 100}%`,
        clipPath: CANVAS_HEX_CLIP,
        padding: 0,
        border: 0,
        background: 'transparent',
        cursor: 'pointer',
        color,
      }}
    />
  );
}
