// @vitest-environment jsdom
// Entity: Application Shell
// Relationship: Checks shared lunar atmosphere and film optics, per-Project persistence, non-remounting updates, activity state and the Earth-clock perimeter contract.
// Entity: Projects
// Relationship: Verifies owner-listed Project isolation and Joomla template defaults without mounting a second appearance editor.
import { useEffect } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen } from '@testing-library/react';
import { readFileSync } from 'node:fs';
import { WorkspaceFilm, useLiquidFilmAppearance } from './LiquidFilmSettings';
import {
  APPEARANCE_TOKENS, BUTTERFLY_WHEEL, defaultFilm, defaultTheme, filmTokens, filmPreferenceKey, resolvedTheme,
  sampleHarmony, themePreferenceKey, themeTokens, validFilm, validTheme, wheelSectionCenter, wheelSectionAt,
  type Film, type MoonObservation, type Theme,
} from './liquidFilm';
import { CALM_STATE_COLORS, SOLARPUNK_PALETTE } from './graphVisualTokens';

const filmCss = readFileSync('client/src/components/graph/liquidFilm.css', 'utf8');
const manual: Theme = { mode: 'locked', position: wheelSectionCenter(3) };
const observation: MoonObservation = { phase: 0.25, illumination: 0.5, daylight: 1, dayProgress: 0.5 };

