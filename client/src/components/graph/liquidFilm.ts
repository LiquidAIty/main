/**
 * Entity: Application Shell
 * Relationship: Applies the shared Lunar Bioluminescence appearance contract and derives validated atmosphere, film and material tokens for the mounted workspace.
 * Entity: Projects
 * Relationship: Resolves validated per-Project browser preferences against owner-listed Project IDs.
 */
import type { CSSProperties } from 'react';
import { AGENT_CONTROL_COLORS, CALM_STATE_COLORS, SOLARPUNK_PALETTE } from './graphVisualTokens';
import { OBSERVED_CANDLE_COLORS } from '../../features/trading/ChartIndicators';
import {
  BASE_CHARCOAL, CANVAS_BASE, LUNAR_HARMONIES, MATERIAL_DEFAULTS, PERMANENT_COLORS, WHEEL_ANCHORS, WHEEL_SECTIONS,
  daylightAtmosphereScale, deriveOpticalTokens, dominantHarmony, gradientBlendAt, gridOpacityAt,
  interpolateOKLab, normalizePhase, opposingHarmony, paperOpacityAt,
  nearestWheelSection, sampleWheelSection, wheelSectionCenter,
  type HarmonySample, type MoonObservation, type WheelSectionSample,
} from './lunarBioluminescence';

export * from './lunarBioluminescence';

export type Film = {
  transmission: number;
  density: number;
  blur: number;
  reflection: number;
  reduced: boolean;
  optical: boolean;
  atmosphereIntensity: number;
  frostIntensity: number;
  perimeterBrightness: number;
  opticalBrightness: number;
  paletteMode: 'lunar' | 'single' | 'paired' | 'trio';
  paperTint: string | null;
  verticalGrid: string | null;
  horizontalGrid: string | null;
  glassCoating: string | null;
  glassSmoke: string | null;
  edgeA: string | null;
  edgeB: string | null;
  edgeC: string | null;
  pullTab: string | null;
  edgeWidth: number;
  edgeBloom: number;
};

export const defaultFilm: Film = {
  transmission: 70, density: 10, blur: 8, reflection: 55, reduced: false,
  optical: false, atmosphereIntensity: 100, frostIntensity: 100, perimeterBrightness: 100, opticalBrightness: 100,
  paletteMode: 'lunar', paperTint: null, verticalGrid: null, horizontalGrid: null, glassCoating: null, glassSmoke: null,
  edgeA: null, edgeB: null, edgeC: null, pullTab: null, edgeWidth: 3, edgeBloom: 12,
};

export type ThemeMode = 'locked' | 'lunar';
export type Theme = { mode: ThemeMode; position: number };

export const defaultTheme: Theme = { mode: 'lunar', position: 0 };
export const SIGNATURE_PRESET = Object.freeze({ name: 'LiquidAIty Signature', film: defaultFilm, theme: defaultTheme });

/** The 29 selectable visual sections. The nine anchors remain evenly spaced behind them. */
export const BUTTERFLY_WHEEL = Object.freeze(
  Array.from({ length: WHEEL_SECTIONS }, (_, section) => sampleWheelSection(section)),
) as readonly WheelSectionSample[];

export { LUNAR_HARMONIES, MATERIAL_DEFAULTS, PERMANENT_COLORS, WHEEL_ANCHORS, WHEEL_SECTIONS };
export type { HarmonySample, MoonObservation, WheelSectionSample };

export const MATERIAL_CATEGORIES = Object.freeze({
  canvas: Object.freeze({ label: 'Canvas and graph paper', thickness: 0.7 }),
  chat: Object.freeze({ label: 'Chat', thickness: 1.35 }),
  navigation: Object.freeze({ label: 'Navigation rail', thickness: 0.85 }),
  inspector: Object.freeze({ label: 'Inspectors', thickness: 1 }),
  card: Object.freeze({ label: 'Agent and workspace cards', thickness: 0.85 }),
  edge: Object.freeze({ label: 'Existing edges and dividers', thickness: 0.35 }),
});
export type MaterialCategory = keyof typeof MATERIAL_CATEGORIES;

