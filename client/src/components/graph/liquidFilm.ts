/**
 * Entity: Application Shell
 * Relationship: Defines the shared appearance contract and derives validated atmosphere, film and material tokens for the mounted workspace.
 * Entity: Projects
 * Relationship: Resolves validated per-Project browser preferences against owner-listed Project IDs.
 */
import type { CSSProperties } from 'react';
import { AGENT_CONTROL_COLORS, CALM_STATE_COLORS, SOLARPUNK_PALETTE } from './graphVisualTokens';
import { OBSERVED_CANDLE_COLORS } from '../../features/trading/ChartIndicators';

export type Film = {
  transmission: number;
  density: number;
  blur: number;
  reflection: number;
  reduced: boolean;
};

export const defaultFilm: Film = {
  transmission: 70,
  density: 10,
  blur: 3,
  reflection: 55,
  reduced: false,
};

export type Theme = {
  dominant: string;
  secondary: string;
};

// The supplied 16-colour palette, clockwise from the top of the reference wheel.
// Index + 8 (a half-turn) is the mathematical opposite. The initial Project
// default remains the existing Sea + Sun pair, which Reset restores.
export const BUTTERFLY_WHEEL = Object.freeze([
  Object.freeze({ name: 'Butterfly Blue', color: '#d6e8f2' }),
  Object.freeze({ name: 'Cobalt', color: '#2e6bff' }),
  Object.freeze({ name: 'Indigo', color: '#4b3fa7' }),
  Object.freeze({ name: 'Violet', color: '#8a5ccf' }),
  Object.freeze({ name: 'Hazelnut', color: '#5e4a32' }),
  Object.freeze({ name: 'Mushroom', color: '#8b6f4e' }),
  Object.freeze({ name: 'Chocolate', color: '#3e2e1e' }),
  Object.freeze({ name: 'Amber', color: '#c05a10' }),
  Object.freeze({ name: 'Monarch', color: '#ff8c2e' }),
  Object.freeze({ name: 'Coral', color: '#ff6b3d' }),
  Object.freeze({ name: 'Honey', color: '#e9c67b' }),
  Object.freeze({ name: 'Sand Gold', color: '#c9b37a' }),
  Object.freeze({ name: 'Teal', color: '#2e8b8b' }),
  Object.freeze({ name: 'Sage', color: '#b9c9b5' }),
  Object.freeze({ name: 'Mint Gray', color: '#a7bca7' }),
  Object.freeze({ name: 'Sky Blue', color: '#6fa4bb' }),
] as const);

export function butterflyOpposite(index: number): number {
  const count = BUTTERFLY_WHEEL.length;
  return ((index % count) + Math.floor(count / 2)) % count;
}

export const defaultTheme: Theme = {
  dominant: SOLARPUNK_PALETTE.sea.toLowerCase(),
  secondary: SOLARPUNK_PALETTE.sun.toLowerCase(),
};

// Each UI object belongs to one material category. The film optics are shared;
// thickness is the existing optical model's object-type override.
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
const SURFACE_STYLES = Object.freeze({ base: '#0b0e12', raised: '#11161d', radiusPanel: 14 });

