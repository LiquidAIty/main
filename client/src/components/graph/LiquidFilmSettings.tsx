/**
 * Entity: Application Shell
 * Relationship: Applies the shared Lunar Bioluminescence tokens and the ambient Earth-clock perimeter to the mounted workspace without remounting children.
 * Entity: Projects
 * Relationship: Keeps the active owner-verified Project's film and lunar appearance preferences in one reactive browser store.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type HTMLAttributes } from 'react';
import {
  DESIGN_TOKEN_APPLIED_EVENT, designCssVariables, readDesignTokens,
} from '../../../../../../CodeForest/graph-ui/src/appearance/designSystem';
import {
  defaultFilm, defaultTheme, filmPreferenceKey, filmTokens, readFilm, readTheme,
  resolvedTheme, templateFilm, themePreferenceKey, themeTokens, validFilm, validTheme,
  type Film, type MoonObservation, type Theme,
} from './liquidFilm';
import './liquidFilm.css';

export type AgentActivity = 'idle' | 'running';

type Settings = {
  film: Film; update: (value: Film | null) => void; saved: boolean; temporary: boolean;
  theme: Theme; updateTheme: (value: Theme | null) => void; themeSaved: boolean; themeTemporary: boolean;
  resolvedTheme: Theme; observation: MoonObservation | null;
};
const Appearance = createContext<Settings | null>(null);
export function useLiquidFilmAppearance() { return useContext(Appearance); }

export function WorkspaceFilm({
  projectId, activity = 'idle', observation = null, style, children, ...props
}: HTMLAttributes<HTMLDivElement> & {
  projectId: string; activity?: AgentActivity; observation?: MoonObservation | null;
}) {
  const key = filmPreferenceKey(projectId);
  const themeKey = themePreferenceKey(projectId);
  const [choice, setChoice] = useState(() => ({ key, override: readFilm(key), temporary: false }));
  const [colorChoice, setColorChoice] = useState(() => ({ key: themeKey, override: readTheme(themeKey), temporary: false }));
  const [defaults, setDefaults] = useState({ key: '', film: defaultFilm });
  const [designTokens, setDesignTokens] = useState(() => readDesignTokens());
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
  useEffect(() => {
    const sync = () => setDesignTokens(readDesignTokens());
    window.addEventListener(DESIGN_TOKEN_APPLIED_EVENT, sync);
    window.addEventListener('storage', sync);
    return () => {
      window.removeEventListener(DESIGN_TOKEN_APPLIED_EVENT, sync);
      window.removeEventListener('storage', sync);
    };
  }, []);
  const override = choice.key === key ? choice.override : null;
  const film = override ?? (defaults.key === key ? defaults.film : defaultFilm);
  const themeOverride = colorChoice.key === themeKey ? colorChoice.override : null;
  const theme = themeOverride ?? defaultTheme;
  const activeTheme = useMemo(() => resolvedTheme(theme, observation), [theme, observation]);
  const tokens = useMemo(
    () => ({
      ...filmTokens(film, activeTheme, observation),
      ...themeTokens(activeTheme, observation, film),
      ...designCssVariables(designTokens),
    }),
    [film, activeTheme, observation, designTokens],
  );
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
      theme, resolvedTheme: activeTheme, observation, updateTheme,
      themeSaved: !!themeOverride, themeTemporary: colorChoice.temporary } : null}>
      <div {...props} data-liquid-film="" data-film-edge="application" data-agent-activity={activity}
        data-lunar-mode={theme.mode} data-optical={film.optical ? 'on' : undefined}
        data-reduce-transparency={film.reduced || undefined}
        style={{ ...style, ...tokens }}>
        {children}
      </div>
    </Appearance.Provider>
  );
}
