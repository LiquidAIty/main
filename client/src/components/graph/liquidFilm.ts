/**
 * Entity: Application Shell
 * Relationship: Validates Liquid Film preferences and gives Main and the shared Inspector the same glass optics.
 * Entity: Projects
 * Relationship: Resolves safe template defaults and derives browser preference keys for owner-verified Project IDs.
 */
import type { CSSProperties } from 'react';

export const films = {
  smoke: 'Smoke',
  approved: 'Darkblue',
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
  reduced: boolean;
};

export const approvedGlass: Film = {
  preset: 'approved', tint: '#498da6', transmission: 70, density: 10, blur: 3, reflection: 55, reduced: false,
};

export const smokeGlass: Film = {
  ...approvedGlass, preset: 'smoke', density: 29, blur: 6,
};

const swatches = {
  smoke: '#1f1f1f',
  clear: '#858585', black: '#000000', aqua: '#3399af', amethyst: '#9865cd', solar: '#d99535',
};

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
  const tint = film.preset === 'custom' ? film.tint : swatches[film.preset];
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
  // Main and the Inspector share one coating. Keep their existing variables
  // so adjusting the glass never changes the layout of either component.
  const alpha = (1 - film.transmission / 100 * 10 ** (-film.density / 100)).toFixed(4);
  const tintAt = (factor: number) => `rgb(${pigment.map(c => Math.round(c * factor)).join(' ')} / ${alpha})`;
  const smoke = `rgb(31 31 31 / ${alpha})`;
  const fill = film.preset === 'smoke'
    ? `linear-gradient(${smoke}, ${smoke})`
    : `linear-gradient(154deg, ${tintAt(0.92)}, ${tintAt(0.51)} 85%)`;
  for (const role of ['main', 'inspector']) {
    variables['--film-' + role + '-fill'] = fill;
    variables['--film-' + role + '-filter'] = `blur(${film.blur.toFixed(2)}px)`;
    variables['--film-' + role + '-thickness'] = '1px';
  }
  return variables as CSSProperties;
}