afterEach(() => {
  cleanup();
  localStorage.removeItem(filmPreferenceKey('a'));
  localStorage.removeItem(filmPreferenceKey('b'));
  localStorage.removeItem(themePreferenceKey('a'));
  localStorage.removeItem(themePreferenceKey('b'));
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('has 29 sections and nine evenly distributed anchors, with permanent colours separate', () => {
  expect(BUTTERFLY_WHEEL).toHaveLength(29);
  expect(BUTTERFLY_WHEEL[0].displaySection).toBe(1);
  expect(BUTTERFLY_WHEEL[28].displaySection).toBe(29);
  expect(APPEARANCE_TOKENS.atmosphere.wheel).toBe(BUTTERFLY_WHEEL);
  expect(APPEARANCE_TOKENS.atmosphere.harmonies).toHaveLength(9);
  expect(APPEARANCE_TOKENS.atmosphere.sections).toBe(29);
  expect(APPEARANCE_TOKENS.semantic.graph).toBe(SOLARPUNK_PALETTE);
  expect(APPEARANCE_TOKENS.semantic.agentState).toBe(CALM_STATE_COLORS);
  expect(APPEARANCE_TOKENS.semantic.permanent).toEqual({ seaBlue: '#4fa2ad', amberOrange: '#dda77d', plantGreen: '#60d995', silverGray: '#a7b0ba' });
  expect(themeTokens(manual)['--app-accent-primary']).toBeUndefined();
  expect(themeTokens(manual)['--app-accent-secondary']).toBeUndefined();
});

it('validates shapes and migrates an old pair into a locked section', () => {
  expect(validFilm({ preset: '__proto__', tint: 'url(https://bad.invalid)', blur: Infinity })).toEqual(defaultFilm);
  expect(validFilm({ transmission: 999, density: -12, reflection: 900, optical: true, atmosphereIntensity: 101, frostIntensity: -4 }))
    .toMatchObject({ transmission: 90, density: 0, reflection: 100, optical: true, atmosphereIntensity: 100, frostIntensity: 0 });
  expect(validFilm({ glasses: true, transmission: 55, blur: 4, reduced: true }))
    .toMatchObject({ transmission: 55, blur: 4, reduced: true, optical: true });
  expect(validTheme({ mode: 'locked', position: 1.25 })).toEqual({ mode: 'locked', position: 0.25 });
  expect(validTheme({ mode: 'lunar', position: 'bad' })).toEqual({ mode: 'lunar', position: 0 });
  const legacy = validTheme({ primary: '#ABCDEF', secondary: '#123456', background: '#ffffff' });
  expect(legacy.mode).toBe('locked');
  expect(legacy.position).toBeGreaterThanOrEqual(0);
  expect(legacy.position).toBeLessThan(1);
  expect(validTheme(null)).toEqual(defaultTheme);
  expect(validTheme({ mode: 'nonsense', position: 0.2 })).toEqual(defaultTheme);
});

it('emits three-colour material tokens with independent lunar and daylight inputs', () => {
  const tokens = themeTokens(manual) as Record<string, string>;
  const sample = sampleHarmony(manual.position);
  expect(tokens['--app-atmosphere']).toBe(sample.atmosphere);
  expect(tokens['--app-film']).toBe(sample.film);
  expect(tokens['--app-illumination-color']).toBe(sample.illumination);
  expect(tokens['--app-atmosphere']).not.toBe(themeTokens({ mode: 'locked', position: 0.1 })['--app-atmosphere']);
  expect(tokens['--app-grid-rgb']).toMatch(/^\d+ \d+ \d+$/);
  expect(tokens['--app-edge-gradient']).toContain('rgb(');
  expect(tokens['--app-graph-relationship']).toBeUndefined();
  const day = themeTokens(manual, { ...observation, daylight: 1, illumination: 0 });
  const night = themeTokens(manual, { ...observation, daylight: 0, illumination: 1 });
  expect(night['--app-surface-base']).toBe(day['--app-surface-base']);
  expect(day['--app-surface-base']).toBe('#17171f');
  expect(night['--app-workspace-background']).not.toBe(day['--app-workspace-background']);
  expect(Number(night['--app-perimeter-opacity'])).toBeGreaterThan(Number(day['--app-perimeter-opacity']));
  expect(Number(night['--app-frost-opacity'])).toBeGreaterThan(Number(day['--app-frost-opacity']));
});

it('changes film tint and optical blur without touching permanent accents', () => {
  const normal = filmTokens(defaultFilm, manual) as Record<string, string>;
  const opticalFilm = filmTokens({ ...defaultFilm, optical: true }, manual) as Record<string, string>;
  expect([normal['--film-canvas-filter'], normal['--film-chat-filter'], normal['--film-inspector-filter']])
    .toEqual(['blur(2.10px) saturate(112%)', 'blur(3.00px) saturate(112%)', 'blur(3.00px) saturate(112%)']);
  expect(opticalFilm['--film-inspector-filter']).toBe('saturate(112%)');
  expect(opticalFilm['--film-chat-fill']).not.toBe(normal['--film-chat-fill']);
  expect(opticalFilm['--film-highlight']).not.toBe(normal['--film-highlight']);
  expect(normal['--film-chat-thickness']).toBe('1.35px');
  expect(normal['--film-inspector-fill']).not.toBe(normal['--film-chat-fill']);
  expect(normal['--film-chat-fill']).toContain('rgb(23 23 31');
  expect(normal['--film-chat-fill']).toContain('/ 0.750)');
  expect(normal['--film-inspector-fill']).toContain('/ 0.750)');
  expect(normal['--film-graph-fill']).toMatch(/^rgb\(/);
  expect(themeTokens(manual, undefined, { ...defaultFilm, atmosphereIntensity: 0 })['--app-workspace-background'])
    .not.toBe(themeTokens(manual, undefined, defaultFilm)['--app-workspace-background']);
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

  const nextFilm: Film = { ...defaultFilm, transmission: 63, blur: 4, optical: true };
  act(() => { appearance.current?.update(nextFilm); appearance.current?.updateTheme(manual); });
  expect(glass.style.getPropertyValue('--app-atmosphere')).toBe(sampleHarmony(manual.position).atmosphere);
  expect(glass.style.getPropertyValue('--film-inspector-filter')).toBe('saturate(112%)');
  expect(glass.getAttribute('data-optical')).toBe('on');
  expect(JSON.parse(localStorage.getItem(filmPreferenceKey('a'))!)).toEqual(nextFilm);
  expect(JSON.parse(localStorage.getItem(themePreferenceKey('a'))!)).toEqual(manual);
  expect(screen.getByLabelText('Draft')).toBe(draft);
  expect(draft.getAttribute('data-draft')).toBe('unsent');
  expect(mounted).toHaveBeenCalledOnce();

  rerender(<WorkspaceFilm projectId="b"><Probe /><Child /></WorkspaceFilm>);
  expect(appearance.current?.film).toEqual(defaultFilm);
  expect(appearance.current?.theme).toEqual(defaultTheme);
  rerender(<WorkspaceFilm projectId="a"><Probe /><Child /></WorkspaceFilm>);
  expect(appearance.current?.film).toEqual(nextFilm);
  await vi.waitFor(() => expect(appearance.current?.theme).toEqual(manual));
  act(() => { appearance.current?.update(null); appearance.current?.updateTheme(null); });
  expect(localStorage.getItem(filmPreferenceKey('a'))).toBeNull();
  expect(localStorage.getItem(themePreferenceKey('a'))).toBeNull();
  expect(appearance.current?.film).toEqual(defaultFilm);
  expect(appearance.current?.theme).toEqual(defaultTheme);
});

it('follows continuous phase only in Lunar mode and resolves the same state for the mounted workspace', () => {
  const appearance: { current: ReturnType<typeof useLiquidFilmAppearance> } = { current: null };
  function Probe() { appearance.current = useLiquidFilmAppearance(); return null; }
  const { rerender } = render(<WorkspaceFilm projectId="a" observation={observation}><Probe /></WorkspaceFilm>);
  expect(appearance.current?.theme).toEqual(defaultTheme);
  expect(appearance.current?.resolvedTheme.position).toBe(0.25);
  expect(appearance.current?.theme.mode).toBe('lunar');
  const later = { ...observation, phase: 0.75, illumination: 0.5 };
  rerender(<WorkspaceFilm projectId="a" observation={later}><Probe /></WorkspaceFilm>);
  expect(appearance.current?.resolvedTheme.position).toBe(0.75);
  expect(wheelSectionAt(appearance.current!.resolvedTheme.position)).toBe(21);

  act(() => appearance.current?.updateTheme(manual));
  rerender(<WorkspaceFilm projectId="a" observation={later}><Probe /></WorkspaceFilm>);
  expect(appearance.current?.resolvedTheme).toEqual(manual);
  expect(resolvedTheme(defaultTheme, null)).toEqual(defaultTheme);
  act(() => appearance.current?.updateTheme({ mode: 'lunar', position: manual.position }));
  rerender(<WorkspaceFilm projectId="a" observation={{ ...later, phase: 0.5 }}><Probe /></WorkspaceFilm>);
  expect(appearance.current?.resolvedTheme.position).toBe(0.5);
});

it('keeps ambient perimeter and optical rules static, scoped and reduced-motion safe', () => {
  expect(filmCss).toContain('.film-perimeter');
  expect(filmCss).toContain('@property --app-clock-x');
  expect(filmCss).toContain('transition:--app-clock-x var(--app-clock-duration, 120000ms) linear');
  expect(filmCss).toContain('mask-composite:exclude');
  expect(filmCss).toContain('.film-frost');
  expect(filmCss).toContain('[data-optical="on"]');
  expect(filmCss).toContain('[data-optical="on"] .graph-paper-background::after { backdrop-filter:none;');
  expect(filmCss).toContain('[data-agent-activity="running"] [data-film-edge]::after');
  expect(filmCss).toContain('animation:app-edge-sweep 7.5s linear infinite');
  expect(filmCss).toContain('@media (prefers-reduced-motion:reduce)');
  expect(filmCss).toContain('[data-film-edge]::after { display:none !important; animation:none !important; }');
  expect(filmCss).toContain('.film-perimeter, .film-frost { display:none !important; }');
  expect(filmCss).toContain('--main-material:transparent;');
  expect(filmCss).toContain('--main-reflection:none;');
  expect(filmCss).toContain('--film-composer:');
  expect(filmCss).toContain('background:var(--app-surface-panel, #131a20) !important;');
  expect(filmCss).not.toContain('--film-navigation-fill');
  expect(filmCss).not.toContain('[data-glasses');
  expect(filmCss).not.toContain('.butterfly-wheel-segment');
});

it('keeps changes for the session when storage is unavailable and gates activity on the real prop', () => {
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
  const appearance: { current: ReturnType<typeof useLiquidFilmAppearance> } = { current: null };
  function Probe() { appearance.current = useLiquidFilmAppearance(); return null; }
  const { container, rerender } = render(<WorkspaceFilm projectId="a" activity="running"><Probe /></WorkspaceFilm>);
  act(() => { appearance.current?.update({ ...defaultFilm, transmission: 50 }); appearance.current?.updateTheme(manual); });
  expect(appearance.current?.film.transmission).toBe(50);
  expect(appearance.current?.theme).toEqual(manual);
  expect(appearance.current?.temporary).toBe(true);
  expect(appearance.current?.themeTemporary).toBe(true);
  expect(container.firstElementChild?.getAttribute('data-agent-activity')).toBe('running');
  expect(container.firstElementChild?.getAttribute('data-film-edge')).toBe('application');
  rerender(<WorkspaceFilm projectId="a" activity="idle"><Probe /></WorkspaceFilm>);
  expect(container.firstElementChild?.getAttribute('data-agent-activity')).toBe('idle');
});
