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
  points: string;
  glyph: string;
  box: { left: number; top: number; width: number; height: number };
};

/** Tight viewBox: the supplied 31×31 art minus its internal whitespace, stroke extents included. */
export const CANVAS_HEX_VIEWBOX = { x: 4.627, y: 0.05, width: 21.746, height: 30.9 } as const;
/** 51px wide — the 53px rail interior with 1px clearance against each vertical edge. */
export const CANVAS_HEX_CLUSTER_WIDTH = 51;
/** One thin stroke weight for every hexagon edge and glyph. */
export const CANVAS_HEX_STROKE_WIDTH = 0.8;

const CANVAS_HEX_CLIP = 'polygon(50% 0, 100% 25%, 100% 75%, 50% 100%, 0 75%, 0 25%)';
const CANVAS_HEX_EDGES = 'M15.5 0.6L20.6615 3.58 M20.6615 3.58L20.6615 9.54 M15.5 12.52L20.6615 9.54 M10.3385 9.54L15.5 12.52 M10.3385 9.54L10.3385 3.58 M10.3385 3.58L15.5 0.6 M15.5 18.48L15.5 12.52 M10.3385 21.46L15.5 18.48 M10.3385 21.46L5.177 18.48 M5.177 18.48L5.177 12.52 M5.177 12.52L10.3385 9.54 M20.6615 9.54L25.823 12.52 M25.823 12.52L25.823 18.48 M25.823 18.48L20.6615 21.46 M15.5 18.48L20.6615 21.46 M20.6615 21.46L20.6615 27.42 M20.6615 27.42L15.5 30.4 M15.5 30.4L10.3385 27.42 M10.3385 27.42L10.3385 21.46';

function canvasHexBox(points: string): CanvasHexCell['box'] {
  const pairs = points.trim().split(/\s+/).map(pair => pair.split(',').map(Number));
  const left = Math.min(...pairs.map(([x]) => x));
  const top = Math.min(...pairs.map(([, y]) => y));
  return {
    left,
    top,
    width: Math.max(...pairs.map(([x]) => x)) - left,
    height: Math.max(...pairs.map(([, y]) => y)) - top,
  };
}

function canvasHexCell(canvas: string, points: string, glyph: string): CanvasHexCell {
  return { canvas, points, glyph, box: canvasHexBox(points) };
}

export const CANVAS_HEX_CELLS: Record<CanvasHexCellKey, CanvasHexCell> = {
  graphs: canvasHexCell(
    'combined-graph',
    '15.5,0.6 20.6615,3.58 20.6615,9.54 15.5,12.52 10.3385,9.54 10.3385,3.58',
    'M13.35 6.56L17.65 6.56 M15.5 4.41L15.5 8.71',
  ),
  agents: canvasHexCell(
    'agent-canvas',
    '10.3385,9.54 15.5,12.52 15.5,18.48 10.3385,21.46 5.177,18.48 5.177,12.52',
    'M8.6385 13.8L12.0385 17.2 M8.6385 17.2L12.0385 13.8',
  ),
  home: canvasHexCell(
    'presentation',
    '20.6615,9.54 25.823,12.52 25.823,18.48 20.6615,21.46 15.5,18.48 15.5,12.52',
    'M18.6615 14.4L22.6615 14.4 M18.6615 16.6L22.6615 16.6',
  ),
  codeforest: canvasHexCell(
    'codeforest',
    '15.5,18.48 20.6615,21.46 20.6615,27.42 15.5,30.4 10.3385,27.42 10.3385,21.46',
    'M14.7 22.14L13.85 26.74 M17.15 22.14L16.3 26.74 M13.25 23.54L17.75 23.54 M13.25 25.34L17.75 25.34',
  ),
};

export const CANVAS_HEX_ORDER: CanvasHexCellKey[] = ['graphs', 'agents', 'home', 'codeforest'];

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
        <g fill="none" stroke={palette.inactive} strokeWidth={CANVAS_HEX_STROKE_WIDTH} strokeLinecap="round" strokeLinejoin="round">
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
              <polygon points={cell.points} fill="transparent" />
              {active && (
                <polygon points={cell.points} fill="none" stroke="currentColor" strokeWidth={CANVAS_HEX_STROKE_WIDTH}
                  strokeLinecap="round" strokeLinejoin="round" />
              )}
              <path d={cell.glyph} fill="none" stroke="currentColor" strokeWidth={CANVAS_HEX_STROKE_WIDTH}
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