const TYPOGRAPHY = Object.freeze({
  sans: '"Public Sans", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
  mono: '"Cascadia Code", Consolas, "SFMono-Regular", Menlo, monospace',
});
const SPACING = Object.freeze({ unit: 4, control: 8, panel: 12, section: 16 });
const EDGE_STYLES = Object.freeze({ hairline: 1, divider: 10, radiusPanel: 14, gradientAngle: 135 });
const SURFACE_STYLES = Object.freeze({ base: '#0b0e12', raised: '#11161d', panel: '#131a20', radiusPanel: 14 });

export const APPEARANCE_TOKENS = Object.freeze({
  atmosphere: Object.freeze({ default: defaultTheme, wheel: BUTTERFLY_WHEEL, harmonies: LUNAR_HARMONIES, sections: WHEEL_SECTIONS }),
  material: Object.freeze({ default: defaultFilm, categories: MATERIAL_CATEGORIES }),
  semantic: Object.freeze({
    permanent: PERMANENT_COLORS,
    graph: SOLARPUNK_PALETTE,
    graphControls: AGENT_CONTROL_COLORS,
    agentState: CALM_STATE_COLORS,
    tradingObserved: OBSERVED_CANDLE_COLORS,
  }),
  typography: TYPOGRAPHY,
  spacing: SPACING,
  edges: EDGE_STYLES,
  surfaces: SURFACE_STYLES,
} as const);

const HEX = /^#[\da-f]{6}$/i;
const channels = (hex: string) => [1, 3, 5].map(offset => parseInt(hex.slice(offset, offset + 2), 16));
const rgb = (values: number[]) => values.map(Math.round).join(' ');
const rgba = (hex: string, alpha: number) => `rgb(${rgb(channels(hex))} / ${Math.max(0, Math.min(1, alpha)).toFixed(3)})`;

export function validTheme(value: unknown, defaults = defaultTheme): Theme {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  if (v.mode === 'locked' || v.mode === 'lunar') {
    return {
      mode: v.mode,
      position: typeof v.position === 'number' && Number.isFinite(v.position)
        ? v.position >= 0 && v.position < 1 ? v.position : normalizePhase(v.position) : defaults.position,
    };
  }
  // Migrate the previous pair/anchor/clockwork preference into the 29-section wheel.
  const legacy = v.dominant ?? v.primary;
  if (typeof legacy === 'string' && HEX.test(legacy)) {
    const section = nearestWheelSection(legacy);
    return { mode: v.clockwork === true ? 'lunar' : 'locked', position: wheelSectionCenter(section) };
  }
  return { ...defaults };
}

// Kept on the existing key so a Project's browser preference survives the
// consolidation; validTheme migrates its former pair and clockwork choice.
export function themePreferenceKey(projectId: string) {
  return projectId ? 'workspace.theme.v1.' + encodeURIComponent(projectId) : '';
}

export function readTheme(key: string): Theme | null {
  if (key) {
    try {
      const raw = localStorage.getItem(key);
      if (raw) return validTheme(JSON.parse(raw));
    } catch { /* Unavailable storage falls back to the palette defaults. */ }
  }
  return null;
}

export function themePosition(theme: Theme, observation?: MoonObservation | null): number {
  if (theme.mode === 'lunar' && observation) return normalizePhase(observation.phase);
  return theme.position >= 0 && theme.position < 1 ? theme.position : normalizePhase(theme.position);
}

/** The displayed position: the actual lunar coordinate in Lunar mode, otherwise the stored wheel position. */
export function resolvedTheme(theme: Theme, observation?: MoonObservation | null): Theme {
  return { ...theme, position: themePosition(theme, observation) };
}

