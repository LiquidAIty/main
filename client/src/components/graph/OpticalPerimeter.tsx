/**
 * Entity: Application Shell
 * Relationship: Draws the three-sided optical-glass contour above the visible workspace viewport without consuming layout or pointer input.
 */
import { useEffect, useId, useRef, useState, type CSSProperties } from 'react';
import { derivePerimeterLights, spatialWeight, type MoonObservation } from './lunarBioluminescence';

const number = (value: number) => value.toFixed(2);

function contour(width: number, height: number, edge: number, bloom: number) {
  const w = width, h = height, e = Math.min(edge, w);
  const edgeX = Math.max(0, w - e);
  const thickness = (x: number) => e * spatialWeight(w > 0 ? x / w : 0);
  const samples = Math.max(12, Math.min(48, Math.ceil(w / 24)));
  const points: string[] = [`M0 0`, `L${number(w)} 0`, `L${number(w)} ${number(h)}`, `L0 ${number(h)}`, `L0 ${number(h - thickness(0))}`];
  for (let index = 1; index <= samples; index++) {
    const x = edgeX * index / samples;
    points.push(`L${number(x)} ${number(h - thickness(x))}`);
  }
  points.push(`L${number(edgeX)} ${number(thickness(edgeX))}`);
  for (let index = samples - 1; index >= 0; index--) {
    const x = edgeX * index / samples;
    points.push(`L${number(x)} ${number(thickness(x))}`);
  }
  points.push('Z');
  const radius = Math.max(0, bloom);
  return { d: points.join(' '), radius };
}

export function OpticalPerimeter({ left = 0, observation, edgeWidth = 3, edgeBloom = 12, style }: {
  left?: number;
  observation?: MoonObservation | null;
  edgeWidth?: number;
  edgeBloom?: number;
  style?: CSSProperties;
}) {
  const uid = useId().replace(/:/g, '');
  const host = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const node = host.current;
    if (!node) return;
    const measure = () => setSize(current => current.width === node.clientWidth && current.height === node.clientHeight
      ? current : { width: node.clientWidth, height: node.clientHeight });
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener('resize', measure);
    return () => { observer?.disconnect(); window.removeEventListener('resize', measure); };
  }, []);
  useEffect(() => {
    const frame = requestAnimationFrame(() => setReady(true));
    return () => cancelAnimationFrame(frame);
  }, []);

  const { width, height } = size;
  const drawable = width > 1 && height > 1;
  const edge = Math.max(1, Math.min(6, edgeWidth));
  const bloom = Math.max(0, Math.min(24, edgeBloom));
  const shape = drawable ? contour(width, height, edge, bloom) : null;
  const lights = drawable && observation ? derivePerimeterLights(observation.dayProgress, width, height) : null;
  const radius = Math.max(64, Math.min(190, Math.min(width, height) * 0.3));
  const duration = Math.max(1000, observation
    ? (observation.nextAt ?? ((observation.now ?? Date.now()) + 120_000)) - (observation.now ?? Date.now()) : 120_000);
  const fade = Array.from({ length: 17 }, (_, index) => {
    const x = index / 16;
    return `${(x * 100).toFixed(1)}%`;
  });
  const fadeStops = Array.from({ length: 17 }, (_, index) => {
    const x = index / 16;
    return { offset: fade[index], opacity: spatialWeight(x).toFixed(3) };
  });
  return (
    <div ref={host} className="film-perimeter" aria-hidden="true" data-ready={ready ? 'on' : undefined}
      style={{ left, '--app-clock-duration': `${duration}ms`, ...style } as CSSProperties}>
      {shape && lights ? (
        <svg width="100%" height="100%" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" focusable="false">
          <defs>
            <linearGradient id={`${uid}-tone`} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2={width} y2={height}>
              <stop offset="0%" stopColor="var(--edge-color-a, #6986DE)" />
              <stop offset="35%" stopColor="var(--edge-color-c, #8969D2)" />
              <stop offset="72%" stopColor="var(--edge-color-b, #BC62BD)" />
              <stop offset="100%" stopColor="var(--edge-color-a, #6986DE)" />
            </linearGradient>
            <linearGradient id={`${uid}-fade`} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2={width} y2="0">
              {fadeStops.map(stop => <stop key={stop.offset} offset={stop.offset} stopColor="#fff" stopOpacity={stop.opacity} />)}
            </linearGradient>
            <mask id={`${uid}-mask`} maskUnits="userSpaceOnUse" x="0" y="0" width={width} height={height}>
              <rect width={width} height={height} fill={`url(#${uid}-fade)`} />
            </mask>
            <clipPath id={`${uid}-clip`}><path d={shape.d} /></clipPath>
            <radialGradient id={`${uid}-light-a`} gradientUnits="userSpaceOnUse" cx="0" cy="0" r={radius}>
              <stop offset="0%" stopColor="var(--edge-color-a, #6986DE)" stopOpacity=".96" />
              <stop offset="38%" stopColor="var(--edge-color-c, #8969D2)" stopOpacity=".50" />
              <stop offset="100%" stopColor="var(--edge-color-c, #8969D2)" stopOpacity="0" />
            </radialGradient>
            <radialGradient id={`${uid}-light-b`} gradientUnits="userSpaceOnUse" cx="0" cy="0" r={radius}>
              <stop offset="0%" stopColor="var(--edge-color-b, #BC62BD)" stopOpacity=".94" />
              <stop offset="38%" stopColor="var(--edge-color-c, #8969D2)" stopOpacity=".48" />
              <stop offset="100%" stopColor="var(--edge-color-c, #8969D2)" stopOpacity="0" />
            </radialGradient>
            <filter id={`${uid}-bloom`} x="-5%" y="-5%" width="110%" height="110%">
              <feGaussianBlur stdDeviation={Math.max(0.1, bloom / 2.6)} />
            </filter>
          </defs>
          <g mask={`url(#${uid}-mask)`} style={{ opacity: 'calc(var(--edge-intensity, .75) * 0.65)' }}>
            <g opacity=".24" filter={`url(#${uid}-bloom)`}>
              <path d={shape.d} fill={`url(#${uid}-tone)`} />
            </g>
            <g className="film-perimeter-core">
              <path d={shape.d} fill={`url(#${uid}-tone)`} />
              <g clipPath={`url(#${uid}-clip)`}>
                <g className="film-perimeter-light" data-light="a"
                  style={{ transform: `translate(${lights.a.x}px, ${lights.a.y}px)` }}>
                  <circle r={radius} fill={`url(#${uid}-light-a)`} />
                </g>
                <g className="film-perimeter-light" data-light="b"
                  style={{ transform: `translate(${lights.b.x}px, ${lights.b.y}px)` }}>
                  <circle r={radius} fill={`url(#${uid}-light-b)`} />
                </g>
              </g>
            </g>
          </g>
        </svg>
      ) : null}
    </div>
  );
}
