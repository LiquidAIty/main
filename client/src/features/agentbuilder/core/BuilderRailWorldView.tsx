/**
 * Entity: Agent Builder
 * Relationship: Renders the rail's daylight Earth, lunar night face, and scheduled eclipse shadow for the browser's reference location.
 */

import { useEffect, useRef } from 'react';
import earthTextureUrl from './assets/mooncycler/earth-blue-marble.jpg?url';
import moonTextureUrl from './assets/mooncycler/moon-nearside.png?url';
import {
  worldcyclerEclipses,
  worldcyclerFrameAt,
  worldcyclerReference,
  worldViewMoonPhase,
  watDate,
  type WorldcyclerFrame,
  type WorldcyclerReference,
} from './WorldcyclerTiming';
import { daylightBlend, illuminationFromPhase, type MoonObservation } from '../../../components/graph/lunarBioluminescence';

const GLOBE_PIXELS = 112;
const GLOBE_RADIUS = GLOBE_PIXELS / 2 - .4;
const RADIANS = Math.PI / 180;
const CLOCK_CHECK_MS = 120_000;
const DAY_MS = 86_400_000;
const BLACKOUT = [3, 6, 9];
const AQUA = [0x57, 0xc2, 0xcd];
const GREEN = [0x99, 0xd6, 0xb3];
const AMBER = [0xf1, 0xb4, 0x4d];
const clamp = (value: number) => Math.max(0, Math.min(1, value));
const mix = (a: number, b: number, ratio: number) => a + (b - a) * ratio;

function smooth(start: number, end: number, value: number): number {
  const ratio = clamp((value - start) / (end - start));
  return ratio * ratio * (3 - 2 * ratio);
}

type SurfacePoint = {
  x: number;
  y: number;
  alpha: number;
  earth: number[];
  moon: number[];
};

function crescentMask(x: number, halfWidth: number, cutoff: number, waxing: boolean): number {
  if (cutoff === 1) return 0;
  if (cutoff === -1) return 1;
  return smooth(-.017, .017, (waxing ? x : -x) - cutoff * halfWidth);
}

function eclipseShadow(x: number, y: number, eclipse?: WorldcyclerFrame['eclipse']): number {
  if (!eclipse || eclipse.progress === 0 || eclipse.progress === 1) return 0;
  const cover = 1 - Math.abs(2 * eclipse.progress - 1);
  const direction = eclipse.sunrise ? -1 : 1;
  const side = eclipse.progress < .5 ? 1 : -1;
  const center = 2.23 * (1 - cover) * direction * side;
  const distance = Math.hypot(x - center, y - center * .14);
  return 1 - smooth(1.08, 1.18, distance);
}

/** Daylight keeps Earth readable. The night face uses the actual lunar terminator. */
export function worldcyclerLight(
  x: number,
  y: number,
  frame: Pick<WorldcyclerFrame, 'phase01' | 'day' | 'eclipse'>,
  shadow = eclipseShadow(x, y, frame.eclipse),
): number {
  const lunarCutoff = Math.cos(frame.phase01 * 2 * Math.PI);
  // The daytime crescent covers at most a quarter of Earth and vanishes at New and Full Moon.
  const cutoff = frame.day ? (1 + lunarCutoff * lunarCutoff) / 2 : lunarCutoff;
  const lit = crescentMask(x, Math.sqrt(Math.max(0, 1 - y * y)), cutoff, frame.phase01 <= .5);
  return (frame.day ? 1 - lit : lit) * (1 - shadow);
}

/** Dim Earth-reflected light reveals the lunar surface without changing the terminator. */
export function worldcyclerSurfaceLight(
  x: number,
  y: number,
  frame: Pick<WorldcyclerFrame, 'phase01' | 'day' | 'eclipse'>,
  shadow = eclipseShadow(x, y, frame.eclipse),
): number {
  const sunlight = worldcyclerLight(x, y, frame, shadow);
  if (frame.day) return sunlight;
  const illumination = .5 * (1 - Math.cos(frame.phase01 * 2 * Math.PI));
  const earthshine = .16 * (1 - illumination) * (1 - shadow);
  return Math.max(sunlight, earthshine);
}

function readTexture(url: string): Promise<ImageData> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => {
      const source = document.createElement('canvas');
      source.width = image.naturalWidth;
      source.height = image.naturalHeight;
      const context = source.getContext('2d', { willReadFrequently: true });
      if (!context) {
        reject(new Error('Worldcycler texture canvas is unavailable'));
        return;
      }
      try {
        context.drawImage(image, 0, 0);
        resolve(context.getImageData(0, 0, source.width, source.height));
      } catch (error) {
        reject(error);
      }
    };
    image.onerror = reject;
    image.src = url;
  });
}