export function validFilm(value: unknown, defaults = defaultFilm): Film {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  const number = (key: 'transmission' | 'density' | 'blur' | 'reflection', min: number, max: number) => {
    const n = v[key];
    return typeof n === 'number' && Number.isFinite(n) ? Math.min(max, Math.max(min, Math.round(n))) : defaults[key];
  };
  const percentage = (key: 'atmosphereIntensity' | 'frostIntensity' | 'perimeterBrightness' | 'opticalBrightness') => {
    const n = v[key];
    return typeof n === 'number' && Number.isFinite(n) ? Math.min(100, Math.max(0, Math.round(n))) : defaults[key];
  };
  const colour = (key: 'paperTint' | 'verticalGrid' | 'horizontalGrid' | 'glassCoating' | 'glassSmoke' | 'edgeA' | 'edgeB' | 'edgeC' | 'pullTab') => {
    const value = v[key];
    return typeof value === 'string' && HEX.test(value) ? value.toLowerCase() : defaults[key];
  };
  return {
    transmission: number('transmission', 30, 90),
    density: number('density', 0, 40),
    blur: number('blur', 0, 8),
    reflection: number('reflection', 0, 100),
    reduced: typeof v.reduced === 'boolean' ? v.reduced : defaults.reduced,
    optical: typeof v.optical === 'boolean' ? v.optical
      : typeof v.glasses === 'boolean' ? v.glasses : defaults.optical,
    atmosphereIntensity: percentage('atmosphereIntensity'),
    frostIntensity: percentage('frostIntensity'),
    perimeterBrightness: percentage('perimeterBrightness'),
    opticalBrightness: percentage('opticalBrightness'),
    paletteMode: v.paletteMode === 'single' || v.paletteMode === 'paired' || v.paletteMode === 'trio'
      || v.paletteMode === 'lunar' ? v.paletteMode : defaults.paletteMode,
    paperTint: colour('paperTint'), verticalGrid: colour('verticalGrid'), horizontalGrid: colour('horizontalGrid'),
    glassCoating: colour('glassCoating'), glassSmoke: colour('glassSmoke'), edgeA: colour('edgeA'), edgeB: colour('edgeB'), edgeC: colour('edgeC'),
    pullTab: colour('pullTab'),
    edgeWidth: typeof v.edgeWidth === 'number' && Number.isFinite(v.edgeWidth)
      ? Math.min(6, Math.max(1, v.edgeWidth)) : defaults.edgeWidth,
    edgeBloom: typeof v.edgeBloom === 'number' && Number.isFinite(v.edgeBloom)
      ? Math.min(24, Math.max(0, v.edgeBloom)) : defaults.edgeBloom,
  };
}

// Each ID comes from the authenticated owner's projects list. Never hydrate
// another customer's global preference or trust an arbitrary URL parameter.
export function filmPreferenceKey(projectId: string) {
  return projectId ? 'workspace.finish.v2.' + encodeURIComponent(projectId) : '';
}

export function readFilm(key: string): Film | null {
  if (key) {
    try {
      const raw = localStorage.getItem(key);
      if (raw) return validFilm(JSON.parse(raw), defaultFilm);
    } catch { /* Unavailable storage falls back to the template. */ }
  }
  return null;
}

export async function templateFilm(projectId: string, data: DOMStringMap): Promise<Film> {
  // Joomla may still carry the previous film preset names. Only its optical
  // values are editable material properties now; colour comes from lunar state.
  const site = validFilm({
    transmission: data.filmTransmission ? Number(data.filmTransmission) : undefined,
  }, defaultFilm);
  if (!projectId || !data.projectFilms || !globalThis.crypto?.subtle) return site;
  try {
    const bytes = new TextEncoder().encode(projectId);
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const name = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
    return validFilm(JSON.parse(data.projectFilms)?.[name], site);
  } catch { return site; }
}

