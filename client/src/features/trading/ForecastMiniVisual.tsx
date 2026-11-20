/**
 * Entity: Trading
 * Relationship: Renders compact model-result previews from returned values and aligns realized closes with historical forecast timestamps.
 */
import React from 'react';
import type { ComponentResult } from './ForecastWorkbench';

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);
const percent = (value: number) => `${value > 0 ? '+' : ''}${(value * 100).toFixed(2)}%`;
const width = 64;
const height = 20;

export function inspectForecastCandle(result: ComponentResult, timestamp: number): string | null {
  const native = result.native;
  if (!native) return null;
  const atTime = (point: { timestamp: string }) => Date.parse(point.timestamp) === timestamp;
  const candle = native.candles?.chart?.candles?.find(atTime);
  if (candle && candle.valid !== false && [candle.open,candle.high,candle.low,candle.close].every(finite)) {
    return `O ${candle.open!.toFixed(2)} H ${candle.high!.toFixed(2)} L ${candle.low!.toFixed(2)} C ${candle.close!.toFixed(2)}`;
  }
  const band = native.bands[0]?.find(atTime);
  if (result.task === 'variance' && band && finite(band.high) && finite(band.low)) {
    return `Risk width ${(band.high - band.low).toFixed(2)}`;
  }
  const point = native.lines[0]?.find(atTime);
  if (point && finite(point.value)) return `Price ${point.value.toFixed(2)}`;
  if (result.task === 'return' && Date.parse(result.targets.at(-1) || '') === timestamp && finite(native.levels[0])) {
    return `Endpoint ${native.levels[0].toFixed(2)}`;
  }
  return null;
}

export function forecastRowValue(result?: ComponentResult) {
  if (!result?.native) return '';
  const { normalized, native, task } = result;
  if (task === 'direction' && normalized?.direction) return normalized.direction.replace('_', ' ');
  if (finite(normalized?.predictedReturn)) return percent(normalized.predictedReturn);
  if (task === 'barrier' && Array.isArray(native.value) && native.value.length === 3 && native.value.every(finite)) {
    return ['Lower', 'Upper', 'Neither'][native.value.indexOf(Math.max(...native.value))];
  }
  if (task === 'variance' && finite(normalized?.variance) && normalized.variance >= 0) {
    return `${(Math.sqrt(normalized.variance) * 100).toFixed(2)}%`;
  }
  return native.label;
}

function MiniIcon({ label, color, children }: { label: string; color: string; children: React.ReactNode }) {
  return <svg className="wb-mini-visual" viewBox={`0 0 ${width} ${height}`} role="img" aria-label={label}
    style={{ color }} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">{children}</svg>;
}

function MiniPath({ values, actual, band, label, color }: {
  values: number[]; actual?: (number | null)[]; band?: {low:number;high:number}[]; label: string; color: string;
}) {
  const joined = [...values, ...(actual || []).filter(finite), ...(band || []).flatMap(p=>[p.low,p.high])];
  const low = Math.min(...joined), high = Math.max(...joined);
  const x = (index: number) => values.length === 1 ? width / 2 : 3 + index * (width - 6) / (values.length - 1);
  const y = (value: number) => high === low ? height / 2 : height - 3 - (value - low) * (height - 6) / (high - low);
  const points = values.map((value, index) => `${x(index)},${y(value)}`).join(' ');
  const realized = actual?.flatMap((value, index) => finite(value)
    ? [`${index > 0 && finite(actual[index - 1]) ? 'L' : 'M'}${x(index)},${y(value)}`] : []).join(' ');
  return <MiniIcon label={label} color={color}>
    {band && <polygon points={[...band.map((p,i)=>`${x(i)},${y(p.high)}`),
      ...band.map((p,i)=>`${x(i)},${y(p.low)}`).reverse()].join(' ')} fill="currentColor" fillOpacity=".18" stroke="none" />}
    {realized && <path d={realized} stroke="#cbd5df" strokeDasharray="2 2" />}
    {values.length > 1 ? <polyline points={points} /> : <circle cx={x(0)} cy={y(values[0])} r="2" fill="currentColor" />}
  </MiniIcon>;
}

