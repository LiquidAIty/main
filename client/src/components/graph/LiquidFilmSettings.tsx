/**
 * Entity: Application Shell
 * Relationship: Applies the selected atmosphere and Liquid Film tokens to the mounted workspace without remounting graph or chat children.
 * Entity: Projects
 * Relationship: Keeps the active owner-verified Project's film and atmosphere preferences in one reactive browser store.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type HTMLAttributes } from 'react';
import {
  defaultFilm, defaultTheme, filmPreferenceKey, filmTokens, readFilm, readTheme, templateFilm,
  themePreferenceKey, themeTokens, validFilm, validTheme, type Film, type Theme,
} from './liquidFilm';
import './liquidFilm.css';

export type AgentActivity = 'idle' | 'running';

type Settings = {
  film: Film; update: (value: Film | null) => void; saved: boolean; temporary: boolean;
  theme: Theme; updateTheme: (value: Theme | null) => void; themeSaved: boolean; themeTemporary: boolean;
};
const Appearance = createContext<Settings | null>(null);
export function useLiquidFilmAppearance() { return useContext(Appearance); }

export function WorkspaceFilm({
  projectId, activity = 'idle', style, children, ...props
}: HTMLAttributes<HTMLDivElement> & { projectId: string; activity?: AgentActivity }) {
  const key = filmPreferenceKey(projectId);
  const themeKey = themePreferenceKey(projectId);
  const [choice, setChoice] = useState(() => ({ key, override: readFilm(key), temporary: false }));
  const [colorChoice, setColorChoice] = useState(() => ({ key: themeKey, override: readTheme(themeKey), temporary: false }));
  const [defaults, setDefaults] = useState({ key: '', film: defaultFilm });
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
  const film = override ?? (defaults.key === key ? defaults.film : defaultFilm);
  const themeOverride = colorChoice.key === themeKey ? colorChoice.override : null;
  const theme = themeOverride ?? defaultTheme;
  const tokens = useMemo(() => ({ ...filmTokens(film, theme), ...themeTokens(theme) }), [film, theme]);
  const update = useCallback((value: Film | null) => {
    if (!key) return;
    let temporary = false;
    const next = value ? validFilm(value) : null;
    try {
      if (next) localStorage.setItem(key, JSON.stringify(next));
      else localStorage.removeItem(key);
    } catch { temporary = true; }
    setChoice({ key, override: next, temporary });
  }, [key]);
  const updateTheme = useCallback((value: Theme | null) => {
    if (!themeKey) return;
    let temporary = false;
    const next = value ? validTheme(value) : null;
    try {
      if (next) localStorage.setItem(themeKey, JSON.stringify(next));
      else localStorage.removeItem(themeKey);
    } catch { temporary = true; }
    setColorChoice({ key: themeKey, override: next, temporary });
  }, [themeKey]);
  return (
    <Appearance.Provider value={key ? { film, update, saved: !!override, temporary: choice.temporary,
      theme, updateTheme, themeSaved: !!themeOverride, themeTemporary: colorChoice.temporary } : null}>
      <div {...props} data-liquid-film="" data-film-edge="application" data-agent-activity={activity}
        data-reduce-transparency={film.reduced || undefined}
        style={{ ...style, ...tokens }}>
        {children}
      </div>
    </Appearance.Provider>
  );
}