function observationValues(observation?: MoonObservation | null) {
  return { daylight: observation?.daylight ?? 1, illumination: observation?.illumination ?? 0.5,
    dayProgress: observation?.dayProgress ?? 0.25 };
}

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

export function appearancePalette(sample: HarmonySample, film: Film) {
  const lunar = {
    paper: sample.atmosphere, vertical: sample.vertical, horizontal: sample.horizontal, glass: sample.film,
    edgeA: sample.illumination, edgeB: sample.perimeterB, edgeC: sample.perimeterC,
  };
  let base = lunar;
  if (film.paletteMode === 'paired' || film.paletteMode === 'trio') {
    const a = film.paperTint ?? lunar.paper;
    const b = film.glassCoating ?? lunar.glass;
    const c = film.edgeA ?? lunar.edgeA;
    base = film.paletteMode === 'trio'
      ? { paper: a, vertical: interpolateOKLab(a, lunar.vertical, 0.25), horizontal: interpolateOKLab(b, lunar.horizontal, 0.25),
          glass: b, edgeA: c, edgeB: interpolateOKLab(c, lunar.edgeB, 0.25), edgeC: interpolateOKLab(a, b, 0.50) }
      : { paper: a, vertical: interpolateOKLab(a, lunar.vertical, 0.35), horizontal: interpolateOKLab(b, lunar.horizontal, 0.35),
          glass: b, edgeA: interpolateOKLab(a, lunar.edgeA, 0.30), edgeB: interpolateOKLab(b, lunar.edgeB, 0.30),
          edgeC: interpolateOKLab(interpolateOKLab(a, b, 0.50), lunar.edgeC, 0.30) };
  } else if (film.paletteMode === 'single') {
    const a = film.paperTint ?? lunar.paper;
    base = {
      paper: a, vertical: interpolateOKLab(a, lunar.vertical, 0.35), horizontal: interpolateOKLab(a, lunar.horizontal, 0.35),
      glass: interpolateOKLab(a, lunar.glass, 0.40), edgeA: a,
      edgeB: interpolateOKLab(a, lunar.edgeB, 0.35), edgeC: interpolateOKLab(a, lunar.edgeC, 0.35),
    };
  }
  return {
    paper: film.paperTint ?? base.paper,
    vertical: film.verticalGrid ?? base.vertical,
    horizontal: film.horizontalGrid ?? base.horizontal,
    glass: film.glassCoating ?? base.glass,
    edgeA: film.edgeA ?? base.edgeA,
    edgeB: film.edgeB ?? base.edgeB,
    edgeC: film.edgeC ?? base.edgeC,
    pullTab: film.pullTab ?? base.edgeA,
  };
}

function spatialMask(opacityAt: (x: number) => number) {
  const maximum = opacityAt(1);
  return `linear-gradient(to right, ${Array.from({ length: 17 }, (_, index) => {
    const x = index / 16;
    return `rgba(0,0,0,${(opacityAt(x) / maximum).toFixed(3)}) ${(x * 100).toFixed(1)}%`;
  }).join(', ')}`;
}

function waveMask(shareAt: (x: number) => number) {
  const maximum = gridOpacityAt(1);
  return `linear-gradient(to right, ${Array.from({ length: 17 }, (_, index) => {
    const x = index / 16;
    const share = clamp01(shareAt(x));
    return `rgba(0,0,0,${(gridOpacityAt(x) / maximum * share).toFixed(3)}) ${(x * 100).toFixed(1)}%`;
  }).join(', ')}`;
}

const PAPER_FADE = spatialMask(paperOpacityAt);
const GRID_FADE = spatialMask(gridOpacityAt);