export function ForecastMiniVisual({ result, color, task: outputType }: { result?: ComponentResult; color: string; task: string }) {
  const neutral = <MiniIcon label={`${outputType} output`} color="#728891">
    {outputType === 'ohlc' ? <path d="M28 3v14m-3-11h6v7h-6zM37 5v12m-3-8h6v4h-6z" /> :
      outputType === 'direction' ? <path d="M32 3v14m-4-10 4-4 4 4m-8 6 4 4 4-4" /> :
      ['variance', 'range', 'quantiles', 'barrier', 'mfe', 'mae'].includes(outputType) ? <path d="M23 6h18m-18 8h18m-9-8v8" /> :
      <path d="M22 10h20" strokeDasharray="2 3" />}
  </MiniIcon>;
  if (!result?.native) return neutral;
  const { native, actual, origin, task, normalized } = result;
  const regime = normalized?.regimeProbabilities;
  if (task === 'direction' && normalized?.direction) {
    const direction = normalized.direction;
    return <MiniIcon label={`Direction ${direction.replace('_', ' ')}${regime?.length ? ', native regime distribution' : ''}`} color={color}>
      {direction === 'BUY' ? <path d="M26 14l6-8 6 8z" fill="currentColor" /> :
        direction === 'SELL' ? <path d="M26 6l6 8 6-8z" fill="currentColor" /> : <path d="M29 10h6" />}
      {regime?.length === 2 && regime.every(v => finite(v) && v >= 0 && v <= 1) &&
        <path d={`M47 17v-${14 * regime[0]}m7 ${14 * regime[0]}v-${14 * regime[1]}`} />}
    </MiniIcon>;
  }
  if (task === 'variance') {
    const variance = native.detail.stepVariance;
    if (Array.isArray(variance) && variance.length && variance.every(v => finite(v) && v >= 0)) {
      return <MiniPath values={variance.map(Math.sqrt)} label="Predicted volatility by bar" color={color} />;
    }
    const band = native.bands[0];
    if (band?.length && band.every(p => finite(p.high) && finite(p.low))) {
      return <MiniPath values={band.map(p => p.high - p.low)} label="Predicted volatility band width" color={color} />;
    }
    if (finite(normalized?.variance)) return <MiniIcon label="Predicted variance" color={color}>
      <path d="M20 6h24M20 14h24M32 6v8" />
    </MiniIcon>;
    return neutral;
  }
  const candles = native.candles?.chart?.candles;
  if (candles?.length && candles.every(bar => bar.valid !== false && [bar.open, bar.high, bar.low, bar.close].every(finite))) {
    const realized = new Map(actual.map(bar => [Date.parse(bar.timestamp), bar.close]));
    const closes = candles.map(bar => realized.get(Date.parse(bar.timestamp)));
    const actuals = closes.filter(finite);
    const low = Math.min(...candles.map(bar => bar.low!), ...actuals);
    const high = Math.max(...candles.map(bar => bar.high!), ...actuals);
    const x = (index: number) => 3 + (index + .5) * (width - 6) / candles.length;
    const y = (value: number) => high === low ? height / 2 : height - 3 - (value - low) * (height - 6) / (high - low);
    const bodyWidth = Math.min(7, (width - 6) / candles.length * .68);
    const realizedPath = closes.flatMap((value, index) => finite(value)
      ? [`${index > 0 && finite(closes[index - 1]) ? 'L' : 'M'}${x(index)},${y(value)}`] : []).join(' ');
    return <MiniIcon label={actuals.length ? 'Forecast candles and realized closes' : 'Forecast candles'} color={color}>
      {realizedPath && <path d={realizedPath} stroke="#cbd5df" strokeDasharray="2 2" />}
      {candles.map((bar, index) => {
        const top = y(Math.max(bar.open!, bar.close!));
        const body = Math.abs(y(bar.open!) - y(bar.close!));
        return <g key={bar.timestamp}>
          <line x1={x(index)} x2={x(index)} y1={y(bar.low!)} y2={y(bar.high!)} strokeWidth="1" />
          {body > 0 ? <rect x={x(index) - bodyWidth / 2} y={top} width={bodyWidth} height={body}
            fill={bar.close! >= bar.open! ? 'currentColor' : '#071519'} strokeWidth="1" />
            : <path d={`M${x(index) - bodyWidth / 2} ${top}h${bodyWidth}`} strokeWidth="1" />}
        </g>;
      })}
    </MiniIcon>;
  }
  const path = native.candles?.chart?.steps.map(p => ({ timestamp: p.timestamp, value: p.mean })) || native.lines[0];
  if (path?.length && path.every(p => finite(p.value))) {
    const prices = new Map(actual.map(bar => [Date.parse(bar.timestamp), bar.close]));
    const matched = path.map(point => prices.get(Date.parse(point.timestamp)) ?? null);
    const compare = matched.some(finite);
    const interval = native.bands[0];
    const band = interval?.length === path.length && interval.every((p,i)=>finite(p.low)&&finite(p.high)&&
      p.low<=p.high&&Date.parse(p.timestamp)===Date.parse(path[i].timestamp)) ? interval : undefined;
    return <MiniPath values={path.map(p => p.value)} actual={compare ? matched : undefined} band={band}
      label={(compare ? 'Forecast path and realized closes' : 'Forecast path')+(band?' with uncertainty band':'')} color={color} />;
  }
  if (task === 'barrier' && native.levels.length >= 2 && finite(origin.close) && native.levels.every(finite)) {
    const low = Math.min(...native.levels), high = Math.max(...native.levels);
    if (high <= low) return null;
    const y = 16 - 12 * Math.max(0, Math.min(1, (origin.close - low) / (high - low)));
    return <MiniIcon label={`Upper and lower barriers, ${forecastRowValue(result)}`} color={color}>
      <path d="M12 4h40M12 16h40" /><circle cx="32" cy={y} r="2.4" fill="currentColor" />
    </MiniIcon>;
  }
  if (task === 'range' && finite(native.value)) return <MiniIcon label="Predicted range width" color={color}>
    <path d="M14 6v8m0-4h36m0-4v8" />
  </MiniIcon>;
  if ((task === 'mfe' || task === 'mae') && finite(origin.close) && finite(native.levels[0])) {
    const left = Math.min(origin.close, native.levels[0]), right = Math.max(origin.close, native.levels[0]);
    return <MiniIcon label={task === 'mfe' ? 'Favorable excursion extent' : 'Adverse excursion extent'} color={color}>
      <path d="M14 6v8m0-4h36m0-4v8" />
      <circle cx={left === right ? 32 : origin.close === left ? 14 : 50} cy="10" r="2.5" fill="currentColor" />
    </MiniIcon>;
  }
  if (task === 'quantiles' && native.levels.length === 3 && native.levels.every(finite)) {
    const [low, median, high] = native.levels;
    if (high >= median && median >= low) return <MiniIcon label="Terminal forecast quantiles" color={color}>
      <path d="M13 6v8m0-4h38m0-4v8" />
      <circle cx={high === low ? 32 : 13 + 38 * (median - low) / (high - low)} cy="10" r="2.5" fill="currentColor" />
    </MiniIcon>;
  }
  if (finite(normalized?.predictedReturn)) {
    const end = normalized.predictedReturn > 0 ? 4 : normalized.predictedReturn < 0 ? 16 : 10;
    return <MiniIcon label="Forecast endpoint" color={color}><path d={`M12 10L52 ${end}`} strokeDasharray="2 3" />
      <circle cx="12" cy="10" r="2" fill="currentColor" /><circle cx="52" cy={end} r="2" fill="currentColor" />
    </MiniIcon>;
  }
  return neutral;
}
