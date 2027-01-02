/**
 * Entity: Application Shell
 * Relationship: Applies Liquid Film variables to the mounted workspace while keeping graph and chat children independent of preference changes.
 * Entity: Projects
 * Relationship: Lets the current Project's owner adjust the film in Appearance and restore the Joomla template default.
 */
import { createContext, useContext, useEffect, useMemo, useState, type HTMLAttributes } from 'react';
import {
  defaultTheme, smokeGlass, films, filmGraphTokens, filmPreferenceKey, filmSwatch, filmTokens,
  readFilm, readTheme, templateFilm, themePreferenceKey, themeTokens, validFilm, validTheme,
  type Film, type Theme,
} from './liquidFilm';
import './liquidFilm.css';

type Settings = {
  film: Film; update: (value: Film | null) => void; saved: boolean; temporary: boolean;
  theme: Theme; updateTheme: (value: Theme | null) => void; themeSaved: boolean; themeTemporary: boolean;
};
const Appearance = createContext<Settings | null>(null);
export function useLiquidFilmAppearance() { return useContext(Appearance); }

export function WorkspaceFilm({ projectId, style, children, ...props }: HTMLAttributes<HTMLDivElement> & { projectId: string }) {
  const key = filmPreferenceKey(projectId);
  const themeKey = themePreferenceKey(projectId);
  const [choice, setChoice] = useState(() => ({ key, override: readFilm(key), temporary: false }));
  const [colorChoice, setColorChoice] = useState(() => ({ key: themeKey, override: readTheme(themeKey), temporary: false }));
  const [defaults, setDefaults] = useState({ key: '', film: smokeGlass });
  useEffect(() => {
    let current = true;
    void templateFilm(projectId, document.body.dataset).then(film => {
      if (current) setDefaults({ key, film });
    });
    const restore = () => {
      setChoice({ key, override: readFilm(key), temporary: false });
      setColorChoice({ key: themeKey, override: readTheme(themeKey), temporary: false });
    };
    restore();
    const sync = (event: StorageEvent) => {
      if (event.key === key || event.key === themeKey || event.key === null) restore();
    };
    window.addEventListener('storage', sync);
    return () => { current = false; window.removeEventListener('storage', sync); };
  }, [key, themeKey, projectId]);
  const override = choice.key === key ? choice.override : null;
  const film = override ?? (defaults.key === key ? defaults.film : smokeGlass);
  const themeOverride = colorChoice.key === themeKey ? colorChoice.override : null;
  const theme = themeOverride ?? defaultTheme;
  const tokens = useMemo(() => ({ ...filmTokens(film), ...filmGraphTokens(film), ...themeTokens(theme) }), [film, theme]);
  const update = (value: Film | null) => {
    if (!key) return;
    let temporary = false;
    try {
      if (value) localStorage.setItem(key, JSON.stringify(value));
      else localStorage.removeItem(key);
    } catch { temporary = true; }
    setChoice({ key, override: value, temporary });
  };
  const updateTheme = (value: Theme | null) => {
    if (!themeKey) return;
    let temporary = false;
    try {
      if (value) localStorage.setItem(themeKey, JSON.stringify(validTheme(value)));
      else localStorage.removeItem(themeKey);
    } catch { temporary = true; }
    setColorChoice({ key: themeKey, override: value, temporary });
  };
  return (
    <Appearance.Provider value={key ? { film, update, saved: !!override, temporary: choice.temporary,
      theme, updateTheme, themeSaved: !!themeOverride, themeTemporary: colorChoice.temporary } : null}>
      <div {...props} data-liquid-film={film.preset} data-reduce-transparency={film.reduced || undefined}
        data-film-graph={film.graph ? 'on' : 'off'}
        style={{ ...style, ...tokens }}>
        {children}
      </div>
    </Appearance.Provider>
  );
}