export const APPEARANCE_TOKENS = Object.freeze({
  atmosphere: Object.freeze({ default: defaultTheme, wheel: BUTTERFLY_WHEEL }),
  material: Object.freeze({ default: defaultFilm, categories: MATERIAL_CATEGORIES }),
  semantic: Object.freeze({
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
const mixHex = (from: string, to: string, amount: number) => {
  const a = channels(from), b = channels(to);
  return '#' + a.map((value, index) => Math.round(value + (b[index] - value) * amount)
    .toString(16).padStart(2, '0')).join('');
};

export function validTheme(value: unknown, defaults = defaultTheme): Theme {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  // The old editable theme stored its dominant colour as `primary`. Keep those
  // choices while dropping the other independent colour inputs.
  const dominant = v.dominant ?? v.primary;
  const secondary = v.secondary;
  return {
    dominant: typeof dominant === 'string' && HEX.test(dominant) ? dominant.toLowerCase() : defaults.dominant,
    secondary: typeof secondary === 'string' && HEX.test(secondary) ? secondary.toLowerCase() : defaults.secondary,
  };
}

// Kept on the existing key so a Project's browser preference survives the
// consolidation; validTheme migrates its former primary/secondary pair.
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

/** The opaque editable atmosphere, derived neutral surfaces and edge gradient tokens. */
export function themeTokens(theme: Theme): CSSProperties {
  const dominant = channels(theme.dominant);
  const secondary = channels(theme.secondary);
  const edge = `rgb(${rgb(secondary)} / .48)`;
  const surfaceBase = mixHex(SURFACE_STYLES.base, theme.dominant, 0.12);
  const surfaceRaised = mixHex(SURFACE_STYLES.raised, theme.dominant, 0.09);
  return {
    '--app-atmosphere-dominant': theme.dominant,
    '--app-atmosphere-secondary': theme.secondary,
    '--app-accent-primary': theme.dominant,
    '--app-accent-bright': mixHex(theme.dominant, '#ffffff', 0.24),
    '--app-accent-secondary': theme.secondary,
    '--app-surface-base': surfaceBase,
    '--app-surface-raised': surfaceRaised,
    '--app-surface-panel': mixHex(SURFACE_STYLES.raised, theme.dominant, 0.10),
    '--app-edge': edge,
    '--app-line': edge,
    '--app-line-strong': `rgb(${rgb(secondary)} / .78)`,
    '--app-graph-paper': mixHex(SURFACE_STYLES.base, theme.dominant, 0.13),
    '--app-grid-rgb': rgb(channels('#a7b0ba').map((value, index) => value + (dominant[index] - value) * 0.22)),
    '--app-workspace-background': `radial-gradient(ellipse at 12% 8%, rgb(${rgb(dominant)} / .22), transparent 40%), radial-gradient(ellipse at 88% 16%, rgb(${rgb(secondary)} / .14), transparent 38%), linear-gradient(155deg, ${surfaceBase}, ${surfaceRaised})`,
    '--app-paper-wash': `radial-gradient(circle at 18% 14%, rgb(${rgb(dominant)} / .18), transparent 38%), radial-gradient(circle at 78% 18%, rgb(${rgb(secondary)} / .10), transparent 38%), linear-gradient(180deg, rgb(${rgb(dominant)} / .04), transparent 64%)`,
    '--app-edge-gradient': `linear-gradient(${EDGE_STYLES.gradientAngle}deg, rgb(${rgb(secondary)} / .78), rgb(${rgb(secondary)} / .12) 38%, transparent 60%, rgb(${rgb(dominant)} / .34))`,
    '--app-illumination': `rgb(${rgb(secondary)} / .76)`,
    '--app-illumination-soft': `rgb(${rgb(secondary)} / .14)`,
  } as CSSProperties;
}

export function validFilm(value: unknown, defaults = defaultFilm): Film {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  const number = (key: 'transmission' | 'density' | 'blur' | 'reflection', min: number, max: number) => {
    const n = v[key];
    return typeof n === 'number' && Number.isFinite(n) ? Math.min(max, Math.max(min, Math.round(n))) : defaults[key];
  };
  return {
    transmission: number('transmission', 30, 90),
    density: number('density', 0, 40),
    blur: number('blur', 0, 8),
    reflection: number('reflection', 0, 100),
    reduced: typeof v.reduced === 'boolean' ? v.reduced : defaults.reduced,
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
  // values are editable material properties now; colour comes from atmosphere.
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

function graphTokens(film: Film, theme: Theme, inspectorAlpha: number): Record<string, string> {
  const dominant = channels(theme.dominant);
  const secondary = channels(theme.secondary);
  const peak = Math.max(160, ...dominant);
  const pigment = dominant.map(c => Math.round(c * 0.54 * 160 / peak));
  const coating = (strength: number) => `rgb(${rgb(secondary.map(c => 178 + c * 0.30))} / ${(strength * film.reflection / 100).toFixed(4)})`;
  return {
    '--film-graph-fill': `rgb(${pigment.join(' ')} / ${(inspectorAlpha * 0.53).toFixed(3)})`,
    '--film-graph-softness': (film.blur * 0.075).toFixed(2) + 'px',
    '--film-graph-glint': coating(0.065),
  };
}

export function filmGraphTokens(film: Film, theme: Theme = defaultTheme): CSSProperties {
  const transmitted = film.transmission / 100 * 10 ** (-film.density * MATERIAL_CATEGORIES.inspector.thickness / 100);
  return graphTokens(film, theme, 1 - transmitted) as CSSProperties;
}

export function filmTokens(
  film: Film,
  theme: Theme = defaultTheme,
  overrides: Partial<Record<MaterialCategory, number>> = {},
): CSSProperties {
  const dominant = channels(theme.dominant);
  const secondary = channels(theme.secondary);
  const peak = Math.max(160, ...dominant);
  const pigment = dominant.map(c => Math.round(c * 0.54 * 160 / peak));
  const coating = (strength: number) => `rgb(${rgb(secondary.map(c => 178 + c * 0.30))} / ${(strength * film.reflection / 100).toFixed(4)})`;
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
    const alpha = (1 - transmitted).toFixed(4);
    if (category === 'inspector') inspectorAlpha = Number(alpha);
    const tintAt = (factor: number) => `rgb(${pigment.map(c => Math.round(c * factor)).join(' ')} / ${alpha})`;
    variables['--film-' + category + '-fill'] = `linear-gradient(154deg, ${tintAt(0.92)}, ${tintAt(0.51)} 85%)`;
    variables['--film-' + category + '-filter'] = `blur(${(film.blur * thickness).toFixed(2)}px) saturate(112%)`;
    variables['--film-' + category + '-thickness'] = thickness + 'px';
  }
  return { ...variables, ...graphTokens(film, theme, inspectorAlpha) } as CSSProperties;
}
