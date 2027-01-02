/**
 * Entity: Application Shell
 * Relationship: Validates Liquid Film preferences and gives Main and the shared Inspector the same glass optics.
 * Entity: Projects
 * Relationship: Resolves safe template defaults and derives browser preference keys for owner-verified Project IDs.
 */
import type { CSSProperties } from 'react';

export const films = {
  smoke: 'Smoke',
  approved: 'Dark Blue',
  clear: 'Clear Film',
  black: 'Black Film',
  aqua: 'Aqua Film',
  amethyst: 'Amethyst Film',
  solar: 'Solar Gold Film',
  custom: 'Custom Film',
} as const;

export type Film = {
  preset: keyof typeof films;
  tint: string;
  transmission: number;
  density: number;
  blur: number;
  reflection: number;
  /** CodeForest-only surface opt-in; shared so embedded appearances round-trip. */
  graph: boolean;
  reduced: boolean;
};

export const approvedGlass: Film = {
  preset: 'approved', tint: '#498da6', transmission: 70, density: 10, blur: 3, reflection: 55,
  graph: false, reduced: false,
};

/**
 * Appearance colors are independent, persisted tokens for the LiquidAIty shell.
 * Film transmission and graph-semantic colors never mutate or overwrite them.
 */
export type Theme = {
  background: string;
  surface: string;
  edge: string;
  primary: string;
  secondary: string;
  paper: string;
  relationship: string;
};

export const defaultTheme: Theme = {
  background: '#17191b',
  surface: '#2b2b2b',
  edge: '#3a3a3a',
  primary: '#4fa2ad',
  secondary: '#dda77d',
  paper: '#0b0e12',
  relationship: '#4fa2ad',
};

export function validTheme(value: unknown, defaults = defaultTheme): Theme {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  const color = (key: keyof Theme) => {
    const candidate = v[key];
    return typeof candidate === 'string' && /^#[\da-f]{6}$/i.test(candidate) ? candidate.toLowerCase() : defaults[key];
  };
  return {
    background: color('background'), surface: color('surface'), edge: color('edge'),
    primary: color('primary'), secondary: color('secondary'), paper: color('paper'),
    relationship: color('relationship'),
  };
}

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

/** The editable shell palette, emitted only on the LiquidAIty workspace root. */
export function themeTokens(theme: Theme): CSSProperties {
  return {
    '--app-surface-base': theme.background,
    '--app-surface-panel': theme.surface,
    '--app-edge': theme.edge,
    '--app-line': theme.edge,
    '--app-line-strong': theme.edge,
    '--app-accent-primary': theme.primary,
    '--app-accent-bright': theme.primary,
    '--app-accent-secondary': theme.secondary,
    '--app-graph-paper': theme.paper,
    '--app-graph-relationship': theme.relationship,
    backgroundColor: theme.background,
  } as CSSProperties;
}

export const smokeGlass: Film = {
  ...approvedGlass, preset: 'smoke', density: 29, blur: 6,
};

const swatches = {
  approved: '#498da6',
  smoke: '#1f1f1f',
  clear: '#858585', black: '#000000', aqua: '#3399af', amethyst: '#9865cd', solar: '#d99535',
};

/** The visible pigment a preset contributes, also used by the no-dropdown picker. */
export function filmSwatch(film: Pick<Film, 'preset' | 'tint'>): string {
  return film.preset === 'custom' ? film.tint : swatches[film.preset];
}

export function validFilm(value: unknown, defaults = approvedGlass): Film {
  const v = value && typeof value === 'object' ? value as Record<string, unknown> : {};
  const number = (key: 'transmission' | 'density' | 'blur' | 'reflection', min: number, max: number) => {
    const n = v[key];
    return typeof n === 'number' && Number.isFinite(n) ? Math.min(max, Math.max(min, Math.round(n))) : defaults[key];
  };
  return {
    preset: typeof v.preset === 'string' && Object.prototype.hasOwnProperty.call(films, v.preset)
      ? v.preset as Film['preset'] : defaults.preset,
    tint: typeof v.tint === 'string' && /^#[\da-f]{6}$/i.test(v.tint) ? v.tint : defaults.tint,
    transmission: number('transmission', 30, 90),
    density: number('density', 0, 40),
    blur: number('blur', 0, 8),
    reflection: number('reflection', 0, 100),
    graph: typeof v.graph === 'boolean' ? v.graph : defaults.graph,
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
      if (raw) return validFilm(JSON.parse(raw), smokeGlass);
    } catch { /* Unavailable storage falls back to the template. */ }
  }
  return null;
}

