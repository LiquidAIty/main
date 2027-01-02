// @vitest-environment jsdom
// Entity: Application Shell
// Relationship: Checks interchangeable film optics, swatch-only preset controls, untrusted values, graph tint tokens and the original material fallback.
// Entity: Projects
// Relationship: Verifies owner-listed Project isolation, reload, template defaults and storage failures without remounting the workspace.
import { useEffect } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { webcrypto } from 'node:crypto';
import { LiquidFilmSettings, WorkspaceFilm } from './LiquidFilmSettings';
import {
  approvedGlass, smokeGlass, defaultTheme, filmGraphTokens, filmTokens, filmPreferenceKey, films,
  templateFilm, themePreferenceKey, themeTokens, validFilm, validTheme, type Film,
} from './liquidFilm';

const presetNames = Object.fromEntries(Object.entries(films)) as Record<Film['preset'], string>;
afterEach(() => {
  cleanup();
  localStorage.removeItem(filmPreferenceKey('a'));
  localStorage.removeItem(filmPreferenceKey('b'));
  localStorage.removeItem(themePreferenceKey('a'));
  localStorage.removeItem(themePreferenceKey('b'));
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('derives independent material roles and a graph tint from the same validated optical inputs', () => {
  expect(filmTokens(approvedGlass)).toEqual({});
  const tokens = (Object.keys(films) as Film['preset'][]).filter(key => key !== 'approved')
    .map(preset => filmTokens({ ...approvedGlass, preset }) as Record<string, string>);
  expect(new Set(tokens.map(value => value['--film-main-fill'])).size).toBe(7);
  expect(tokens[0]['--film-main-filter']).toBe('blur(4.05px) saturate(112%)');
  expect(tokens[0]['--film-inspector-filter']).toBe('blur(3.00px) saturate(112%)');
  expect(tokens[0]['--film-tool-filter']).toBe('blur(2.10px) saturate(112%)');
  expect(tokens[0]['--film-main-thickness']).toBe('1.35px');
  expect(tokens[0]['--film-tool-thickness']).toBeUndefined();
  expect(tokens[0]['--film-main-fill']).not.toBe(tokens[0]['--film-inspector-fill']);
  const graph = filmGraphTokens(approvedGlass) as Record<string, string>;
  expect(graph['--film-graph-fill']).toMatch(/^rgb\(/);
  expect(graph['--film-graph-softness']).toBe('0.22px');
  const dark = filmTokens({ ...approvedGlass, preset: 'black', transmission: 32 });
  expect(dark).not.toEqual(filmTokens({ ...approvedGlass, preset: 'black' }));
  expect(validFilm({ preset: '__proto__', tint: 'url(https://bad.invalid)', blur: Infinity })).toEqual(approvedGlass);
  expect(validFilm({ tint: '#FF00ff', transmission: 999, density: -12, reflection: 900 }))
    .toMatchObject({ tint: '#FF00ff', transmission: 90, density: 0, reflection: 100 });
});

it('uses visual preset buttons without a dropdown and applies every film without remounting', () => {
  const mounted = vi.fn();
  function Child() { useEffect(() => { mounted(); }, []); return <textarea aria-label="Draft" />; }
  const { container } = render(<WorkspaceFilm projectId="a"><Child /><LiquidFilmSettings /></WorkspaceFilm>);
  const glass = container.firstElementChild as HTMLElement;
  expect(glass.querySelector('select')).toBeNull();
  const draft = screen.getByLabelText('Draft');
  fireEvent.change(draft, { target: { value: 'unsent' } });
  for (const preset of Object.keys(films) as Film['preset'][]) {
    const button = screen.getByRole('button', { name: presetNames[preset] });
    fireEvent.click(button);
    expect(glass.getAttribute('data-liquid-film')).toBe(preset);
    expect(button.getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByLabelText('Draft')).toBe(draft);
    expect((draft as HTMLTextAreaElement).value).toBe('unsent');
  }
  expect(mounted).toHaveBeenCalledOnce();
  fireEvent.change(screen.getByLabelText('Custom tint'), { target: { value: '#fa3456' } });
  fireEvent.change(screen.getByLabelText('Transmission'), { target: { value: '63' } });
  expect(localStorage.getItem(filmPreferenceKey('a'))).toContain('#fa3456');
  expect(screen.getByText('63%')).toBeTruthy();
  fireEvent.click(screen.getByLabelText('Apply to graph'));
  expect(glass.getAttribute('data-film-graph')).toBe('on');
  expect(glass.style.getPropertyValue('--film-graph-fill')).toMatch(/^rgb\(/);
  fireEvent.click(screen.getByLabelText('Reduce transparency'));
  expect(glass.getAttribute('data-reduce-transparency')).toBe('true');
  expect(screen.getByRole('status').textContent).toContain('Optics off');
});

it('never writes an unlisted Project and restores each listed Project on reload', async () => {
  const surface = (projectId: string) => <WorkspaceFilm projectId={projectId}><LiquidFilmSettings /></WorkspaceFilm>;
  const { rerender, unmount } = render(surface(''));
  expect(screen.queryByRole('button', { name: presetNames.smoke })).toBeNull();
  rerender(surface('a'));
  fireEvent.click(screen.getByRole('button', { name: presetNames.solar }));
  rerender(surface('b'));
  expect(screen.getByRole('button', { name: presetNames.smoke }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(screen.getByRole('button', { name: presetNames.clear }));
  unmount();
  render(surface('a'));
  await waitFor(() => expect(screen.getByRole('button', { name: presetNames.solar }).getAttribute('aria-pressed')).toBe('true'));
  fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
  expect(localStorage.getItem(filmPreferenceKey('a'))).toBeNull();
  expect(JSON.parse(localStorage.getItem(filmPreferenceKey('b'))!).preset).toBe('clear');
});

it('resolves Joomla overrides by the matching project digest and handles invalid defaults', async () => {
  vi.stubGlobal('crypto', webcrypto);
  const projectFilms = JSON.stringify({
    ca978112ca1bbdcafac231b39a23dc4da786eff8147c4e72b9807785afee48bb: { preset: 'solar', transmission: 81 },
  });
  expect(await templateFilm('a', { film:'black', projectFilms })).toMatchObject({preset:'solar',transmission:81});
  expect(await templateFilm('b', { film:'black', projectFilms })).toMatchObject({preset:'black'});
  expect(await templateFilm('a', { film:'invalid', projectFilms:'{' })).toEqual(smokeGlass);
});

it('uses the original charcoal on first paint, after host defaults load and on Reset', async () => {
  document.body.dataset.film='approved';
  try {
    const {container}=render(<WorkspaceFilm projectId="a"><LiquidFilmSettings /></WorkspaceFilm>);
    const glass=container.firstElementChild as HTMLElement;
    expect(glass.dataset.liquidFilm).toBe('smoke');
    expect(glass.style.getPropertyValue('--film-main-filter')).toBe('blur(8.10px) saturate(112%)');
    expect(glass.style.getPropertyValue('--film-main-fill')).toContain('rgb(31 31 31 /');
    expect((await templateFilm('a', document.body.dataset)).preset).toBe('smoke');
    expect(screen.getByRole('button',{name:'Dark Blue'})).toBeTruthy();
    fireEvent.click(screen.getByRole('button',{name:'Dark Blue'}));
    expect(glass.dataset.liquidFilm).toBe('approved');
    fireEvent.click(screen.getByRole('button',{name:'Reset'}));
    await waitFor(()=>expect(glass.dataset.liquidFilm).toBe('smoke'));
    expect(localStorage.getItem(filmPreferenceKey('a'))).toBeNull();
  } finally {
    delete document.body.dataset.film;
  }
});

it('discloses a session-only change when browser storage fails', () => {
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('denied'); });
  render(<WorkspaceFilm projectId="a"><LiquidFilmSettings /></WorkspaceFilm>);
  fireEvent.click(screen.getByRole('button', { name: presetNames.black }));
  expect(screen.getByText(/Browser storage unavailable/).textContent).toContain('session');
});

it('shows optics directly and keeps theme colors independent of the film',
  async () => {
    const { container } = render(<WorkspaceFilm projectId="a"><LiquidFilmSettings /></WorkspaceFilm>);
    const glass = container.firstElementChild as HTMLElement;
    expect(container.querySelector('details, summary')).toBeNull();
    for (const label of ['Transmission', 'Density', 'Blur', 'Reflection']) {
      expect(screen.getByLabelText(label)).toBeTruthy();
    }
    fireEvent.click(screen.getByRole('button', { name: 'Aqua Film' }));
    fireEvent.change(screen.getByLabelText('Background'), { target: { value: '#123456' } });
    expect(glass.style.getPropertyValue('--app-surface-base')).toBe('#123456');
    expect(glass.style.getPropertyValue('--app-surface-panel')).toBe(defaultTheme.surface);
    expect(glass.dataset.liquidFilm).toBe('aqua');
    expect(JSON.parse(localStorage.getItem(themePreferenceKey('a'))!)).toMatchObject({ background: '#123456' });
    fireEvent.change(screen.getByLabelText('Primary accent'), { target: { value: '#abcdef' } });
    expect(glass.style.getPropertyValue('--app-accent-primary')).toBe('#abcdef');
    expect(glass.style.getPropertyValue('--app-accent-secondary')).toBe(defaultTheme.secondary);
    fireEvent.change(screen.getByLabelText('Relationships'), { target: { value: '#654321' } });
    fireEvent.change(screen.getByLabelText('Graph paper'), { target: { value: '#223344' } });
    expect(glass.style.getPropertyValue('--app-graph-relationship')).toBe('#654321');
    expect(glass.style.getPropertyValue('--app-graph-paper')).toBe('#223344');
    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
    expect(glass.style.getPropertyValue('--app-surface-base')).toBe('#123456');
    fireEvent.click(screen.getByRole('button', { name: 'Reset colors' }));
    expect(glass.style.getPropertyValue('--app-surface-base')).toBe(defaultTheme.background);
    expect(localStorage.getItem(themePreferenceKey('a'))).toBeNull();
    expect(validTheme({ background: '#123456', primary: 'red', edge: '#ABCDEF' })).toEqual({
      ...defaultTheme, background: '#123456', edge: '#abcdef',
    });
    expect(themeTokens(defaultTheme)['--app-accent-primary']).not.toBe('var(--film-highlight)');
  });
