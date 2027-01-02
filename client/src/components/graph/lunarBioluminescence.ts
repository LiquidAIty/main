/**
 * Entity: Application Shell
 * Relationship: Defines the pure shared Lunar Bioluminescence palette, optical material and perimeter mathematics used by LiquidAIty and CodeForest.
 */

/** Permanent identity roles. They are never read by the rotating lunar sampler. */
export const PERMANENT_COLORS = Object.freeze({
  seaBlue: '#4fa2ad',
  amberOrange: '#dda77d',
  plantGreen: '#60d995',
  silverGray: '#a7b0ba',
});

export const CANVAS_BASE = '#202025';
export const INITIAL_PALETTE = Object.freeze({
  paperTint: '#5367B8', vertical: '#727FC0', horizontal: '#A65A98', glass: '#74417E',
  edgeA: '#6986DE', edgeB: '#BC62BD', edgeC: '#8969D2',
});

const BASE_HARMONIES = Object.freeze([
  Object.freeze({ name: 'Morpho', atmosphere: '#5367b8', film: '#74417e', illumination: '#6986de' }),
  Object.freeze({ name: 'Ultraviolet', atmosphere: '#392469', film: '#8057ca', illumination: '#c6adfa' }),
  Object.freeze({ name: 'Orchid', atmosphere: '#49306f', film: '#b64bc9', illumination: '#f0b0e3' }),
  Object.freeze({ name: 'Magenta Fire', atmosphere: '#64245c', film: '#d64b98', illumination: '#ffb6a1' }),
  Object.freeze({ name: 'Coral Eclipse', atmosphere: '#532d63', film: '#db716e', illumination: '#f6c0a4' }),
  Object.freeze({ name: 'Solar Opal', atmosphere: '#44417d', film: '#dca384', illumination: '#f9e0b2' }),
  Object.freeze({ name: 'Periwinkle', atmosphere: '#414d91', film: '#8f9de8', illumination: '#e8c6e7' }),
  Object.freeze({ name: 'Electric Indigo', atmosphere: '#302675', film: '#6554dc', illumination: '#b0a2f7' }),
  Object.freeze({ name: 'Sapphire Dream', atmosphere: '#223e75', film: '#497bc4', illumination: '#c2a6e8' }),
] as const);

export const WHEEL_SECTIONS = 29;
export const WHEEL_ANCHORS = BASE_HARMONIES.length;
export const WHEEL_SECTION_DEGREES = 360 / WHEEL_SECTIONS;
export const WHEEL_ANCHOR_DEGREES = 360 / WHEEL_ANCHORS;
export const MEAN_LUNATION_DAYS = 29.53059;
export const BASE_CHARCOAL = '#17171f';

/** Tunable visual constants. The astronomical coordinate P never depends on them. */
export const MATERIAL_DEFAULTS = Object.freeze({
  atmosphere: Object.freeze({ base: 0.18, night: 0.10, illumination: 0.04 }),
  film: Object.freeze({ base: 0.08, night: 0.08, illumination: 0.04 }),
  illumination: Object.freeze({ base: 0.12, night: 0.12, illumination: 0.10 }),
  frost: Object.freeze({ base: 0.015, night: 0.020, illumination: 0.015 }),
  reflection: Object.freeze({ base: 0.12, night: 0.12, illumination: 0.08 }),
});

export type MoonObservation = {
  /** Normalized directed solar-lunar elongation in [0, 1), new moon = 0. */
  phase: number;
  /** Illuminated fraction in [0, 1]. */
  illumination: number;
  /** Normalized daylight blend: day = 1, night = 0. */
  daylight: number;
  /** Fractional progress through the selected local Earth day, midnight = 0. */
  dayProgress: number;
  /** Existing MoonCycler correction time and its next scheduled update. */
  now?: number;
  nextAt?: number;
};

export type HarmonySample = {
  position: number;
  name: string;
  nextName: string;
  anchorIndex: number;
  nextIndex: number;
  mix: number;
  atmosphere: string;
  film: string;
  illumination: string;
  vertical: string;
  horizontal: string;
  perimeterB: string;
  perimeterC: string;
};

export type WheelSectionSample = HarmonySample & { section: number; displaySection: number };

export type DaylightState = {
  day: boolean;
  eclipse?: { progress: number; sunrise: boolean };
};

const mod = (value: number, size: number) => ((value % size) + size) % size;
const clamp01 = (value: number) => Math.max(0, Math.min(1, value));
const transparentHex = /^#[\da-f]{6}$/i;