function texturePixel(texture: ImageData, u: number, v: number): Uint8ClampedArray {
  const x = Math.min(texture.width - 1, Math.floor(clamp(u) * texture.width));
  const y = Math.min(texture.height - 1, Math.floor(clamp(v) * texture.height));
  const offset = (y * texture.width + x) * 4;
  return texture.data.subarray(offset, offset + 4);
}

function projectSurfaces(
  earthMap: ImageData, moonMap: ImageData, reference?: WorldcyclerReference,
): Array<SurfacePoint | undefined> {
  const latitude = (reference?.latitude ?? 0) * RADIANS;
  const longitude = (reference?.longitude ?? 0) * RADIANS;
  const sinLatitude = Math.sin(latitude);
  const cosLatitude = Math.cos(latitude);
  const points = new Array<SurfacePoint | undefined>(GLOBE_PIXELS * GLOBE_PIXELS);
  // Inverse orthographic projection centered on the browser time-zone reference.
  for (let row = 0; row < GLOBE_PIXELS; row++) {
    const y = (GLOBE_PIXELS / 2 - row - .5) / GLOBE_RADIUS;
    for (let column = 0; column < GLOBE_PIXELS; column++) {
      const x = (column + .5 - GLOBE_PIXELS / 2) / GLOBE_RADIUS;
      const squared = x * x + y * y;
      if (squared >= 1) continue;
      const z = Math.sqrt(1 - squared);
      let earth = BLACKOUT;
      if (reference) {
        const mapLatitude = Math.asin(Math.max(-1, Math.min(1, y * cosLatitude + z * sinLatitude)));
        const mapLongitude = longitude + Math.atan2(x, z * cosLatitude - y * sinLatitude);
        const u = ((mapLongitude / (2 * Math.PI) + .5) % 1 + 1) % 1;
        const [red, green, blue] = texturePixel(earthMap, u, .5 - mapLatitude / Math.PI);
        const land = clamp((red + green - 1.23 * blue) / 55);
        const light = .61 + .25 * z + .12 * y - .12 * x;
        const rim = (1 - z) ** 3;
        const ocean = [20 + 27 * z + 19 * rim, 99 + 40 * z + 58 * rim, 148 + 30 * z + 49 * rim];
        const continents = [115 + .36 * red, 164 + .32 * green, 109 + .26 * blue];
        earth = ocean.map((channel, index) =>
          mix(mix(channel, AQUA[index], .24), mix(continents[index], GREEN[index], .24), land) * light);
      }
      const [moonRed, moonGreen, moonBlue, moonAlpha] = texturePixel(moonMap, (x + 1) / 2, (1 - y) / 2);
      const moon = moonAlpha > 32
        ? [moonRed, moonGreen, moonBlue].map((channel, index) => mix(channel, AMBER[index], .10))
        : [171, 135, 92];
      points[row * GLOBE_PIXELS + column] = {
        x, y, alpha: 255 * clamp((1 - Math.sqrt(squared)) * GLOBE_RADIUS),
        earth, moon,
      };
    }
  }
  return points;
}

function paintWorldcycler(
  context: CanvasRenderingContext2D,
  pixels: ImageData,
  points: Array<SurfacePoint | undefined>,
  frame: WorldcyclerFrame,
): void {
  const twilightColor = frame.eclipse?.sunrise ? AQUA : AMBER;
  for (let index = 0; index < points.length; index++) {
    const point = points[index];
    if (!point) continue;
    const shadow = eclipseShadow(point.x, point.y, frame.eclipse);
    const visible = worldcyclerSurfaceLight(point.x, point.y, frame, shadow);
    // The light only traces the moving edge. Full coverage still hides the face swap.
    const twilight = .76 * shadow * (1 - shadow);
    const surface = frame.day ? point.earth : point.moon;
    const offset = index * 4;
    for (let channel = 0; channel < 3; channel++) {
      const shaded = mix(BLACKOUT[channel], surface[channel], visible);
      pixels.data[offset + channel] = mix(shaded, twilightColor[channel], twilight);
    }
    pixels.data[offset + 3] = point.alpha;
  }
  context.putImageData(pixels, 0, 0);
}

