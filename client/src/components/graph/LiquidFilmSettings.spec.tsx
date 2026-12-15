// @vitest-environment jsdom
// Entity: Application Shell
// Relationship: Checks interchangeable film optics, untrusted preset values and the exact original material fallback.
// Entity: Projects
// Relationship: Verifies owner-listed Project isolation, reload, template defaults and storage failures without remounting the workspace.
import { useEffect } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { webcrypto } from 'node:crypto';
import { LiquidFilmSettings, WorkspaceFilm } from './LiquidFilmSettings';
import { approvedGlass, smokeGlass, filmTokens, filmPreferenceKey, films, templateFilm, validFilm, type Film } from './liquidFilm';

afterEach(() => {
  cleanup();
  localStorage.removeItem(filmPreferenceKey('a'));
  localStorage.removeItem(filmPreferenceKey('b'));
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('keeps surface density and blur independent from the selected pigment', () => {
  expect(filmTokens(approvedGlass)).toEqual({});
  const tokens = (Object.keys(films) as Film['preset'][]).filter(key => key !== 'approved')
    .map(preset => filmTokens({ ...approvedGlass, preset }) as Record<string, string>);
  expect(new Set(tokens.map(value => value['--film-main-fill'])).size).toBe(7);
  expect(new Set(tokens.map(value => value['--film-inspector-filter'])).size).toBe(1);
  for (const material of tokens) {
    expect(material['--film-inspector-fill']).toBe(material['--film-main-fill']);
    expect(material['--film-inspector-filter']).toBe(material['--film-main-filter']);
  }
  expect(new Set(tokens.map(value => value['--film-main-fill'].match(/\/ ([.0-9]+)/)?.[1])).size).toBe(1);
  const dark = filmTokens({ ...approvedGlass, preset: 'black', transmission: 32 });
  expect(dark).not.toEqual(filmTokens({ ...approvedGlass, preset: 'black' }));
  expect(validFilm({ preset: '__proto__', tint: 'url(https://bad.invalid)', blur: Infinity })).toEqual(approvedGlass);
  expect(validFilm({ tint: '#FF00ff', transmission: 999, density: -12, reflection: 900 }))
    .toMatchObject({ tint: '#FF00ff', transmission: 90, density: 0, reflection: 100 });
});

it('retains the mounted content and current input while switching every film', () => {
  const mounted = vi.fn();
  function Child() { useEffect(() => { mounted(); }, []); return <textarea aria-label="Draft" />; }
  const { container } = render(<WorkspaceFilm projectId="a"><Child /><LiquidFilmSettings /></WorkspaceFilm>);
  const draft = screen.getByLabelText('Draft');
  fireEvent.change(draft, { target: { value: 'unsent' } });
  for (const preset of ['approved', 'smoke', 'clear', 'black', 'aqua', 'amethyst', 'solar', 'custom']) {
    fireEvent.change(screen.getByLabelText('Liquid Film'), { target: { value: preset } });
    expect(container.firstElementChild?.getAttribute('data-liquid-film')).toBe(preset);
    expect(screen.getByLabelText('Draft')).toBe(draft);
    expect((draft as HTMLTextAreaElement).value).toBe('unsent');
  }
  expect(mounted).toHaveBeenCalledOnce();
  fireEvent.change(screen.getByLabelText('Custom tint'), { target: { value: '#fa3456' } });
  fireEvent.change(screen.getByLabelText('Transmission'), { target: { value: '63' } });
  expect(localStorage.getItem(filmPreferenceKey('a'))).toContain('#fa3456');
  expect(screen.getByText('63%')).toBeTruthy();
  fireEvent.click(screen.getByLabelText('Reduce transparency'));
  expect(container.firstElementChild?.getAttribute('data-reduce-transparency')).toBe('true');
});

it('never writes an unlisted Project and restores each listed Project on reload', async () => {
  const surface = (projectId: string) => <WorkspaceFilm projectId={projectId}><LiquidFilmSettings /></WorkspaceFilm>;
  const { rerender, unmount } = render(surface(''));
  expect(screen.queryByLabelText('Liquid Film')).toBeNull();
  rerender(surface('a'));
  fireEvent.change(screen.getByLabelText('Liquid Film'), { target: { value: 'solar' } });
  rerender(surface('b'));
  expect((screen.getByLabelText('Liquid Film') as HTMLSelectElement).value).toBe('smoke');
  fireEvent.change(screen.getByLabelText('Liquid Film'), { target: { value: 'clear' } });
  unmount();
  render(surface('a'));
  await waitFor(() => expect((screen.getByLabelText('Liquid Film') as HTMLSelectElement).value).toBe('solar'));
  fireEvent.click(screen.getByRole('button', {name: 'Reset'}));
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
    expect(glass.style.getPropertyValue('--film-main-filter')).toBe('blur(6.00px)');
    expect(glass.style.getPropertyValue('--film-main-fill')).toContain('0.6410');
    expect((await templateFilm('a', document.body.dataset)).preset).toBe('smoke');
    for(const role of ['main','inspector']) {
      expect(glass.style.getPropertyValue('--film-'+role+'-fill')).toContain('rgb(31 31 31 /');
    }
    expect(screen.getByRole('option',{name:'Darkblue'})).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Liquid Film'),{target:{value:'approved'}});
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
  fireEvent.change(screen.getByLabelText('Liquid Film'), { target: { value: 'black' } });
  expect(screen.getByRole('status').textContent).toContain('session');
});
