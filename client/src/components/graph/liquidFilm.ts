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
  BASE_CHARCOAL, LUNAR_HARMONIES, MATERIAL_DEFAULTS, PERMANENT_COLORS, WHEEL_ANCHORS, WHEEL_SECTIONS,
  deriveOpticalTokens, interpolateOKLab, normalizePhase,
  nearestWheelSection, sampleHarmony, sampleWheelSection, wheelSectionCenter,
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
};

export const defaultFilm: Film = {
  transmission: 70, density: 10, blur: 3, reflection: 55, reduced: false,
  optical: false, atmosphereIntensity: 100, frostIntensity: 100, perimeterBrightness: 100, opticalBrightness: 100,
};

export type ThemeMode = 'locked' | 'lunar';
export type Theme = { mode: ThemeMode; position: number };

export const defaultTheme: Theme = { mode: 'lunar', position: 0 };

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
  return { daylight: observation?.daylight ?? 1, illumination: observation?.illumination ?? 0.5 };
}

const clamp01 = (value: number) => Math.max(0, Math.min(1, value));

/** Opaque atmospheric, material, edge and clock perimeter tokens. */
export function themeTokens(
  theme: Theme,
  observation?: MoonObservation | null,
  film: Film = defaultFilm,
): CSSProperties {
  const position = normalizePhase(theme.position);
  const { daylight, illumination } = observationValues(observation);
  const sample = sampleHarmony(position);
  const optics = deriveOpticalTokens(position, daylight, illumination);
  const atmosphereStrength = clamp01(optics.atmosphereStrength * (film.atmosphereIntensity / 100));
  const background = interpolateOKLab(BASE_CHARCOAL, sample.atmosphere, atmosphereStrength);
  const raised = interpolateOKLab(SURFACE_STYLES.raised, sample.film, optics.filmTintStrength);
  const panel = interpolateOKLab(SURFACE_STYLES.panel, sample.film, optics.filmTintStrength);
  const gridHex = interpolateOKLab('#a7b0ba', sample.illumination, 0.22 + 0.10 * optics.night);
  const brightC = clamp01(0.28 + optics.illuminationOpacity);
  const brightEdge = clamp01(0.45 + optics.illuminationOpacity * 1.6);
  const opticalBoost = film.optical ? film.opticalBrightness / 100 : 1;
  const opacityBoost = film.optical ? 1.15 : 1;
  const perimeterOpacity = clamp01(optics.illuminationOpacity * opacityBoost * (film.perimeterBrightness / 100) * 1.9);
  const frostOpacity = clamp01(optics.frostOpacity * opacityBoost * (film.frostIntensity / 100) * 2.2);
  return {
    '--app-atmosphere': sample.atmosphere,
    '--app-film': sample.film,
    '--app-illumination-color': sample.illumination,
    '--app-b-rgb': rgb(channels(sample.film)),
    '--app-c-rgb': rgb(channels(sample.illumination)),
    '--app-surface-base': film.optical ? 'transparent' : background,
    '--app-surface-raised': film.optical ? 'rgba(23, 23, 31, 0.10)' : raised,
    '--app-surface-panel': film.optical ? 'rgba(23, 23, 31, 0.16)' : panel,
    '--app-graph-paper': film.optical ? 'transparent' : background,
    '--app-grid-rgb': rgb(channels(gridHex)),
    '--app-edge': rgba(sample.illumination, brightC),
    '--app-line': rgba(sample.illumination, brightC),
    '--app-line-strong': rgba(sample.illumination, brightEdge),
    '--app-edge-gradient': `linear-gradient(${EDGE_STYLES.gradientAngle}deg, ${rgba(sample.illumination, 0.95 * opticalBoost)}, ${rgba(sample.film, 0.20)} 40%, transparent ${film.optical ? '52%' : '58%'}, ${rgba(sample.atmosphere, 0.48)})`,
    '--app-workspace-background': film.optical
      ? `radial-gradient(ellipse at 12% 8%, ${rgba(sample.film, 0.10 * opticalBoost)}, transparent 44%), radial-gradient(ellipse at 88% 16%, ${rgba(sample.illumination, 0.07 * opticalBoost)}, transparent 42%)`
      : `radial-gradient(ellipse at 12% 8%, ${rgba(sample.atmosphere, optics.atmosphereStrength * 1.25)}, transparent 40%), radial-gradient(ellipse at 88% 16%, ${rgba(sample.film, optics.filmTintStrength * 2.2)}, transparent 38%), linear-gradient(155deg, ${background}, ${raised})`,
    '--app-paper-wash': film.optical ? 'none'
      : `radial-gradient(circle at 18% 14%, ${rgba(sample.film, optics.filmTintStrength * 2.1)}, transparent 38%), radial-gradient(circle at 78% 18%, ${rgba(sample.illumination, optics.filmTintStrength * 1.3)}, transparent 38%), linear-gradient(180deg, ${rgba(sample.atmosphere, optics.atmosphereStrength * 0.45)}, transparent 64%)`,
    '--app-illumination': rgba(sample.illumination, clamp01(0.35 + optics.illuminationOpacity * 1.8 * opticalBoost)),
    '--app-illumination-soft': rgba(sample.illumination, clamp01(0.10 + optics.illuminationOpacity * 0.45)),
    '--app-perimeter-opacity': perimeterOpacity.toFixed(3),
    '--app-frost-opacity': frostOpacity.toFixed(3),
    '--app-frost-color': rgba(sample.illumination, 0.36),
    '--app-film-tint-strength': optics.filmTintStrength.toFixed(3),
    '--app-reflection-strength': optics.reflectionStrength.toFixed(3),
    '--app-optical-brightness': opticalBoost.toFixed(2),
    '--app-dusk-strength': optics.night.toFixed(3),
    '--app-lunar-illumination': illumination.toFixed(3),
  } as CSSProperties;
}

