/**
 * Entity: Project Knowledge Graph
 * Relationship: This file renders the shared graph-paper substrate and accessible pan, zoom, and fit controls used by the Project knowledge canvas.
 * Entity: Card Topology
 * Relationship: This file supplies the same viewport-aligned canvas chrome to the saved Card topology surface.
 */

import { useEffect, useRef, type CSSProperties } from 'react';

import {
  DESIGN_TOKEN_APPLIED_EVENT, readDesignTokens, type DesignTokens,
} from '../../../../../../CodeForest/graph-ui/src/appearance/designSystem';
import {
  fieldStrength, fieldT, hexChannels, horizontalGridColor, rgba, verticalGridColor,
} from '../../../../../../CodeForest/graph-ui/src/appearance/canvasField';
import { interpolateOKLab } from './lunarBioluminescence';
import { GRAPH_THEME, graphControlButtonStyle, graphControlStackStyle } from './graphVisualTokens';

type CanvasViewport = { x: number; y: number; zoom: number };
const GRADIENT_STOPS = 8;

function paintField(ctx: CanvasRenderingContext2D, width: number, height: number, tokens: DesignTokens) {
  const fieldWidth = Math.max(1, Math.min(320, Math.round(width / 3)));
  const fieldHeight = Math.max(1, Math.min(220, Math.round(height / 3)));
  const scratch = document.createElement('canvas');
  scratch.width = fieldWidth;
  scratch.height = fieldHeight;
  const fieldCtx = scratch.getContext('2d');
  if (!fieldCtx) return;
  const pixels = fieldCtx.createImageData(fieldWidth, fieldHeight);
  const lookup = new Uint8Array(256 * 3);
  for (let i = 0; i < 256; i++) {
    const color = hexChannels(interpolateOKLab(tokens.canvas.gradientStart, tokens.canvas.gradientEnd, i / 255));
    lookup[i * 3] = color[0];
    lookup[i * 3 + 1] = color[1];
    lookup[i * 3 + 2] = color[2];
  }
  const base = hexChannels(tokens.canvas.charcoal);
  let offset = 0;
  for (let py = 0; py < fieldHeight; py++) {
    const ny = (py + 0.5) / fieldHeight;
    for (let px = 0; px < fieldWidth; px++) {
      const nx = (px + 0.5) / fieldWidth;
      const lookupOffset = Math.round(fieldT(nx, ny) * 255) * 3;
      const alpha = fieldStrength(nx, tokens);
      pixels.data[offset++] = Math.round(base[0] + (lookup[lookupOffset] - base[0]) * alpha);
      pixels.data[offset++] = Math.round(base[1] + (lookup[lookupOffset + 1] - base[1]) * alpha);
      pixels.data[offset++] = Math.round(base[2] + (lookup[lookupOffset + 2] - base[2]) * alpha);
      pixels.data[offset++] = 255;
    }
  }
  fieldCtx.putImageData(pixels, 0, 0);
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'high';
  ctx.drawImage(scratch, 0, 0, width, height);
}