export function LiquidFilmSettings() {
  const settings = useContext(Appearance);
  if (!settings) return null;
  const { film, update, saved, temporary, theme, updateTheme, themeSaved, themeTemporary } = settings;
  const change = (delta: Partial<Film>) => update(validFilm({ ...film, ...delta }));
  const choose = (preset: Film['preset']) => change(preset === 'custom' && film.preset !== 'custom'
    ? { preset, tint: filmSwatch(film) }
    : { preset });
  const color = (key: keyof Theme, label: string) => (
    <label className="film-color" key={key}>
      <span>{label}</span>
      <span className="film-color-value">
        <span className="film-color-code">{theme[key].toUpperCase()}</span>
        <input type="color" aria-label={label} value={theme[key]}
          onChange={event => updateTheme(validTheme({ ...theme, [key]: event.currentTarget.value }))} />
      </span>
    </label>
  );
  const range = (key: 'transmission' | 'blur' | 'density' | 'reflection', label: string,
    min: number, max: number, unit: string) => (
      <label className="film-range">
        <span>{label}</span>
        <input aria-label={label} type="range" min={min} max={max} value={film[key]}
          onChange={event => change({ [key]: event.currentTarget.valueAsNumber })}/>
        <output>{film[key]}{unit}</output>
      </label>
    );
  return (
    <fieldset className="film-settings">
      <legend>Appearance</legend>
      <div className="film-presets" role="group" aria-label="Liquid Film">
        {(Object.entries(films) as [Film['preset'], string][]).map(([preset, name]) => (
          <button key={preset} type="button" className="film-preset" aria-pressed={film.preset === preset}
            onClick={() => choose(preset)}>
            <span className="film-swatch" aria-hidden="true"
              style={{ background: preset === 'approved'
                ? 'linear-gradient(145deg, #315a6c, #498da6)'
                : preset === 'custom' ? film.tint : filmSwatch({ preset, tint: film.tint }) }}/>
            <span>{name}</span>
          </button>
        ))}
      </div>
      {film.preset === 'custom' && <label className="film-selector">
        <span>Custom tint</span>
        <span className="film-color">{film.tint.toUpperCase()}
          <input type="color" aria-label="Custom tint" value={film.tint}
            onChange={event => change({ tint: event.currentTarget.value })} />
        </span>
      </label>}
      {film.preset !== 'approved' && !film.reduced && <>
        {range('transmission', 'Transmission', 30, 90, '%')}
        {range('density', 'Density', 0, 40, '')}
        {range('blur', 'Blur', 0, 8, ' px')}
        {range('reflection', 'Reflection', 0, 100, '%')}
      </>}
      {film.preset !== 'approved' && film.reduced && <small className="film-note" role="status">Optics off while transparency is reduced.</small>}
      <div className="film-options">
        <label><input type="checkbox" checked={film.graph}
          onChange={event => change({ graph: event.currentTarget.checked })}/> Apply to graph</label>
        <label><input type="checkbox" checked={film.reduced}
          onChange={event => change({ reduced: event.currentTarget.checked })}/> Reduce transparency</label>
        {saved && <button type="button" title="Use the Project default" onClick={() => update(null)}>Reset</button>}
      </div>
      <div className="theme-settings" role="group" aria-label="Theme colors">
        <div className="film-subhead">Theme colors</div>
        {color('background', 'Background')}
        {color('surface', 'Panel')}
        {color('edge', 'Edges')}
        {color('primary', 'Primary accent')}
        {color('secondary', 'Secondary accent')}
        {color('paper', 'Graph paper')}
        {color('relationship', 'Relationships')}
        {themeSaved && <div className="film-options"><button type="button"
          title="Use the default theme colors" onClick={() => updateTheme(null)}>Reset colors</button></div>}
      </div>
      {temporary && <small role="status">Browser storage unavailable. Changes last for this session.</small>}
      {themeTemporary && <small role="status">Browser storage unavailable. Color changes last for this session.</small>}
    </fieldset>
  );
}
