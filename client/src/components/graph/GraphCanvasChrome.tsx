/**
 * Entity: Project Knowledge Graph
 * Relationship: This file renders the shared graph-paper substrate and accessible pan, zoom, and fit controls used by the Project knowledge canvas.
 * Entity: Card Topology
 * Relationship: This file supplies the same viewport-aligned canvas chrome to the saved Card topology surface.
 */

import type { CSSProperties } from 'react';

import { GRAPH_WORKSPACE, getGraphMajorGridGap } from './graphWorkspaceContract';
import { GRAPH_THEME, graphControlButtonStyle, graphControlStackStyle } from './graphVisualTokens';

export function GraphPaperBackground({ zIndex = 0, viewport = { x: 0, y: 0, zoom: 1 },
  background = 'var(--app-graph-paper, #0b0e12)', intensity = 100 }: {
  zIndex?: number;
  viewport?: { x: number; y: number; zoom: number };
  background?: string;
  intensity?: number;
}) {
  const majorGap = getGraphMajorGridGap() * viewport.zoom;
  const minorGap = GRAPH_WORKSPACE.worldGridGap * viewport.zoom;
  const lineWidth = GRAPH_THEME.graphPaper.lineWidth * viewport.zoom;
  const strength = Math.max(0, Math.min(100, intensity)) / 100;
  const minor = `rgb(var(--app-grid-rgb, 167 176 186) / ${GRAPH_THEME.graphPaper.minorOpacity * strength})`;
  const major = `rgb(var(--app-grid-rgb, 167 176 186) / ${GRAPH_THEME.graphPaper.majorOpacity * strength})`;
  return (
    <div
      aria-hidden="true"
      className="graph-paper-background"
      data-material="canvas"
      style={{
        position: 'absolute',
        inset: 0,
        zIndex,
        pointerEvents: 'none',
        backgroundColor: background,
        backgroundImage: [
          `linear-gradient(to right, ${minor} ${lineWidth}px, transparent ${lineWidth}px)`,
          `linear-gradient(to bottom, ${minor} ${lineWidth}px, transparent ${lineWidth}px)`,
          `linear-gradient(to right, ${major} ${lineWidth}px, transparent ${lineWidth}px)`,
          `linear-gradient(to bottom, ${major} ${lineWidth}px, transparent ${lineWidth}px)`,
          `var(--app-paper-wash, ${GRAPH_THEME.background.agentSurface})`,
        ].join(','),
        backgroundSize: [
          `${minorGap}px ${minorGap}px`,
          `${minorGap}px ${minorGap}px`,
          `${majorGap}px ${majorGap}px`,
          `${majorGap}px ${majorGap}px`,
          'auto, auto, auto',
        ].join(','),
        backgroundPosition: [...Array(4).fill(`${viewport.x}px ${viewport.y}px`), '0 0, 0 0, 0 0'].join(','),
      }}
    />
  );
}

export function GraphNavigationControls({
  onZoomIn,
  onZoomOut,
  onFit,
  onPan,
  onHome,
  onBack,
  onPrevious,
  onNext,
  style,
}: {
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFit: () => void;
  onPan?: (direction: 'left' | 'up' | 'down' | 'right') => void;
  onHome?: () => void;
  onBack?: () => void;
  onPrevious?: () => void;
  onNext?: () => void;
  style?: CSSProperties;
}) {
  const button = graphControlButtonStyle({ borderBottom: `1px solid ${GRAPH_THEME.controls.border}` });
  const compactButton = graphControlButtonStyle({ width: 32, height: 32, padding: 0 });
  return (
    <div
      data-testid="graph-navigation-controls"
      style={{
        ...graphControlStackStyle,
        left: 'auto',
        right: 16,
        bottom: 16,
        ...(onPan ? { display: 'grid', gridTemplateColumns: 'repeat(4, 32px)', gridTemplateRows: 'repeat(2, 32px)' } : {}),
        ...style,
      }}
    >
      {onPan ? (['left', 'up', 'down', 'right'] as const).map((direction) => <button
        key={direction} type="button" aria-label={`Pan ${direction}`} title={`Pan ${direction}`}
        style={compactButton} onClick={() => onPan(direction)}>
        {{ left: '←', up: '↑', down: '↓', right: '→' }[direction]}
      </button>) : null}
      <button type="button" aria-label="Zoom in" title="Zoom in" style={onPan ? compactButton : button} onClick={onZoomIn}>+</button>
      <button type="button" aria-label="Zoom out" title="Zoom out" style={onPan ? compactButton : button} onClick={onZoomOut}>−</button>
      <button type="button" aria-label="Fit view" title="Fit view"
        style={onPan ? { ...compactButton, width: 64, gridColumn: 'span 2' } : graphControlButtonStyle()} onClick={onFit}>
        <svg width="14" height="14" viewBox="0 0 14 14" aria-hidden="true">
          <path d="M2.25 5.25V2.25h3M8.75 2.25h3v3M11.75 8.75v3h-3M5.25 11.75h-3v-3" fill="none" stroke="currentColor" strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      {onHome ? <button type="button" aria-label="Home camera" title="Home" style={onPan ? compactButton : button} onClick={onHome}>⌂</button> : null}
      {onBack ? <button type="button" aria-label="Back camera" title="Back" style={onPan ? compactButton : button} onClick={onBack}>↶</button> : null}
      {onPrevious ? <button type="button" aria-label="Previous presentation step" title="Previous" style={onPan ? compactButton : button} onClick={onPrevious}>←</button> : null}
      {onNext ? <button type="button" aria-label="Next presentation step" title="Next" style={onPan ? compactButton : button} onClick={onNext}>→</button> : null}
    </div>
  );
}
