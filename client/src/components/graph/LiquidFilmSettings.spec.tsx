// @vitest-environment jsdom
// Entity: Application Shell
// Relationship: Checks shared atmosphere and film optics, per-Project persistence, non-remounting updates, activity state and the edge illumination contract.
// Entity: Projects
// Relationship: Verifies owner-listed Project isolation and Joomla template defaults without mounting a second appearance editor.
import { useEffect } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { webcrypto } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { WorkspaceFilm, useLiquidFilmAppearance } from './LiquidFilmSettings';
import {
  APPEARANCE_TOKENS, BUTTERFLY_WHEEL, butterflyOpposite, defaultFilm, defaultTheme, filmGraphTokens, filmPreferenceKey,
  filmTokens, templateFilm, themePreferenceKey, themeTokens, validFilm, validTheme, type Film, type Theme,
} from './liquidFilm';
import { CALM_STATE_COLORS, SOLARPUNK_PALETTE } from './graphVisualTokens';

const filmCss = readFileSync('client/src/components/graph/liquidFilm.css', 'utf8');
const pair = { dominant: '#8a5ccf', secondary: '#c9b37a' };

afterEach(() => {
  cleanup();
  localStorage.removeItem(filmPreferenceKey('a'));
  localStorage.removeItem(filmPreferenceKey('b'));
  localStorage.removeItem(themePreferenceKey('a'));
  localStorage.removeItem(themePreferenceKey('b'));
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('uses the supplied palette and hard-links every chosen colour to its mathematical opposite', () => {
  expect(BUTTERFLY_WHEEL).toHaveLength(16);
  expect(new Set(BUTTERFLY_WHEEL.map(colour => colour.color)).size).toBe(16);
  expect(BUTTERFLY_WHEEL[0]).toEqual({ name: 'Butterfly Blue', color: '#d6e8f2' });
  expect(BUTTERFLY_WHEEL[butterflyOpposite(3)].color).toBe('#c9b37a');
  expect(BUTTERFLY_WHEEL[butterflyOpposite(8)].color).toBe('#d6e8f2');
  expect(defaultTheme).toEqual({ dominant: SOLARPUNK_PALETTE.sea.toLowerCase(), secondary: SOLARPUNK_PALETTE.sun.toLowerCase() });
  for (let index = 0; index < BUTTERFLY_WHEEL.length; index++) {
    expect(butterflyOpposite(butterflyOpposite(index))).toBe(index);
    expect(butterflyOpposite(index)).toBe(index + 8 < 16 ? index + 8 : index - 8);
  }
  expect(APPEARANCE_TOKENS.semantic.graph).toBe(SOLARPUNK_PALETTE);
  expect(APPEARANCE_TOKENS.semantic.agentState).toBe(CALM_STATE_COLORS);
});

it('keeps atmosphere, film material, semantics, typography, spacing, edges and surfaces separated', () => {
  expect(Object.keys(APPEARANCE_TOKENS)).toEqual([
    'atmosphere', 'material', 'semantic', 'typography', 'spacing', 'edges', 'surfaces',
  ]);
  expect(APPEARANCE_TOKENS.material.default).toEqual(defaultFilm);
  expect(APPEARANCE_TOKENS.semantic.tradingObserved).toEqual({ up: '#26a65b', down: '#ef5350' });
  expect(APPEARANCE_TOKENS.semantic.agentState).toEqual(CALM_STATE_COLORS);
  expect(APPEARANCE_TOKENS.semantic.graph).toEqual(SOLARPUNK_PALETTE);
  expect(APPEARANCE_TOKENS.typography.sans).toContain('Public Sans');
  expect(APPEARANCE_TOKENS.edges.radiusPanel).toBe(14);
  expect(APPEARANCE_TOKENS.spacing.panel).toBe(12);
});

it('derives one material set from shared optics and the linked atmosphere pair', () => {
  const tokens = filmTokens(defaultFilm, defaultTheme) as Record<string, string>;
  expect(tokens['--film-canvas-filter']).toBe('blur(2.10px) saturate(112%)');
  expect(tokens['--film-chat-filter']).toBe('blur(4.05px) saturate(112%)');
  expect(tokens['--film-navigation-filter']).toBe('blur(2.55px) saturate(112%)');
  expect(tokens['--film-inspector-filter']).toBe('blur(3.00px) saturate(112%)');
  expect(tokens['--film-card-filter']).toBe('blur(2.55px) saturate(112%)');
  expect(tokens['--film-edge-filter']).toBe('blur(1.05px) saturate(112%)');
  expect(tokens['--film-chat-thickness']).toBe('1.35px');
  expect(tokens['--film-inspector-fill']).not.toBe(tokens['--film-chat-fill']);
  expect(tokens['--film-graph-fill']).toMatch(/^rgb\(/);
  expect(tokens['--film-graph-softness']).toBe('0.22px');
  const custom = filmTokens(defaultFilm, defaultTheme, { chat: 0.5 }) as Record<string, string>;
  expect(custom['--film-chat-filter']).toBe('blur(1.50px) saturate(112%)');
  const other = filmTokens(defaultFilm, pair) as Record<string, string>;
  expect(other['--film-graph-fill']).not.toBe(tokens['--film-graph-fill']);
  expect(other['--film-highlight']).not.toBe(tokens['--film-highlight']);
  expect(filmGraphTokens(defaultFilm)).toEqual({
    '--film-graph-fill': tokens['--film-graph-fill'],
    '--film-graph-softness': tokens['--film-graph-softness'],
    '--film-graph-glint': tokens['--film-graph-glint'],
  });
  const dark = filmTokens({ ...defaultFilm, transmission: 32 }, defaultTheme) as Record<string, string>;
  expect(dark['--film-chat-fill']).not.toBe(tokens['--film-chat-fill']);
});

it('validates legacy stored shapes and does not allow malformed preferences through', () => {
  expect(validFilm({ preset: '__proto__', tint: 'url(https://bad.invalid)', blur: Infinity })).toEqual(defaultFilm);
  expect(validFilm({ tint: '#FF00ff', transmission: 999, density: -12, reflection: 900 }))
    .toMatchObject({ transmission: 90, density: 0, reflection: 100 });
  expect(validFilm({ preset: 'black', transmission: 55, blur: 4, reduced: true })).toEqual({
    transmission: 55, density: 10, blur: 4, reflection: 55, reduced: true,
  });
  expect(validTheme({ primary: '#ABCDEF', secondary: '#123456', background: '#ffffff' }))
    .toEqual({ dominant: '#abcdef', secondary: '#123456' });
  expect(validTheme({ dominant: 'red', secondary: '#ABCDEF' })).toEqual({
    dominant: defaultTheme.dominant, secondary: '#abcdef',
  });
});

it('emits a restrained atmospheric tint, an opposing edge gradient, tinted grid values and live CSS variables', () => {
  const defaultTokens = themeTokens(defaultTheme) as Record<string, string>;
  const custom = themeTokens(pair) as Record<string, string>;
  expect(custom['--app-accent-primary']).toBe(pair.dominant);
  expect(custom['--app-accent-secondary']).toBe(pair.secondary);
  expect(custom['--app-surface-base']).not.toBe(defaultTokens['--app-surface-base']);
  expect(custom['--app-surface-panel']).not.toBe(defaultTokens['--app-surface-panel']);
  expect(custom['--app-graph-paper']).not.toBe(defaultTokens['--app-graph-paper']);
  expect(custom['--app-grid-rgb']).toMatch(/^\d+ \d+ \d+$/);
  expect(custom['--app-grid-rgb']).not.toBe(defaultTokens['--app-grid-rgb']);
  expect(custom['--app-edge-gradient']).toContain('rgb(201 179 122');
  expect(custom['--app-illumination']).toContain('201 179 122');
  expect(custom['--app-accent-primary']).not.toBe('var(--film-highlight)');
  expect(custom['--app-graph-relationship']).toBeUndefined();
});

it('applies per-Project changes live without remounting children, then persists and resets both stores', async () => {
  const mounted = vi.fn();
  const appearance: { current: ReturnType<typeof useLiquidFilmAppearance> } = { current: null };
  function Probe() { appearance.current = useLiquidFilmAppearance(); return null; }
  function Child() { useEffect(() => { mounted(); }, []); return <textarea aria-label="Draft" />; }
  const { container, rerender } = render(<WorkspaceFilm projectId="a"><Probe /><Child /></WorkspaceFilm>);
  const glass = container.firstElementChild as HTMLElement;
  const draft = screen.getByLabelText('Draft');
  draft.setAttribute('data-draft', 'unsent');
  expect(appearance.current?.film).toEqual(defaultFilm);
  expect(appearance.current?.theme).toEqual(defaultTheme);
  expect(mounted).toHaveBeenCalledOnce();

  const nextFilm: Film = { ...defaultFilm, transmission: 63, blur: 4 };
  const nextTheme: Theme = pair;
  act(() => { appearance.current?.update(nextFilm); appearance.current?.updateTheme(nextTheme); });
  expect(glass.style.getPropertyValue('--app-accent-primary')).toBe(pair.dominant);
  expect(glass.style.getPropertyValue('--app-surface-base')).toBe(themeTokens(pair)['--app-surface-base']);
  expect(glass.style.getPropertyValue('--film-chat-filter')).toBe('blur(5.40px) saturate(112%)');
  expect(JSON.parse(localStorage.getItem(filmPreferenceKey('a'))!)).toEqual(nextFilm);
  expect(JSON.parse(localStorage.getItem(themePreferenceKey('a'))!)).toEqual(nextTheme);
  expect(screen.getByLabelText('Draft')).toBe(draft);
  expect(draft.getAttribute('data-draft')).toBe('unsent');
  expect(mounted).toHaveBeenCalledOnce();

  rerender(<WorkspaceFilm projectId="b"><Probe /><Child /></WorkspaceFilm>);
  expect(appearance.current?.film).toEqual(defaultFilm);
  expect(appearance.current?.theme).toEqual(defaultTheme);
  expect((container.firstElementChild as HTMLElement).style.getPropertyValue('--film-chat-filter')).toBe('blur(4.05px) saturate(112%)');

  rerender(<WorkspaceFilm projectId="a"><Probe /><Child /></WorkspaceFilm>);
  expect(appearance.current?.film).toEqual(nextFilm);
  expect(appearance.current?.theme).toEqual(nextTheme);
  act(() => { appearance.current?.update(null); appearance.current?.updateTheme(null); });
  expect(localStorage.getItem(filmPreferenceKey('a'))).toBeNull();
  expect(localStorage.getItem(themePreferenceKey('a'))).toBeNull();
  expect(appearance.current?.film).toEqual(defaultFilm);
  expect(appearance.current?.theme).toEqual(defaultTheme);
  expect(appearance.current?.saved).toBe(false);
  expect(appearance.current?.themeSaved).toBe(false);
});

it('resolves template optical defaults by the matching project digest and handles invalid values', async () => {
  vi.stubGlobal('crypto', webcrypto);
  const projectFilms = JSON.stringify({
    ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb: { transmission: 81, blur: 4 },
  });
  expect(await templateFilm('a', { film: 'black', filmTransmission: '65', projectFilms }))
    .toEqual({ ...defaultFilm, transmission: 81, blur: 4 });
  expect(await templateFilm('b', { film: 'black', filmTransmission: '65', projectFilms }))
    .toEqual({ ...defaultFilm, transmission: 65 });
  expect(await templateFilm('a', { film: 'invalid', projectFilms: '{' })).toEqual(defaultFilm);
});

it('keeps changes for the session and says so when browser storage is unavailable', () => {
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
  const appearance: { current: ReturnType<typeof useLiquidFilmAppearance> } = { current: null };
  function Probe() { appearance.current = useLiquidFilmAppearance(); return null; }
  render(<WorkspaceFilm projectId="a"><Probe /></WorkspaceFilm>);
  act(() => { appearance.current?.update({ ...defaultFilm, transmission: 50 }); appearance.current?.updateTheme(pair); });
  expect(appearance.current?.film.transmission).toBe(50);
  expect(appearance.current?.theme).toEqual(pair);
  expect(appearance.current?.temporary).toBe(true);
  expect(appearance.current?.themeTemporary).toBe(true);
  expect(screen.queryByRole('button', { name: 'Reset colors' })).toBeNull();
});

it('emits the static shift-at-rest contract and gates the single slow sweep on real activity', async () => {
  expect(filmCss).toContain('[data-agent-activity="running"] [data-film-edge]::after');
  expect(filmCss).toContain('[data-agent-activity="running"][data-film-edge]::after');
  expect(filmCss).toContain('animation:app-edge-sweep 7.5s linear infinite');
  expect(filmCss).toContain('[data-film-edge]::before { opacity:.58; }');
  expect(filmCss).toContain('[data-film-edge]::after {');
  expect(filmCss).toContain('@keyframes app-edge-sweep');
  expect(filmCss).toContain('@media (prefers-reduced-motion:reduce)');
  expect(filmCss).toContain('[data-film-edge]::after { display:none !important; animation:none !important; }');
  expect(filmCss).not.toContain('film-preset');
  expect(filmCss).not.toContain('data-film-graph');

  const surface = (activity: 'idle' | 'running') => <WorkspaceFilm projectId="a" activity={activity} />;
  const { container, rerender } = render(surface('running'));
  const glass = container.firstElementChild as HTMLElement;
  expect(glass.getAttribute('data-agent-activity')).toBe('running');
  expect(glass.getAttribute('data-film-edge')).toBe('application');
  expect(glass.getAttribute('data-liquid-film')).toBe('');
  rerender(surface('idle'));
  expect(container.firstElementChild?.getAttribute('data-agent-activity')).toBe('idle');
});

it('mirrors film and atmosphere changes into the mounted store through storage events', async () => {
  const appearance: { current: ReturnType<typeof useLiquidFilmAppearance> } = { current: null };
  function Probe() { appearance.current = useLiquidFilmAppearance(); return null; }
  render(<WorkspaceFilm projectId="a"><Probe /></WorkspaceFilm>);
  localStorage.setItem(filmPreferenceKey('a'), JSON.stringify({ ...defaultFilm, transmission: 58 }));
  localStorage.setItem(themePreferenceKey('a'), JSON.stringify(pair));
  await act(async () => { window.dispatchEvent(new StorageEvent('storage', { key: filmPreferenceKey('a') })); });
  await waitFor(() => expect(appearance.current?.film.transmission).toBe(58));
  expect(appearance.current?.theme).toEqual(pair);
});
