/**
 * Entity: Trading
 * Relationship: Presents a forecast model's result, disclosure, and independent setup and chart controls in a compact row.
 */
import React, { useId, useState } from 'react';
import { forecastPalette } from './ForecastLayers';
import { ForecastMiniVisual } from './ForecastMiniVisual';
import type { ComponentResult } from './ForecastWorkbench';

type Props = {
  name: string; use: string; task: string; color: string; result?: ComponentResult;
  status?: { status: string; message?: string }; inspectedStatus?: { status: string; message?: string }; historical: boolean;
  complete: number; windows: number; failed: number; backtestStarted: boolean;
  selected: boolean; shown: boolean; focused: boolean; canFocus: boolean;
  onSelect: () => void; onShow: () => void; onFocus: () => void; onColor: (color: string) => void;
  children: React.ReactNode; settings: React.ReactNode;
};

export function ForecastModelRow({ name, use, task, color, result, status, inspectedStatus, historical, complete, windows, failed, backtestStarted,
  selected, shown, focused, canFocus, onSelect, onShow, onFocus, onColor, children, settings }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [palette, setPalette] = useState(false);
  const [profile, setProfile] = useState(false);
  const id = useId();
  const title = `${name} ${use}`;
  const failedStatus = status?.status === 'error' || status?.status === 'unavailable';
  const execution = `Forecast ${status?.status || 'not run'}${status?.message ? ' · ' + status.message : ''}`;
  const activeStatus = historical ? inspectedStatus : status;
  const activeLabel = historical
    ? `Backtest ${activeStatus?.status || 'not run'}${activeStatus?.message ? ' · ' + activeStatus.message : ''}`
    : execution;
  const activeFailed = activeStatus?.status === 'error' || activeStatus?.status === 'unavailable';
  return <div className="wb-result" role="group" aria-label={title}>
    <div className="wb-model-row">
      <label className="wb-icon wb-selected" title="Include in the next Run">
        <input type="checkbox" checked={selected} aria-label={`Selected ${title}`} onChange={onSelect} />
      </label>
      <button type="button" className="wb-icon wb-model-color" title="Model color" aria-label={`Model color for ${title}`}
        aria-expanded={palette} aria-controls={id + '-palette'} onClick={() => setPalette(!palette)}>
        <span style={{ background: color }} />
      </button>
      <strong className="wb-model-name" title={`${name} · ${use}`}>{name}<small>{use}</small></strong>
      <span className="wb-mini-slot"><ForecastMiniVisual result={result} color={color} task={task} /></span>
      <span className="wb-model-status" data-status={activeFailed ? 'failed' : activeStatus?.status || 'idle'}
        role="img" aria-label={activeLabel} title={activeLabel} />
      <button type="button" className="wb-icon" title={!result?.native?'No forecast for this view':shown?'Hide forecast':'Show forecast'}
        aria-label={`Show on chart ${title}`} disabled={!result?.native} aria-pressed={shown} onClick={onShow}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M1.5 8S4 4 8 4s6.5 4 6.5 4-2.5 4-6.5 4S1.5 8 1.5 8Z" /><circle cx="8" cy="8" r="1.6" />
          {!shown && <path d="m2 14 12-12" />}
        </svg>
      </button>
      <button type="button" className="wb-icon" title="Model settings" aria-label={`Model settings for ${title}`}
        aria-expanded={profile} aria-controls={id + '-profile'} onClick={() => setProfile(!profile)}>
        <svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2 4h12M2 8h12M2 12h12" />
          <path className="wb-slider-knobs" d="M5 2v4m5 0v4m-4 0v4" /></svg>
      </button>
      <button type="button" className="wb-icon" title={expanded ? 'Collapse details' : 'Expand details'}
        aria-label={`${expanded ? 'Collapse' : 'Expand'} details for ${title}`} aria-expanded={expanded} aria-controls={id}
        onClick={() => setExpanded(!expanded)}>
        <svg viewBox="0 0 16 16" aria-hidden="true" className={expanded ? 'wb-chevron wb-chevron-open' : 'wb-chevron'}>
          <path d="m6 4 4 4-4 4" />
        </svg>
      </button>
      <button type="button" className="wb-icon" title={focused ? 'Exit Focus' : 'Focus this model'}
        aria-label={focused ? `Exit Focus for ${title}` : `Focus this model ${title}`}
        aria-pressed={focused} disabled={!canFocus} onClick={onFocus}>
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <path d="M5 2H2v3m9-3h3v3M2 11v3h3m9-3v3h-3" /><circle cx="8" cy="8" r="2.2" />
        </svg>
      </button>
    </div>
    {palette && <div className="wb-palette" id={id + '-palette'} role="group" aria-label={`Color palette for ${title}`}
      onKeyDown={event => { if (event.key === 'Escape') setPalette(false); }}>
      {forecastPalette.map(([label, value]) => <button key={value} className="wb-icon wb-model-color" type="button"
        title={label} aria-label={`${label} for ${title}`} aria-pressed={color === value}
        onClick={() => { onColor(value); setPalette(false); }}><span style={{ background: value }} /></button>)}
    </div>}
    {profile && <div className="wb-row-details" id={id + '-profile'}>{settings}</div>}
    <div className="wb-row-details" id={id} hidden={!expanded}>{expanded && <>
      <div className={failedStatus ? 'wb-model-error' : undefined}>{execution}</div>
      {windows>0&&<div className={failed ? 'wb-model-error' : undefined}>
        {backtestStarted ? `Backtest ${complete}/${windows} complete${failed ? ` · ${failed} unsuccessful` : ''}` : 'Backtest not run'}
      </div>}
      {children}
    </>}</div>
  </div>;
}