function paintGrid(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  tokens: DesignTokens,
  viewport: CanvasViewport,
  intensity: number,
) {
  const zoom = Math.max(0.15, viewport.zoom || 1);
  const strength = Math.max(0, Math.min(100, intensity)) / 100;
  const clamp = (value: number) => Math.max(0, Math.min(1, value));
  const lineGradient = (vertical: boolean, position: number, opacity: number) => {
    const gradient = vertical
      ? ctx.createLinearGradient(0, 0, 0, height)
      : ctx.createLinearGradient(0, 0, width, 0);
    for (let stop = 0; stop <= GRADIENT_STOPS; stop++) {
      const progress = stop / GRADIENT_STOPS;
      const color = vertical
        ? verticalGridColor(tokens, clamp(position / width), progress)
        : horizontalGridColor(tokens, progress, clamp(position / height));
      gradient.addColorStop(progress, rgba(color, opacity));
    }
    return gradient;
  };

  for (const vertical of [true, false]) {
    const length = vertical ? width : height;
    const screenOffset = vertical ? viewport.x : viewport.y;
    const minorGap = tokens.canvas.minorStep * zoom;
    const majorGap = tokens.canvas.majorStep * zoom;
    const minorWidth = tokens.canvas.minorWidth * zoom;
    const majorWidth = tokens.canvas.majorWidth * zoom;
    const minorOpacity = (vertical ? tokens.canvas.verticalMinor : tokens.canvas.horizontalMinor) * strength;
    const majorOpacity = (vertical ? tokens.canvas.verticalMajor : tokens.canvas.horizontalMajor) * strength;
    const key = (value: number) => value.toFixed(3);

    const majorPositions = new Set<string>();
    for (let index = Math.floor(-screenOffset / majorGap); index <= Math.ceil((length - screenOffset) / majorGap); index++) {
      const position = screenOffset + index * majorGap;
      if (position >= -majorWidth && position <= length + majorWidth) majorPositions.add(key(position));
    }

    const stroke = (position: number, lineWidth: number, opacity: number) => {
      if (opacity <= 0) return;
      ctx.strokeStyle = lineGradient(vertical, position, opacity);
      ctx.lineWidth = Math.max(0.5, lineWidth);
      ctx.beginPath();
      if (vertical) {
        ctx.moveTo(position, 0);
        ctx.lineTo(position, height);
      } else {
        ctx.moveTo(0, position);
        ctx.lineTo(width, position);
      }
      ctx.stroke();
    };

    for (let index = Math.floor(-screenOffset / minorGap); index <= Math.ceil((length - screenOffset) / minorGap); index++) {
      const position = screenOffset + index * minorGap;
      if (position < -minorWidth || position > length + minorWidth || majorPositions.has(key(position))) continue;
      stroke(position, minorWidth, minorOpacity);
    }
    for (let index = Math.floor(-screenOffset / majorGap); index <= Math.ceil((length - screenOffset) / majorGap); index++) {
      const position = screenOffset + index * majorGap;
      if (position >= -majorWidth && position <= length + majorWidth) stroke(position, majorWidth, majorOpacity);
    }
  }
}

export function GraphPaperBackground({ zIndex = 0, viewport = { x: 0, y: 0, zoom: 1 },
  background = 'var(--ds-charcoal, #17151d)', intensity = 100 }: {
  zIndex?: number;
  viewport?: CanvasViewport;
  background?: string;
  intensity?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    let queued = 0;
    const draw = () => {
      const canvas = canvasRef.current;
      if (!canvas) return;
      const bounds = canvas.getBoundingClientRect();
      if (bounds.width < 2 || bounds.height < 2) return;
      const dpr = Math.max(1, Math.min(2, window.devicePixelRatio || 1));
      const pixelWidth = Math.max(1, Math.round(bounds.width * dpr));
      const pixelHeight = Math.max(1, Math.round(bounds.height * dpr));
      if (canvas.width !== pixelWidth || canvas.height !== pixelHeight) {
        canvas.width = pixelWidth;
        canvas.height = pixelHeight;
      }
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, bounds.width, bounds.height);
      const tokens = readDesignTokens();
      paintField(ctx, bounds.width, bounds.height, tokens);
      paintGrid(ctx, bounds.width, bounds.height, tokens, viewport, intensity);
      ctx.fillStyle = rgba(hexChannels(tokens.film.tint), tokens.film.opacity);
      ctx.fillRect(0, 0, bounds.width, bounds.height);
    };
    const requestDraw = () => {
      if (queued) return;
      queued = typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame(() => { queued = 0; draw(); })
        : window.setTimeout(() => { queued = 0; draw(); }, 0);
    };

    draw();
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(requestDraw) : null;
    observer?.observe(canvasRef.current!);
    window.addEventListener('resize', requestDraw);
    window.addEventListener(DESIGN_TOKEN_APPLIED_EVENT, requestDraw);
    return () => {
      if (queued) {
        if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(queued);
        else window.clearTimeout(queued);
      }
      observer?.disconnect();
      window.removeEventListener('resize', requestDraw);
      window.removeEventListener(DESIGN_TOKEN_APPLIED_EVENT, requestDraw);
    };
  }, [intensity, viewport.x, viewport.y, viewport.zoom]);

  return <canvas
    ref={canvasRef}
    aria-hidden="true"
    className="graph-paper-background"
    data-material="canvas"
    style={{
      position: 'absolute', inset: 0, zIndex, width: '100%', height: '100%', pointerEvents: 'none',
      display: 'block', backgroundColor: background,
    }}
  />;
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