export function normalizePhase(phase: number): number {
  if (typeof phase !== 'number' || !Number.isFinite(phase)) throw new TypeError('phase must be finite');
  return mod(phase, 1);
}

export function phaseFromElongation(elongationDegrees: number): number {
  if (typeof elongationDegrees !== 'number' || !Number.isFinite(elongationDegrees)) {
    throw new TypeError('elongation must be finite');
  }
  return normalizePhase(elongationDegrees / 360);
}

export function illuminationFromPhase(phase: number): number {
  return (1 - Math.cos(2 * Math.PI * normalizePhase(phase))) / 2;
}

export function lunarDirection(phase: number): 'new' | 'waxing' | 'full' | 'waning' {
  const p = normalizePhase(phase);
  if (p === 0) return 'new';
  if (p === 0.5) return 'full';
  return p < 0.5 ? 'waxing' : 'waning';
}

export function smoothstep(value: number): number {
  const t = clamp01(value);
  return t * t * (3 - 2 * t);
}

/** Horizontal position on the visible canvas: 0 at its left boundary, 1 at the application's right edge. */
export function spatialWeight(x: number): number {
  const t = clamp01(x);
  return t * t * (3 - 2 * t);
}

export const paperOpacityAt = (x: number) => 0.02 + 0.08 * spatialWeight(x);
export const gridOpacityAt = (x: number) => 0.12 + 0.16 * spatialWeight(x);
export const perimeterWidthAt = (x: number, maximum = 3) => maximum * spatialWeight(x);
export const perimeterOpacityAt = (x: number) => 0.65 * spatialWeight(x);
export const perimeterBloomAt = (x: number, maximum = 12) => maximum * spatialWeight(x);
export const daylightAtmosphereScale = (daylight: number) => 0.75 + 0.25 * (1 - clamp01(daylight));

export function daylightBlend(state: DaylightState): number {
  if (!state.eclipse) return state.day ? 1 : 0;
  const progress = smoothstep(state.eclipse.progress);
  return state.eclipse.sunrise ? progress : 1 - progress;
}

function parseHex(hex: string): [number, number, number] {
  if (typeof hex !== 'string' || !transparentHex.test(hex)) throw new TypeError('Expected #rrggbb colour');
  return [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16)) as [number, number, number];
}

const hexChannel = (value: number) => Math.round(clamp01(value) * 255).toString(16).padStart(2, '0');
const toHex = (rgb: readonly number[]) => '#' + rgb.map(hexChannel).join('');

function decodeSrgb(hex: string): [number, number, number] {
  return parseHex(hex).map(channel => channel / 255) as [number, number, number];
}

function linearize(channel: number): number {
  return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
}

function encodeSrgb(channel: number): number {
  const value = clamp01(channel);
  return value <= 0.0031308 ? 12.92 * value : 1.055 * value ** (1 / 2.4) - 0.055;
}

/** sRGB -> linear-light RGB -> OKLab. */
export function hexToOklab(hex: string): [number, number, number] {
  const [r, g, b] = decodeSrgb(hex).map(linearize);
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
  return [
    0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
    1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
    0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
  ];
}

/** OKLab -> linear-light RGB -> gamut-clipped sRGB. */
export function oklabToHex([L, A, B]: readonly [number, number, number]): string {
  const l = (L + 0.3963377774 * A + 0.2158037573 * B) ** 3;
  const m = (L - 0.1055613458 * A - 0.0638541728 * B) ** 3;
  const s = (L - 0.0894841775 * A - 1.291485548 * B) ** 3;
  return toHex([
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ].map(encodeSrgb));
}

/** Perceptually uniform interpolation in OKLab; t is clamped to [0, 1]. */
export function interpolateOKLab(from: string, to: string, mix: number): string {
  if (mix <= 0) return from.toLowerCase();
  if (mix >= 1) return to.toLowerCase();
  const a = hexToOklab(from), b = hexToOklab(to);
  return oklabToHex(a.map((value, index) => value + (b[index] - value) * mix) as [number, number, number]);
}

