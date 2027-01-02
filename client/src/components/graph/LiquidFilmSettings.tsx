/**
 * Entity: Application Shell
 * Relationship: Applies the shared Lunar Bioluminescence tokens and the ambient Earth-clock perimeter to the mounted workspace without remounting children.
 * Entity: Projects
 * Relationship: Keeps the active owner-verified Project's film and lunar appearance preferences in one reactive browser store.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type CSSProperties, type HTMLAttributes } from 'react';
import {
  defaultFilm, defaultTheme, derivePerimeterState, filmPreferenceKey, filmTokens, readFilm, readTheme,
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
  projectId, activity = 'idle', observation = null, perimeter = true, style, children, ...props
}: HTMLAttributes<HTMLDivElement> & {
  projectId: string; activity?: AgentActivity; observation?: MoonObservation | null; perimeter?: boolean;
}) {
  const key = filmPreferenceKey(projectId);
  const themeKey = themePreferenceKey(projectId);
  const [choice, setChoice] = useState(() => ({ key, override: readFilm(key), temporary: false }));
  const [colorChoice, setColorChoice] = useState(() => ({ key: themeKey, override: readTheme(themeKey), temporary: false }));
  const [defaults, setDefaults] = useState({ key: '', film: defaultFilm });
  const root = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState({ width: 0, height: 0 });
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
    if (!perimeter) return;
    const node = root.current;
    if (!node) return;
    const measure = () => setViewport(current =>
      current.width === node.clientWidth && current.height === node.clientHeight
        ? current : { width: node.clientWidth, height: node.clientHeight });
    measure();
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(measure);
    observer?.observe(node);
    window.addEventListener('resize', measure);
    return () => { observer?.disconnect(); window.removeEventListener('resize', measure); };
  }, [perimeter]);
  const override = choice.key === key ? choice.override : null;
  const film = override ?? (defaults.key === key ? defaults.film : defaultFilm);
  const themeOverride = colorChoice.key === themeKey ? colorChoice.override : null;
  const theme = themeOverride ?? defaultTheme;
  const activeTheme = useMemo(() => resolvedTheme(theme, observation), [theme, observation]);
  const tokens = useMemo(
    () => ({ ...filmTokens(film, activeTheme, observation), ...themeTokens(activeTheme, observation, film) }),
    [film, activeTheme, observation],
  );
  const perimeterState = perimeter && observation && viewport.width > 0 && viewport.height > 0
    ? derivePerimeterState(observation.dayProgress, viewport.width, viewport.height,
      Math.min(28, viewport.width * 0.025, viewport.height * 0.025))
    : null;
  const clock = perimeterState && observation ? {
    '--app-clock-x': `${(perimeterState.x / viewport.width * 100).toFixed(3)}%`,
    '--app-clock-y': `${(perimeterState.y / viewport.height * 100).toFixed(3)}%`,
    '--app-clock-duration': `${Math.max(1000, (observation.nextAt ?? (observation.now ?? Date.now()) + 120_000) - (observation.now ?? Date.now()))}ms`,
  } as CSSProperties : undefined;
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
      <div ref={root} {...props} data-liquid-film="" data-film-edge="application" data-perimeter={perimeter ? 'on' : undefined} data-agent-activity={activity}
        data-lunar-mode={theme.mode} data-optical={film.optical ? 'on' : undefined}
        data-reduce-transparency={film.reduced || undefined}
        style={{ ...style, ...tokens, ...clock }}>
        {children}
        {perimeter ? <div className="film-frost" aria-hidden="true" /> : null}
        {perimeterState ? <div className="film-perimeter" aria-hidden="true" /> : null}
      </div>
    </Appearance.Provider>
  );
}
