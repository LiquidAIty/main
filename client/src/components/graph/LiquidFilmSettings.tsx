/**
 * Entity: Application Shell
 * Relationship: Applies Liquid Film variables to the mounted workspace while keeping graph and chat children independent of preference changes.
 * Entity: Projects
 * Relationship: Lets the current Project's owner adjust the film in Appearance and restore the Joomla template default.
 */
import { createContext, useContext, useEffect, useMemo, useState, type HTMLAttributes } from 'react';
import { smokeGlass, films, filmPreferenceKey, filmTokens, readFilm, templateFilm, validFilm, type Film } from './liquidFilm';
import './liquidFilm.css';

type Settings = { film: Film; update: (value: Film | null) => void; saved: boolean; temporary: boolean };
const Appearance = createContext<Settings | null>(null);
export function useLiquidFilmAppearance() { return useContext(Appearance); }

export function WorkspaceFilm({ projectId, style, children, ...props }: HTMLAttributes<HTMLDivElement> & { projectId: string }) {
  const key = filmPreferenceKey(projectId);
  const [choice, setChoice] = useState(() => ({ key, override: readFilm(key), temporary: false }));
  const [defaults, setDefaults] = useState({ key: '', film: smokeGlass });
  useEffect(() => {
    let current = true;
    void templateFilm(projectId, document.body.dataset).then(film => {
      if (current) setDefaults({ key, film });
    });
    const restore = () => setChoice({ key, override: readFilm(key), temporary: false });
    restore();
    const sync = (event: StorageEvent) => { if (event.key === key || event.key === null) restore(); };
    window.addEventListener('storage', sync);
    return () => { current = false; window.removeEventListener('storage', sync); };
  }, [key, projectId]);
  const override = choice.key === key ? choice.override : null;
  const film = override ?? (defaults.key === key ? defaults.film : smokeGlass);
  const tokens = useMemo(() => filmTokens(film), [film]);
  const update = (value: Film | null) => {
    if (!key) return;
    let temporary = false;
    try {
      if (value) localStorage.setItem(key, JSON.stringify(value));
      else localStorage.removeItem(key);
    } catch { temporary = true; }
    setChoice({ key, override: value, temporary });
  };
  return (
    <Appearance.Provider value={key ? { film, update, saved: !!override, temporary: choice.temporary } : null}>
      <div {...props} data-liquid-film={film.preset} data-reduce-transparency={film.reduced || undefined}
        style={{ ...style, ...tokens }}>
        {children}
      </div>
    </Appearance.Provider>
  );
}

export function LiquidFilmSettings() {
  const settings = useContext(Appearance);
  if (!settings) return null;
  const { film, update, saved, temporary } = settings;
  const change = (delta: Partial<Film>) => update(validFilm({ ...film, ...delta }));
  const range = (key: 'transmission' | 'blur' | 'density' | 'reflection', label: string,
    min: number, max: number, unit: string) => (
      <label className="film-range">
        <span>{label}</span>
        <input aria-label={label} type="range" min={min} max={max} value={film[key]}
          onChange={event => change({ [key]: event.currentTarget.valueAsNumber })}/>
        <span>{film[key]}{unit}</span>
      </label>
    );
  return (
    <fieldset className="film-settings">
      <legend>Appearance</legend>
      <label className="film-selector">
        <span>Liquid Film</span>
        <select value={film.preset} onChange={event => change({ preset: event.currentTarget.value as Film['preset'] })}>
          {Object.entries(films).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      {film.preset === 'custom' && <label className="film-selector">
        <span>Custom tint</span>
        <span className="film-color">{film.tint.toUpperCase()}
          <input type="color" aria-label="Custom tint" value={film.tint}
            onChange={event => change({ tint: event.currentTarget.value })} />
        </span>
      </label>}
      {film.preset !== 'approved' && !film.reduced && <>
        {range('transmission', 'Transmission', 30, 90, '%')}
        <details>
          <summary>Optics</summary>
          {range('density', 'Density', 0, 40, '')}
          {range('blur', 'Blur', 0, 8, ' px')}
          {range('reflection', 'Reflection', 0, 100, '%')}
        </details>
      </>}
      <div className="film-options">
        <label><input type="checkbox" checked={film.reduced}
          onChange={event => change({ reduced: event.currentTarget.checked })}/> Reduce transparency</label>
        {saved && <button type="button" title="Use the Project default" onClick={() => update(null)}>Reset</button>}
      </div>
      {temporary && <small role="status">Browser storage unavailable. Changes last for this session.</small>}
    </fieldset>
  );
}