/** The nine lunar harmony anchors extended with independent paper, glass and optical channels. */
export const LUNAR_HARMONIES = Object.freeze(BASE_HARMONIES.map((anchor, index) => index === 0
  ? Object.freeze({
    ...anchor, vertical: INITIAL_PALETTE.vertical, horizontal: INITIAL_PALETTE.horizontal,
    perimeterB: INITIAL_PALETTE.edgeB, perimeterC: INITIAL_PALETTE.edgeC,
  })
  : Object.freeze({
    ...anchor,
    vertical: interpolateOKLab(anchor.atmosphere, anchor.illumination, 0.55),
    horizontal: interpolateOKLab(anchor.film, anchor.illumination, 0.45),
    perimeterB: interpolateOKLab(anchor.film, anchor.illumination, 0.35),
    perimeterC: interpolateOKLab(anchor.atmosphere, anchor.illumination, 0.50),
  })));

/** One full turn of the nine anchors. Continuous; no snapping at palette boundaries. */
export function sampleHarmony(position: number): HarmonySample {
  const normalized = normalizePhase(position);
  const scaled = normalized * WHEEL_ANCHORS;
  let anchorIndex = Math.floor(scaled) % WHEEL_ANCHORS;
  const nextIndex = (anchorIndex + 1) % WHEEL_ANCHORS;
  let mix = scaled - Math.floor(scaled);
  if (1 - mix < 1e-12) { anchorIndex = nextIndex; mix = 0; }
  const nextAnchor = (anchorIndex + 1) % WHEEL_ANCHORS;
  const a = LUNAR_HARMONIES[anchorIndex], b = LUNAR_HARMONIES[nextAnchor];
  if (mix === 0) {
    return { position: normalized, name: a.name, nextName: b.name, anchorIndex, nextIndex: nextAnchor, mix,
      atmosphere: a.atmosphere, film: a.film, illumination: a.illumination,
      vertical: a.vertical, horizontal: a.horizontal, perimeterB: a.perimeterB, perimeterC: a.perimeterC };
  }
  return {
    position: normalized, name: a.name, nextName: b.name, anchorIndex, nextIndex: nextAnchor, mix,
    atmosphere: interpolateOKLab(a.atmosphere, b.atmosphere, mix),
    film: interpolateOKLab(a.film, b.film, mix),
    illumination: interpolateOKLab(a.illumination, b.illumination, mix),
    vertical: interpolateOKLab(a.vertical, b.vertical, mix),
    horizontal: interpolateOKLab(a.horizontal, b.horizontal, mix),
    perimeterB: interpolateOKLab(a.perimeterB, b.perimeterB, mix),
    perimeterC: interpolateOKLab(a.perimeterC, b.perimeterC, mix),
  };
}

export function wheelSectionAt(position: number): number {
  return Math.min(WHEEL_SECTIONS - 1, Math.floor(normalizePhase(position) * WHEEL_SECTIONS));
}

export function wheelSectionCenter(section: number): number {
  if (!Number.isInteger(section) || section < 0 || section >= WHEEL_SECTIONS) {
    throw new RangeError(`section must be an integer in [0, ${WHEEL_SECTIONS - 1}]`);
  }
  return (section + 0.5) / WHEEL_SECTIONS;
}

export function sampleWheelSection(section: number): WheelSectionSample {
  const position = wheelSectionCenter(section);
  return { ...sampleHarmony(position), section, displaySection: section + 1 };
}

export function nearestWheelSection(hex: string): number {
  const target = hexToOklab(hex);
  let best = 0, bestDistance = Infinity;
  for (let section = 0; section < WHEEL_SECTIONS; section++) {
    const sample = sampleWheelSection(section);
    for (const colour of [sample.atmosphere, sample.film, sample.illumination]) {
      const candidate = hexToOklab(colour);
      const distance = candidate.reduce((sum, value, index) => sum + (value - target[index]) ** 2, 0);
      if (distance < bestDistance) { best = section; bestDistance = distance; }
    }
  }
  return best;
}

function modulation(daylight: number, illumination: number) {
  const D = clamp01(daylight);
  const N = 1 - D;
  const I = clamp01(illumination);
  const at = (m: { base: number; night: number; illumination: number }) => m.base + m.night * N + m.illumination * I;
  return { D, N, I,
    a: at(MATERIAL_DEFAULTS.atmosphere), b: at(MATERIAL_DEFAULTS.film), g: at(MATERIAL_DEFAULTS.illumination),
    f: at(MATERIAL_DEFAULTS.frost), r: at(MATERIAL_DEFAULTS.reflection) };
}

export function deriveAtmosphere(position: number, daylight = 1, illumination = 0) {
  const sample = sampleHarmony(position);
  const strengths = modulation(daylight, illumination);
  return {
    color: interpolateOKLab(BASE_CHARCOAL, sample.atmosphere, strengths.a),
    strength: strengths.a,
    daytime: strengths.D,
    lunarIllumination: strengths.I,
    sample,
  };
}