export function WorldcyclerOrb({ size = 28, onFrame }: {
  size?: number; onFrame?: (observation: MoonObservation) => void;
} = {}) {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    let disposed = false;
    let stop: (() => void) | undefined;
    // Blue Marble and the near-side NASA LRO surface used in the approved study.
    void Promise.all([readTexture(earthTextureUrl), readTexture(moonTextureUrl)]).then(([earth, moon]) => {
      const element = canvas.current;
      if (disposed || !element) return;
      const context = element.getContext('2d');
      if (!context) return;

      let reference = worldcyclerReference();
      let points = projectSurfaces(earth, moon, reference);
      const pixels = context.createImageData(GLOBE_PIXELS, GLOBE_PIXELS);
      const motion = window.matchMedia?.('(prefers-reduced-motion: reduce)');
      let cachedDay = -1;
      let events: ReturnType<typeof worldcyclerEclipses> = [];
      let phaseWithoutLocation = worldViewMoonPhase(new Date());
      let timer = 0;
      let previousKey = '';
      let lastClockMinute = -1;

      const refresh = () => {
        window.clearTimeout(timer);
        if (document.hidden || disposed) return;
        const now = Date.now();
        const currentReference = worldcyclerReference();
        if (reference?.timeZone !== currentReference?.timeZone) {
          reference = currentReference;
          points = projectSurfaces(earth, moon, reference);
          phaseWithoutLocation = worldViewMoonPhase(new Date(now));
          cachedDay = -1;
          previousKey = '';
        }
        const day = Math.floor(now / DAY_MS);
        if (reference && cachedDay !== day) {
          cachedDay = day;
          events = worldcyclerEclipses(now, reference);
        }
        // An offset-only or unknown zone has no geographic reference for a solar transition.
        const frame: WorldcyclerFrame = reference ? worldcyclerFrameAt(now, events, motion?.matches ?? false)
          : { day: false, phase01: phaseWithoutLocation, nextAt: now + CLOCK_CHECK_MS };
        const lunarPhase = worldViewMoonPhase(new Date(now));
        const dateForClock = new Date(now);
        const dayProgress = (dateForClock.getHours() * 3600 + dateForClock.getMinutes() * 60
          + dateForClock.getSeconds() + dateForClock.getMilliseconds() / 1000) / 86400;
        onFrame?.({
          phase: lunarPhase,
          illumination: illuminationFromPhase(lunarPhase),
          daylight: daylightBlend(frame),
          dayProgress,
          now,
          nextAt: Math.min(frame.nextAt, now + CLOCK_CHECK_MS),
        });
        const key = [frame.phase01, frame.day, frame.eclipse?.sunrise, frame.eclipse?.progress].join('|');
        const clockMinute = Math.floor(now / 60_000);
        if (clockMinute !== lastClockMinute) {
          lastClockMinute = clockMinute;
          const date = new Date(now);
          const time = (at: Date) => at.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
          const solar = events.filter(event => new Date(event.at).toDateString() === date.toDateString())
            .map(event => `${event.sunrise ? 'Sunrise' : 'Sunset'} ≈ ${time(new Date(event.at))}`);
          element.title = [`Open WorldView · ${time(date)}`, watDate(date.getFullYear(), date.getMonth() + 1, date.getDate()),
            ...solar, `Moon ${Math.round(50 * (1 - Math.cos(frame.phase01 * 2 * Math.PI)))}% illuminated`].join('\n');
        }
        if (key !== previousKey) {
          paintWorldcycler(context, pixels, points, frame);
          previousKey = key;
          const illumination = Math.round(50 * (1 - Math.cos(frame.phase01 * 2 * Math.PI)));
          element.setAttribute('aria-label', `Moon phase ${illumination}% illuminated (approximate)`);
        }
        // Check the browser clock at the existing cadence. Stable faces are painted only once.
        timer = window.setTimeout(refresh, Math.min(CLOCK_CHECK_MS, Math.max(30, frame.nextAt - now + 10)));
      };

      document.addEventListener('visibilitychange', refresh);
      window.addEventListener('pageshow', refresh);
      window.addEventListener('focus', refresh);
      motion?.addEventListener('change', refresh);
      stop = () => {
        window.clearTimeout(timer);
        document.removeEventListener('visibilitychange', refresh);
        window.removeEventListener('pageshow', refresh);
        window.removeEventListener('focus', refresh);
        motion?.removeEventListener('change', refresh);
      };
      refresh();
    }).catch(() => {
      if (!disposed) canvas.current?.setAttribute('aria-label', 'WorldView');
    });

    return () => {
      disposed = true;
      stop?.();
    };
  }, [onFrame]);

  return <canvas ref={canvas} width={GLOBE_PIXELS} height={GLOBE_PIXELS} role="img"
    aria-label="WorldView" style={{ width: size, height: size, display: 'block' }} />;
}