export async function templateFilm(projectId: string, data: DOMStringMap): Promise<Film> {
  // The existing host emits "approved" even for sites with no chosen film.
  // Keep that id selectable for explicit Project choices. Reset starts on Smoke.
  const site = validFilm({ preset: data.film === 'approved' ? 'smoke' : data.film, tint: data.filmTint,
    transmission: data.filmTransmission ? Number(data.filmTransmission) : undefined }, smokeGlass);
  if (!projectId || !data.projectFilms || !globalThis.crypto?.subtle) return site;
  try {
    const bytes = new TextEncoder().encode(projectId);
    const digest = await crypto.subtle.digest('SHA-256', bytes);
    const name = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, '0')).join('');
    return validFilm(JSON.parse(data.projectFilms)?.[name], site);
  } catch { return site; }
}

export function filmTokens(film: Film): CSSProperties {
  if (film.preset === 'approved') return {};
  const tint = filmSwatch(film);
  const channels = [1, 3, 5].map(offset => parseInt(tint.slice(offset, offset + 2), 16));
  // Bound luminance of a bright custom tint without changing transmission.
  const peak = Math.max(160, ...channels);
  const pigment = channels.map(c => Math.round(c * 0.54 * 160 / peak));
  const reflection = film.reflection / 100;
  const coating = (strength: number) => `rgb(${channels.map(c => Math.round(178 + c * 0.30)).join(' ')} / ${strength * reflection})`;
  const variables: Record<string, string> = {
    '--film-highlight': coating(0.74),
    '--film-reflection': coating(0.16),
    '--film-edge': coating(0.49),
    '--film-edge-shift': '1px',
    '--film-settle': 'cubic-bezier(.2,.68,.18,1)',
  };
  // Relative optical density is per unit thickness. These bounded CSS
  // appearance controls are not measurements of display radiance.
  for (const [role, thickness] of [['main', 1.35], ['inspector', 1], ['tool', 0.7]] as const) {
    const transmitted = film.transmission / 100 * 10 ** (-film.density * thickness / 100);
    const alpha = (1 - transmitted).toFixed(4);
    const tintAt = (factor: number) => `rgb(${pigment.map(c => Math.round(c * factor)).join(' ')} / ${alpha})`;
    const smoke = `rgb(31 31 31 / ${alpha})`;
    variables['--film-' + role + '-fill'] = film.preset === 'smoke'
      ? `linear-gradient(${smoke}, ${smoke})`
      : `linear-gradient(154deg, ${tintAt(0.92)}, ${tintAt(0.51)} 85%)`;
    variables['--film-' + role + '-filter'] = `blur(${(film.blur * thickness).toFixed(2)}px) saturate(112%)`;
    if (role !== 'tool') variables['--film-' + role + '-thickness'] = thickness + 'px';
  }
  return variables as CSSProperties;
}

/**
 * The same optional graph-paper coating CodeForest uses. Kept separate from
 * filmTokens so approved still returns the untouched host fallback.
 */
export function filmGraphTokens(film: Film): CSSProperties {
  const tint = filmSwatch(film);
  const channels = [1, 3, 5].map(offset => parseInt(tint.slice(offset, offset + 2), 16));
  const peak = Math.max(160, ...channels);
  const pigment = channels.map(c => Math.round(c * 0.54 * 160 / peak));
  const reflection = film.reflection / 100;
  const coating = (strength: number) => `rgb(${channels.map(c => Math.round(178 + c * 0.30)).join(' ')} / ${strength * reflection})`;
  const alpha = 1 - film.transmission / 100 * 10 ** (-film.density / 100);
  return {
    '--film-graph-fill': `rgb(${pigment.join(' ')} / ${(alpha * .53).toFixed(3)})`,
    '--film-graph-softness': (film.blur * .075).toFixed(2) + 'px',
    '--film-graph-glint': coating(.065),
  } as CSSProperties;
}
