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
  background = 'var(--app-graph-paper, #202025)', intensity = 100 }: {
  zIndex?: number;
  viewport?: { x: number; y: number; zoom: number };
  background?: string;
  intensity?: number;
}) {
  const majorGap = getGraphMajorGridGap() * viewport.zoom;
  const minorGap = GRAPH_WORKSPACE.worldGridGap * viewport.zoom;
  const minorWidth = GRAPH_THEME.graphPaper.lineWidth * viewport.zoom;
  const majorWidth = 1.25 * viewport.zoom;
  const strength = Math.max(0, Math.min(100, intensity)) / 100;
  const originMask = {
    maskSize: 'calc(100% - var(--app-canvas-origin, 0px)) 100%',
    WebkitMaskSize: 'calc(100% - var(--app-canvas-origin, 0px)) 100%',
    maskPosition: 'var(--app-canvas-origin, 0px) 0',
    WebkitMaskPosition: 'var(--app-canvas-origin, 0px) 0',
    maskRepeat: 'no-repeat', WebkitMaskRepeat: 'no-repeat',
  } as CSSProperties;
  const gridBase: CSSProperties = {
    position: 'absolute', inset: 0, pointerEvents: 'none',
    backgroundPosition: `${viewport.x}px ${viewport.y}px`,
  };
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
      }}
    >
      <div aria-hidden="true" style={{
        ...gridBase, backgroundImage: 'var(--app-paper-gradient, none)', opacity: strength,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--vertical" data-grid-weight="minor" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-vertical-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-vertical-primary-mask)', WebkitMaskImage: 'var(--app-grid-vertical-primary-mask)',
        backgroundImage: `linear-gradient(to right, var(--grid-vertical-primary, #727FC0) 0 ${minorWidth}px, transparent ${minorWidth}px)`,
        backgroundSize: `${minorGap}px ${minorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--vertical" data-grid-weight="minor" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-vertical-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-vertical-secondary-mask)', WebkitMaskImage: 'var(--app-grid-vertical-secondary-mask)',
        backgroundImage: `linear-gradient(to right, var(--grid-vertical-secondary, #727FC0) 0 ${minorWidth}px, transparent ${minorWidth}px)`,
        backgroundSize: `${minorGap}px ${minorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--vertical" data-grid-weight="major" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-vertical-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-vertical-primary-mask)', WebkitMaskImage: 'var(--app-grid-vertical-primary-mask)',
        backgroundImage: `linear-gradient(to right, var(--grid-major-vertical-primary, #727FC0) 0 ${majorWidth}px, transparent ${majorWidth}px)`,
        backgroundSize: `${majorGap}px ${majorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--vertical" data-grid-weight="major" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-vertical-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-vertical-secondary-mask)', WebkitMaskImage: 'var(--app-grid-vertical-secondary-mask)',
        backgroundImage: `linear-gradient(to right, var(--grid-major-vertical-secondary, #727FC0) 0 ${majorWidth}px, transparent ${majorWidth}px)`,
        backgroundSize: `${majorGap}px ${majorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--horizontal" data-grid-weight="minor" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-horizontal-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-horizontal-primary-mask)', WebkitMaskImage: 'var(--app-grid-horizontal-primary-mask)',
        backgroundImage: `linear-gradient(to bottom, var(--grid-horizontal-primary, #A65A98) 0 ${minorWidth}px, transparent ${minorWidth}px)`,
        backgroundSize: `${minorGap}px ${minorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--horizontal" data-grid-weight="minor" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-horizontal-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-horizontal-secondary-mask)', WebkitMaskImage: 'var(--app-grid-horizontal-secondary-mask)',
        backgroundImage: `linear-gradient(to bottom, var(--grid-horizontal-secondary, #A65A98) 0 ${minorWidth}px, transparent ${minorWidth}px)`,
        backgroundSize: `${minorGap}px ${minorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--horizontal" data-grid-weight="major" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-horizontal-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-horizontal-primary-mask)', WebkitMaskImage: 'var(--app-grid-horizontal-primary-mask)',
        backgroundImage: `linear-gradient(to bottom, var(--grid-major-horizontal-primary, #A65A98) 0 ${majorWidth}px, transparent ${majorWidth}px)`,
        backgroundSize: `${majorGap}px ${majorGap}px`,
      }} />
      <div aria-hidden="true" className="graph-paper-grid graph-paper-grid--horizontal" data-grid-weight="major" style={{
        ...gridBase, ...originMask, opacity: `calc(var(--grid-horizontal-opacity, 0.28) * ${strength})`,
        maskImage: 'var(--app-grid-horizontal-secondary-mask)', WebkitMaskImage: 'var(--app-grid-horizontal-secondary-mask)',
        backgroundImage: `linear-gradient(to bottom, var(--grid-major-horizontal-secondary, #A65A98) 0 ${majorWidth}px, transparent ${majorWidth}px)`,
        backgroundSize: `${majorGap}px ${majorGap}px`,
      }} />
      <div aria-hidden="true" style={{
        position: 'absolute', inset: '0 0 0 auto', zIndex: 1, width: 'clamp(24px, 3.2vw, 48px)',
        pointerEvents: 'none', background: 'linear-gradient(to right, transparent, var(--app-buffer-color, rgba(137,105,210,0.1)))',
      }} />
    </div>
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