/** Opaque atmospheric, material, edge and clock perimeter tokens. */
export function themeTokens(
  theme: Theme,
  observation?: MoonObservation | null,
  film: Film = defaultFilm,
): CSSProperties {
  const position = normalizePhase(theme.position);
  const { daylight, illumination, dayProgress } = observationValues(observation);
  const sample = dominantHarmony(position, daylight);
  const palette = appearancePalette(sample, film);
  const pair = opposingHarmony(position);
  const primary = appearancePalette(pair.primary, film);
  const secondary = appearancePalette(pair.secondary, film);
  const optics = deriveOpticalTokens(position, daylight, illumination);
  const moonPresence = 0.85 + 0.15 * clamp01(illumination);
  const atmosphereScale = daylightAtmosphereScale(daylight) * moonPresence * (film.atmosphereIntensity / 100);
  const neutralLineAlpha = clamp01(0.18 + optics.illuminationOpacity * 0.28);
  const neutralStrongAlpha = clamp01(0.34 + optics.illuminationOpacity * 0.35);
  const opticalBoost = film.optical ? film.opticalBrightness / 100 : 1;
  const perimeterIntensity = clamp01((film.perimeterBrightness / 100) * daylightAtmosphereScale(daylight) * moonPresence * opticalBoost);
  const paperStrength = clamp01(paperOpacityAt(1) * atmosphereScale);
  const gridStrength = clamp01(gridOpacityAt(1) * atmosphereScale);
  const inspectorCoating = clamp01(0.08 + 0.04 * optics.lunarIllumination);
  const wave = (x: number) => gradientBlendAt(x, dayProgress, position, daylight);
  const wavePrimaryMask = waveMask(x => 1 - wave(x));
  const waveSecondaryMask = waveMask(wave);
  const edgeMix = wave(1);
  const edgeA = interpolateOKLab(primary.edgeA, secondary.edgeA, edgeMix);
  const edgeB = interpolateOKLab(primary.edgeB, secondary.edgeB, edgeMix);
  const edgeC = interpolateOKLab(primary.edgeC, secondary.edgeC, edgeMix);
  const edgePullTab = interpolateOKLab(primary.pullTab, secondary.pullTab, edgeMix);
  const paperGradient = `linear-gradient(to right, ${Array.from({ length: 17 }, (_, index) => {
    const x = index / 16;
    return `${rgba(interpolateOKLab(primary.paper, secondary.paper, wave(x)), clamp01(paperOpacityAt(x) * atmosphereScale))} ${(x * 100).toFixed(1)}%`;
  }).join(', ')})`;
  return {
    '--app-atmosphere': palette.paper,
    '--app-film': palette.glass,
    '--app-illumination-color': palette.edgeA,
    '--app-b-rgb': rgb(channels(palette.glass)),
    '--app-c-rgb': rgb(channels(palette.edgeA)),
    '--paper-base': CANVAS_BASE,
    '--paper-tint': palette.paper,
    '--paper-tint-strength': paperStrength.toFixed(3),
    '--app-paper-gradient': paperGradient,
    '--grid-vertical-color': palette.vertical,
    '--grid-horizontal-color': palette.horizontal,
    '--grid-major-vertical': interpolateOKLab(palette.vertical, '#ffffff', 0.08),
    '--grid-major-horizontal': interpolateOKLab(palette.horizontal, '#ffffff', 0.08),
    '--grid-vertical-primary': primary.vertical,
    '--grid-vertical-secondary': secondary.vertical,
    '--grid-horizontal-primary': primary.horizontal,
    '--grid-horizontal-secondary': secondary.horizontal,
    '--grid-major-vertical-primary': primary.vertical,
    '--grid-major-vertical-secondary': secondary.vertical,
    '--grid-major-horizontal-primary': primary.horizontal,
    '--grid-major-horizontal-secondary': secondary.horizontal,
    '--app-grid-vertical-primary-mask': wavePrimaryMask,
    '--app-grid-vertical-secondary-mask': waveSecondaryMask,
    '--app-grid-horizontal-primary-mask': waveSecondaryMask,
    '--app-grid-horizontal-secondary-mask': wavePrimaryMask,
    '--grid-vertical-opacity': gridStrength.toFixed(3),
    '--grid-horizontal-opacity': gridStrength.toFixed(3),
    '--grid-major-vertical-opacity': gridStrength.toFixed(3),
    '--grid-major-horizontal-opacity': gridStrength.toFixed(3),
    '--grid-strength': gridStrength.toFixed(3),
    '--app-paper-fade': PAPER_FADE,
    '--app-grid-fade': GRID_FADE,
    '--edge-color-a': edgeA,
    '--edge-color-b': edgeB,
    '--edge-color-c': edgeC,
    '--edge-width': film.edgeWidth.toFixed(2),
    '--edge-intensity': perimeterIntensity.toFixed(3),
    '--edge-bloom': film.edgeBloom.toFixed(1),
    '--app-grip-color': interpolateOKLab(edgePullTab, '#ffffff', 0.24),
    '--app-buffer-color': rgba(edgeB, clamp01(0.24 * atmosphereScale)),
    '--app-surface-base': film.optical ? 'transparent' : BASE_CHARCOAL,
    '--app-surface-raised': film.optical ? 'rgba(23, 23, 31, 0.10)' : SURFACE_STYLES.raised,
    '--app-surface-panel': film.optical ? 'rgba(23, 23, 31, 0.16)' : SURFACE_STYLES.panel,
    '--app-graph-paper': film.optical ? 'transparent' : CANVAS_BASE,
    '--app-edge': rgba(PERMANENT_COLORS.silverGray, neutralLineAlpha),
    '--app-line': rgba(PERMANENT_COLORS.silverGray, neutralLineAlpha),
    '--app-line-strong': rgba(PERMANENT_COLORS.silverGray, neutralStrongAlpha),
    '--app-edge-gradient': `linear-gradient(${EDGE_STYLES.gradientAngle}deg, ${rgba(PERMANENT_COLORS.silverGray, neutralStrongAlpha)}, transparent 70%)`,
    '--app-workspace-background': film.optical ? 'none' : CANVAS_BASE,
    '--app-paper-wash': 'none',
    '--app-illumination': rgba(edgeA, clamp01(0.22 + optics.illuminationOpacity * 1.45 * opticalBoost)),
    '--app-illumination-soft': rgba(edgeB, clamp01(0.06 + optics.illuminationOpacity * 0.28)),
    '--app-perimeter-opacity': perimeterIntensity.toFixed(3),
    '--app-perimeter-pull': edgePullTab,
    '--app-optical-brightness': opticalBoost.toFixed(2),
    '--app-film-tint-strength': optics.filmTintStrength.toFixed(3),
    '--app-reflection-strength': optics.reflectionStrength.toFixed(3),
    '--app-dusk-strength': optics.night.toFixed(3),
    '--app-lunar-illumination': illumination.toFixed(3),
    '--app-inspector-coating': inspectorCoating.toFixed(3),
  } as CSSProperties;
}