function graphTokens(sample: HarmonySample, film: Film, inspectorAlpha: number, reflection: number): Record<string, string> {
  const pigment = channels(sample.film);
  const peak = Math.max(160, ...pigment);
  const tone = pigment.map(c => Math.round(c * (film.optical ? 0.70 : 0.54) * 160 / peak));
  const coating = (strength: number) => rgba(sample.illumination, strength * reflection * (film.optical ? 1.12 : 1));
  return {
    '--film-graph-fill': `rgb(${tone.join(' ')} / ${(inspectorAlpha * 0.53).toFixed(3)})`,
    '--film-graph-softness': (film.optical ? 0 : film.blur * 0.075).toFixed(2) + 'px',
    '--film-graph-glint': coating(0.065),
  };
}

export function filmGraphTokens(film: Film, theme: Theme = defaultTheme, observation?: MoonObservation | null): CSSProperties {
  const { daylight, illumination } = observationValues(observation);
  const optics = deriveOpticalTokens(theme.position, daylight, illumination);
  const transmitted = film.transmission / 100 * 10 ** (-film.density * MATERIAL_CATEGORIES.inspector.thickness / 100);
  return graphTokens(sampleHarmony(theme.position), film, 1 - transmitted, film.reflection / 100 * (optics.reflectionStrength / 0.22)) as CSSProperties;
}

export function filmTokens(
  film: Film,
  theme: Theme = defaultTheme,
  observation?: MoonObservation | null,
  overrides: Partial<Record<MaterialCategory, number>> = {},
): CSSProperties {
  const position = normalizePhase(theme.position);
  const { daylight, illumination } = observationValues(observation);
  const sample = sampleHarmony(position);
  const optics = deriveOpticalTokens(position, daylight, illumination);
  const filmHex = sample.film;
  const atmosphereHex = sample.atmosphere;
  const illuminationHex = sample.illumination;
  const brightness = film.optical ? film.opticalBrightness / 100 : 1;
  const reflection = clamp01((film.reflection / 100) * (optics.reflectionStrength / 0.22) * (film.optical ? 1.08 * brightness : 1));
  const coating = (strength: number) => rgba(illuminationHex, strength * reflection);
  const variables: Record<string, string> = {
    '--film-highlight': coating(0.74),
    '--film-reflection': coating(0.16),
    '--film-edge': coating(0.49),
    '--film-edge-shift': '1px',
    '--film-settle': 'cubic-bezier(.2,.68,.18,1)',
  };
  let inspectorAlpha = 1;
  for (const category of Object.keys(MATERIAL_CATEGORIES) as MaterialCategory[]) {
    const thickness = overrides[category] ?? MATERIAL_CATEGORIES[category].thickness;
    const transmitted = film.transmission / 100 * 10 ** (-film.density * thickness / 100);
    const alphaNumber = (1 - transmitted) * (film.optical ? (category === 'inspector' ? 0.32 : 0.26) : 0.42);
    if (category === 'inspector') inspectorAlpha = alphaNumber;
    const filmTone = rgba(filmHex, alphaNumber * (film.optical ? 0.88 : 1));
    const deepTone = rgba(atmosphereHex, alphaNumber * 0.58);
    const lightTone = rgba(illuminationHex, alphaNumber * 0.14);
    variables['--film-' + category + '-fill'] = `linear-gradient(154deg, ${deepTone}, ${filmTone} 55%, ${lightTone})`;
    variables['--film-' + category + '-filter'] = film.optical || film.reduced
      ? 'saturate(112%)'
      : `blur(${(film.blur * thickness).toFixed(2)}px) saturate(112%)`;
    variables['--film-' + category + '-thickness'] = thickness + 'px';
  }
  return { ...variables, ...graphTokens(sample, film, inspectorAlpha * (film.optical ? 0.45 : 1), reflection) } as CSSProperties;
}