export function deriveMaterialTokens(position: number, daylight = 1, illumination = 0, materialBase = BASE_CHARCOAL) {
  const sample = sampleHarmony(position);
  const strengths = modulation(daylight, illumination);
  return {
    surface: interpolateOKLab(materialBase, sample.film, strengths.b),
    film: sample.film,
    tintStrength: strengths.b,
    sample,
  };
}

export function deriveOpticalTokens(position: number, daylight = 1, illumination = 0) {
  const sample = sampleHarmony(position);
  const strengths = modulation(daylight, illumination);
  return {
    atmosphereStrength: strengths.a,
    filmTintStrength: strengths.b,
    illuminationOpacity: strengths.g,
    frostOpacity: strengths.f,
    reflectionStrength: strengths.r,
    daylight: strengths.D,
    night: strengths.N,
    lunarIllumination: strengths.I,
    atmosphere: sample.atmosphere,
    film: sample.film,
    illuminationColor: sample.illumination,
    sample,
  };
}

/**
 * Uniform-distance path along a rounded rectangle. Progress is a fraction of the
 * local Earth day: noon is top centre, evening right, midnight bottom, morning left.
 */
export function derivePerimeterState(
  dayProgress: number,
  width: number,
  height: number,
  cornerRadius = 0,
) {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    return { progress: normalizePhase(dayProgress), pathProgress: 0, distance: 0, perimeter: 0, x: width / 2, y: height / 2 };
  }
  const w = width, h = height;
  const r = Math.max(0, Math.min(cornerRadius, w / 2, h / 2));
  const arc = Math.PI * r / 2;
  const horizontal = w - 2 * r;
  const vertical = h - 2 * r;
  const halfTop = w / 2 - r;
  const rawSegments: Array<{ length: number; at: (distance: number) => [number, number] }> = [
    { length: halfTop, at: d => [w / 2 + d, 0] },
    { length: arc, at: d => { const a = -Math.PI / 2 + d / r; return [w - r + r * Math.cos(a), r + r * Math.sin(a)]; } },
    { length: vertical, at: d => [w, r + d] },
    { length: arc, at: d => { const a = d / r; return [w - r + r * Math.cos(a), h - r + r * Math.sin(a)]; } },
    { length: horizontal, at: d => [w - r - d, h] },
    { length: arc, at: d => { const a = Math.PI / 2 + d / r; return [r + r * Math.cos(a), h - r + r * Math.sin(a)]; } },
    { length: vertical, at: d => [0, h - r - d] },
    { length: arc, at: d => { const a = Math.PI + d / r; return [r + r * Math.cos(a), r + r * Math.sin(a)]; } },
    { length: halfTop, at: d => [r + d, 0] },
  ];
  const segments = rawSegments.filter(segment => segment.length > 0);
  const perimeter = segments.reduce((sum, segment) => sum + segment.length, 0);
  const progress = normalizePhase(dayProgress);
  const pathProgress = normalizePhase(progress - 0.5);
  let remaining = pathProgress * perimeter;
  let point: [number, number] = [w / 2, 0];
  for (const segment of segments) {
    if (remaining <= segment.length) { point = segment.at(Math.max(0, remaining)); break; }
    remaining -= segment.length;
  }
  return { progress, pathProgress, distance: pathProgress * perimeter, perimeter, x: point[0], y: point[1] };
}

/** Point on the three-sided optical contour, measured from its upper-left end around the right edge to its lower-left end. */
export function perimeterPointAt(progress: number, width: number, height: number) {
  const w = Math.max(0, width), h = Math.max(0, height);
  const total = 2 * w + h;
  let distance = normalizePhase(progress) * total;
  if (distance <= w) return { x: distance, y: 0, edge: 'top' as const, distance };
  distance -= w;
  if (distance <= h) return { x: w, y: distance, edge: 'right' as const, distance: w + distance };
  distance -= h;
  return { x: w - distance, y: h, edge: 'bottom' as const, distance: w + h + distance };
}

/**
 * Two slow lights start at the upper and lower chat boundary at dawn,
 * approach the right side together at dusk, and return to chat by next dawn.
 */
export function derivePerimeterLights(dayProgress: number, width: number, height: number) {
  const progress = normalizePhase(dayProgress);
  const travel = normalizePhase(progress - 0.25);
  const a = perimeterPointAt(travel, width, height);
  const b = perimeterPointAt(1 - travel, width, height);
  return { progress, travel, a, b };
}