function graphTokens(sample: HarmonySample, film: Film, reflection: number): Record<string, string> {
  const coating = (strength: number) => rgba(appearancePalette(sample, film).glass, strength * reflection * (film.optical ? 1.12 : 1));
  return {
    '--film-graph-fill': 'transparent',
    '--film-graph-softness': '0px',
    '--film-graph-glint': coating(0.065),
  };
}

export function filmGraphTokens(film: Film, theme: Theme = defaultTheme, observation?: MoonObservation | null): CSSProperties {
  const { daylight, illumination } = observationValues(observation);
  const optics = deriveOpticalTokens(theme.position, daylight, illumination);
  return graphTokens(dominantHarmony(theme.position, daylight), film, film.reflection / 100 * (optics.reflectionStrength / 0.22)) as CSSProperties;
}

export function filmTokens(
  film: Film,
  theme: Theme = defaultTheme,
  observation?: MoonObservation | null,
  overrides: Partial<Record<MaterialCategory, number>> = {},
): CSSProperties {
  const position = normalizePhase(theme.position);
  const { daylight, illumination } = observationValues(observation);
  const sample = dominantHarmony(position, daylight);
  const palette = appearancePalette(sample, film);
  const optics = deriveOpticalTokens(position, daylight, illumination);
  const brightness = film.optical ? film.opticalBrightness / 100 : 1;
  const reflection = clamp01((film.reflection / 100) * (optics.reflectionStrength / 0.22) * (film.optical ? 1.08 * brightness : 1));
  const variables: Record<string, string> = {
    '--film-highlight': rgba(palette.edgeA, clamp01(0.32 + reflection * 0.45)),
    '--film-reflection': rgba(palette.edgeC, clamp01(0.10 + reflection * 0.20)),
    '--film-edge': rgba(palette.edgeC, clamp01(0.40 + reflection * 0.30)),
    '--film-edge-shift': '1px',
    '--film-settle': 'cubic-bezier(.2,.68,.18,1)',
    '--film-grip': rgba(palette.pullTab, 0.78),
  };
  const smokedOpacity = clamp01(0.82 + (70 - film.transmission) * 0.01 + (film.density - 10) * 0.005);
  const smokedColor = film.glassSmoke ?? '#0e0e12';
  const smoke = (opacity: number) => `linear-gradient(154deg, ${rgba(smokedColor, opacity)}, ${rgba(smokedColor, opacity * 0.94)} 55%, ${rgba(smokedColor, opacity * 0.88)})`;
  const coatingAlpha = clamp01(0.08 + 0.04 * optics.lunarIllumination);
  const coatingLayer = `linear-gradient(154deg, ${rgba(palette.glass, coatingAlpha)}, ${rgba(palette.glass, coatingAlpha * 0.72)} 58%, ${rgba(palette.glass, coatingAlpha * 0.42)})`;
  variables['--film-divider-fill'] = `linear-gradient(180deg, ${rgba(smokedColor, 0.80)}, ${rgba(smokedColor, 0.76)}), ${coatingLayer}`;
  variables['--film-tool-fill'] = `${smoke(0.78)}, ${coatingLayer}, linear-gradient(135deg, ${rgba(palette.edgeA, 0.22)}, transparent 42%, ${rgba(palette.edgeB, 0.16)})`;
  for (const category of Object.keys(MATERIAL_CATEGORIES) as MaterialCategory[]) {
    const thickness = overrides[category] ?? MATERIAL_CATEGORIES[category].thickness;
    const transmitted = film.transmission / 100 * 10 ** (-film.density * thickness / 100);
    const rawAlpha = 1 - transmitted;
    const smoked = !film.optical && (category === 'chat' || category === 'inspector');
    const alphaNumber = smoked ? (category === 'inspector' ? smokedOpacity * 0.48 : smokedOpacity)
      : rawAlpha * (film.optical ? (category === 'inspector' ? 0.24 : 0.20) : 0.16);
    const fill = (opacity: number) => rgba(smokedColor, Math.min(1, opacity));
    variables['--film-' + category + '-fill'] = smoked
      ? (category === 'inspector' ? `${coatingLayer}, ${smoke(alphaNumber)}` : smoke(alphaNumber))
      : `linear-gradient(154deg, ${fill(alphaNumber)}, ${fill(alphaNumber * 0.55)} 55%, ${fill(alphaNumber * 0.30)})`;
    variables['--film-' + category + '-filter'] = category === 'inspector' || film.optical || film.reduced
      ? 'saturate(112%)'
      : `blur(${(film.blur * (category === 'chat' ? MATERIAL_CATEGORIES.inspector.thickness : thickness)).toFixed(2)}px) saturate(112%)`;
    variables['--film-' + category + '-thickness'] = thickness + 'px';
  }
  return { ...variables, ...graphTokens(sample, film, reflection) } as CSSProperties;
}
