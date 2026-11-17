/**
 * Entity: Trading
 * Relationship: Runs explicit recent-fit forecasting and read-only saved-study inspection in the established chart while keeping operational per-timeframe settings and acceptance separate from research results.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, ColorType, CrosshairMode, LineSeries, LineStyle, LineType, createChart, type CandlestickData, type IChartApi, type ISeriesApi, type UTCTimestamp, type WhitespaceData } from 'lightweight-charts';
import { applicationFetch } from '../../lib/applicationApi';
import { ForecastOrigin } from './ForecastOrigin';
import { ForecastBands, type GarchShadowPoint } from './ForecastBands';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, INDICATOR_COLORS, SUPERTREND_COLORS, profileStripGeometry, timeframeZones, type ChartContext, type TrendSignal } from './ChartIndicators';

export type ForecastBar = { timestamp: string; availableAfter?: string; open: number | null; high: number | null; low: number | null; close: number | null; volume: number | null; amount?: number | null; valid?: boolean };
type SampleRange = { timestamp: string; min: number; max: number; p10: number; median: number; p90: number };
export type ForecastStep = { timestamp: string; step: number; mean: number; median: number; p10: number; p25: number; p75: number; p90: number;
  meanMedianAbs: number; meanMedianPercent: number; actualClose?: number; meanError?: number; medianError?: number; actualMagnitudeInSigma?: number };
export type ForecastChart = {
  status: string; reason?: string; quality?: string; qualityRule?: string; requestedPaths: number; returnedPaths: number; validPaths: number; excludedPaths: number;
  anchorPrice: number; anchorTimestamp: string; contributingPaths: number; steps: ForecastStep[]; candles?: ForecastBar[];
  meanSource?: string;
  trajectories: { sampleIndex: number; terminalDirection?: 'up' | 'down' | 'unchanged'; points: { timestamp: string; close: number }[] }[];
  haze?: { status: string; mode?: string; reason?: string; originTimestamp: string; originClose: number; points: GarchShadowPoint[] };
  summary?: { terminalMean: number; meanReturnPercent: number; terminalMedian: number; medianReturnPercent: number; pathsAbove: number; pathsBelow: number; pathsUnchanged: number;
    aboveFraction: number; belowFraction: number; meanMedianAvgPercent: number; meanMedianMaxPercent: number;
    volatilityMin?: number; volatilityMax?: number; tendency: string };
  replayMetrics?: { bars: number; meanMae: number; medianMae: number; directionMatches: number; directionComparable: number; directionFlatSteps: number;
    terminalPredictedReturnPercent: number; terminalActualReturnPercent: number; terminalDirectionCorrect: boolean | null; inside80: number; inside50: number; insideGarchDisplay: number | null };
};
export type VolatilityComparison = {
  model?: string; status: string; reason?: string; timeframe?: string; varianceUnits?: string;
  informationCutoff?: string; lastObservedAt?: string; volatilityPercentPerBar?: number[];
  inputCloses?: number; observations?: number; firstObservedAt?: string;
  historyPolicy?: string;
  parameters?: { mean: number; omega: number; alpha: number; beta: number };
  heldOut?: { bars: number; varianceMae: number; constantVarianceMae: number };
};
export type Forecast = {
  kind?: string;
  studySummary?: { studyId: string; arm: string; window: string; split: string; reason?: string; validPaths?: number; requestedPaths?: number };
  studyData?: { actual: ForecastBar[]; indicatorHistory: ForecastBar[] };
  forecastId?: string; status: string; generatedAt: string; cutoff: string; lastObservedAt?: string;
  persistence?: { status: string; reference?: string; reason?: string };
  forwardQuality?: { status: string; reason?: string };
  fitAcceptance?: { rule: string; status: string; reasons?: string[];
    parameters?: { historyLimit: number; temperature: number; topP: number; sampleCount: number; seed: number };
    metrics?: { priceMatches: number; bars: number; priceMae: number; unchangedCloseMae: number; priceTolerance: number } };
  modelRef: string; modelRevision: string; horizon: number; aggregation: string;
  parameters: { historyLimit: number; sampleCount: number; seed: number; temperature?: number; topP?: number; topK?: number; includeVolatility?: boolean; configuration?: string; modelVariant?: string; garchReturns?: number; regressionLookback?: number };
  marketData: { symbol: string; timeframe: string; feed: string; fetchedAt: string };
  history: ForecastBar[]; points: ForecastBar[]; warnings: string[]; diagnostics?: string;
  samplePaths?: { sampleIndex: number; valid: boolean; points: ForecastBar[] }[];
  distribution?: { sampleCount: number; validPathCount: number; invalidPathCount: number; lastObservedClose: number; terminalAbove: number; terminalBelow: number; terminalUnchanged: number; steps: SampleRange[] };
  runtime: { device: string; seconds: number | null };
  observedIndicators?: { lastClose: number; sma20: number | null };
  volatilityComparison?: VolatilityComparison;
  chart?: ForecastChart;
  forecastWindow?: { mode: string; targetBars: number; bridgeBars: number; modelBars: number; firstTarget: string; lastTarget: string; description: string };
  recentReplay?: { status: string; reason?: string; kind?: string; note?: string; forecast?: Forecast; actual?: ForecastBar[] };

};
const NO_ACTUALS: ForecastBar[] = [];
const chartTime = (timestamp: string) => Date.parse(timestamp) / 1000 as UTCTimestamp;
const CHART_LAYERS = { forecast: true, replay: true, garch: true, profile: true, zones: true, poc: true, valueArea: false };
type CandleColors = { up: string; down: string };
export function candleColorOptions(colors: CandleColors) {
  return { upColor: colors.up, downColor: colors.down,
    borderUpColor: colors.up, borderDownColor: colors.down, wickUpColor: colors.up, wickDownColor: colors.down };
}
export function forecastObservedHistory(saved: ForecastBar[], current: ForecastBar[], actual: ForecastBar[]): ForecastBar[] {
  const originalStart = saved.length ? Math.min(...saved.map(row => chartTime(row.timestamp))) : Infinity;
  const originalEnd = saved.length ? chartTime(saved.at(-1)!.timestamp) : -Infinity;
  // Extra observed context may precede a saved input snapshot; never overwrite it or append later prices.
  const rows = new Map([...current.filter(row => chartTime(row.timestamp) < originalStart), ...saved].map(bar => [chartTime(bar.timestamp), bar]));
  // A run owns its input snapshot. Later outcomes enter only through explicit comparison data.
  for (const bar of actual) {
    const time = chartTime(bar.timestamp);
    if (time > originalEnd) rows.set(time, bar);
  }
  return [...rows.entries()].sort(([a], [b]) => a - b).map(([, bar]) => bar);
}
export function observedPriceReadout(saved: ForecastBar[], current: ForecastBar[], actual: ForecastBar[], feed: string, savedFeed = feed) {
  const rows = forecastObservedHistory(saved, current, actual);
  const bar = rows.slice().reverse().find(row => row.valid !== false && [row.open, row.high, row.low, row.close].every(value => value != null && Number.isFinite(value)));
  if (!bar) return null;
  const isSaved = saved.some(row => chartTime(row.timestamp) === chartTime(bar.timestamp));
  const isCurrent = !saved.length && current.some(row => chartTime(row.timestamp) === chartTime(bar.timestamp));
  const source = isSaved ? 'saved input' : isCurrent ? 'market history' : 'saved comparison actuals';
  return { bar, description: `Observed close ${bar.close} (axis ${bar.close!.toFixed(2)}) · ${source} · ${(isCurrent ? feed : savedFeed) || 'feed unavailable'} · bar start ${bar.timestamp}`
    + (bar.availableAfter ? ` · completed ${bar.availableAfter}` : '') + ' · not a live quote' };
}
export function forecastCandleData(bars: ForecastBar[]): (CandlestickData<UTCTimestamp> | WhitespaceData<UTCTimestamp>)[] {
  return bars.map(bar => {
    const time = chartTime(bar.timestamp);
    return bar.valid === false || [bar.open, bar.high, bar.low, bar.close].some(value => value == null || !Number.isFinite(value))
      ? { time } : { time, open: bar.open!, high: bar.high!, low: bar.low!, close: bar.close! };
  });
}

export function garchShadowPoints(forecast?: Forecast | null): GarchShadowPoint[] {
  const volatility = forecast?.volatilityComparison, shadow = forecast?.chart?.haze, origin = forecast?.history.at(-1);
  if (!forecast || !origin || volatility?.status !== 'available' || shadow?.status !== 'available' || shadow.mode !== 'per_step'
    || volatility.timeframe !== forecast.marketData.timeframe || shadow.originTimestamp !== origin.timestamp
    || shadow.originClose !== origin.close || shadow.points.length !== forecast.points.length
    || shadow.points.some((point, index) => point.timestamp !== forecast.points[index].timestamp
      || point.center !== forecast.chart?.steps[index]?.mean
      || ![point.low, point.center, point.high].every(value => Number.isFinite(value) && value > 0)
      || point.low > point.center || point.center > point.high)) return [];
  return shadow.points;
}

export function recentReplayForecast(forecast?: Forecast | null): Forecast | null {
  const replay = forecast?.recentReplay, prediction = replay?.forecast, actual = replay?.actual;
  if (!displayableForecast(forecast) || !forecast || !prediction || !actual || !['available', 'invalid_prediction'].includes(replay!.status)
    || prediction.marketData.symbol !== forecast.marketData.symbol || prediction.marketData.timeframe !== forecast.marketData.timeframe
    || prediction.points.length !== forecast.horizon || actual.length !== forecast.horizon
    || !prediction.history.length || !forecast.history.length
    || chartTime(prediction.history.at(-1)!.timestamp) >= chartTime(actual[0].timestamp)
    || chartTime(actual.at(-1)!.timestamp) !== chartTime(forecast.history.at(-1)!.timestamp)
    || prediction.points.some((point, index) => chartTime(point.timestamp) !== chartTime(actual[index].timestamp))) return null;
  return prediction;
}

export function displayableForecast(forecast?: Forecast | null) {
  return forecast?.fitAcceptance?.rule === 'terminal_wick_trend_v2' && forecast.fitAcceptance.status === 'accepted'
    && forecast.forwardQuality?.status === 'available' && forecast.chart?.status === 'available';
}

type TrendPoint = { timestamp: string; value: number; direction: string };
export function supertrendDrawing(points: TrendPoint[]) {
  const segments: { direction: 'up' | 'down'; data: { time: UTCTimestamp; value: number }[] }[] = [];
  const markers: TrendSignal[] = [];
  let previous: TrendPoint | null = null;
  for (const row of points) {
    if (!Number.isFinite(row.value) || !Number.isFinite(chartTime(row.timestamp)) || !['up', 'down'].includes(row.direction)) {
      previous = null; continue;
    }
    const direction = row.direction as 'up' | 'down';
    if (!previous || previous.direction !== direction) {
      segments.push({ direction, data: [] });
      if (previous) markers.push({ time: chartTime(row.timestamp), price: row.value, direction, text: direction === 'up' ? 'Buy' : 'Sell' });
    }
    segments.at(-1)!.data.push({ time: chartTime(row.timestamp), value: row.value });
    previous = row;
  }
  return { segments, markers };
}

/** Pixel layout only: reserve the profile strip without altering any price or candle. */
export function forecastFitRange(firstIndex: number, lastIndex: number, paneWidth: number, profileVisible = true) {
  const left = firstIndex - .5;
  const rightEdge = (profileVisible ? profileStripGeometry(paneWidth)?.left : paneWidth) ?? paneWidth;
  const barSpacing = Math.max(.5, (rightEdge - 8 + 1) / Math.max(1, lastIndex - left + .9));
  return { from: left, to: left + paneWidth / barSpacing - 1 };
}
export const DEFAULT_VISIBLE_HISTORY: Record<string, number> = { '15Min': 32, '1Hour': 30, '2Hour': 30, '4Hour': 30, '1Day': 30, '1Week': 24 };
export function visibleHistoryStart(history: ForecastBar[], timeframe: string, count = DEFAULT_VISIBLE_HISTORY[timeframe] || 60) {
  return history[Math.max(0, history.length - count)];
}
export function ForecastCandles({ forecast, history: inputHistory = NO_ACTUALS, actual = NO_ACTUALS, context = null, profileMessage = '', loadingHistory = false,
  symbol, timeframe, observedPrice, research = false, visibleHistory = DEFAULT_VISIBLE_HISTORY[timeframe] || 60 }: {
  forecast?: Forecast | null; history?: ForecastBar[]; actual?: ForecastBar[]; symbol: string; timeframe: string;
  observedPrice?: string; context?: ChartContext | null;
  profileMessage?: string; loadingHistory?: boolean; visibleHistory?: number; research?: boolean;
}) {
  forecast = (research && forecast?.kind === 'study') || displayableForecast(forecast) ? forecast : null;
  const layers = CHART_LAYERS;
  const replay = recentReplayForecast(forecast);
  const history = useMemo(() => forecastObservedHistory(replay
    ? [replay.history.at(-1)!, ...forecast!.recentReplay!.actual!, ...forecast!.history] : forecast?.history || [], inputHistory, actual), [forecast, inputHistory, actual, replay]);
  const points = forecast?.points || NO_ACTUALS;
  const identity = [symbol, timeframe, forecast?.forecastId || forecast?.generatedAt || 'current'].join(':');
  const live = useRef({ layers, history, points, forecast, context, loadingHistory, visibleHistory });
  live.current = { layers, history, points, forecast, context, loadingHistory, visibleHistory };
  const container = useRef<HTMLDivElement>(null);
  type Group = { replay: boolean; mean: ISeriesApi<'Line'>; haze: ForecastBands; origin: ForecastOrigin };
  const chart = useRef<{ api: IChartApi; observed: ISeriesApi<'Candlestick'>; forwardCandles: ISeriesApi<'Candlestick'>; groups: Group[];
    trendSegments: ISeriesApi<'Line'>[];
    indicators: ChartIndicators; fitted: boolean; userViewport: boolean } | null>(null);
  const [chartError, setChartError] = useState('');
  const [hover, setHover] = useState('');
  const [viewport, setViewport] = useState({ bars: 0, forward: 0, first: '', last: '' });
  const fit = () => {
    const state = chart.current, data = live.current;
    if (!state || !data.history.length) return;
    const scale = state.api.timeScale(), width = scale.width();
    const endpoint = data.layers.forecast && data.forecast?.chart?.status === 'available' && data.points.length ? data.points.at(-1)! : data.history.at(-1)!;
    const from = scale.timeToIndex(chartTime(visibleHistoryStart(data.history, timeframe, data.visibleHistory).timestamp)), to = scale.timeToIndex(chartTime(endpoint.timestamp));
    if (!width || from == null || to == null) return;
    scale.setVisibleLogicalRange(forecastFitRange(from, to, width, data.layers.profile));
    state.fitted = true;
    state.userViewport = false;
  };
  useEffect(() => {
    if (!container.current) return;
    setChartError(''); setHover('');
    if (typeof window.matchMedia !== 'function') { setChartError('Chart display APIs are unavailable in this browser.'); return; }
    const data = live.current;
    const api = createChart(container.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: '#071519' }, textColor: '#a8b8bd', fontSize: 11, attributionLogo: false },
      grid: { vertLines: { color: '#14292f' }, horzLines: { color: '#14292f' } }, crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: '#3b5157', minimumWidth: 68, scaleMargins: { top: .08, bottom: .08 } },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#3b5157', shiftVisibleRangeOnNewBar: false },
    });
    const line = (color: string, lineWidth: 1 | 2 = 1) => api.addSeries(LineSeries, {
      color, lineWidth, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    const forwardCandles = api.addSeries(CandlestickSeries, { ...candleColorOptions(INDICATOR_COLORS),
      priceLineVisible: false, lastValueVisible: false });
    const groups: Group[] = [true, false].map(isReplay => ({
      replay: isReplay, mean: line('#f2f4f4', 2),
      haze: new ForecastBands([], false, data.layers.profile, 'rgba(181,143,224,.22)', 'rgba(193,158,237,.65)'),
      origin: new ForecastOrigin(null, false),
    }));
    // Actual candles are created last so they remain legible over the replay highlight.
    const observed = api.addSeries(CandlestickSeries, { ...candleColorOptions(OBSERVED_CANDLE_COLORS), priceLineVisible: false, lastValueVisible: true });
    const indicators = new ChartIndicators(data.context, data.layers);
    observed.attachPrimitive(indicators);
    groups.forEach(group => { observed.attachPrimitive(group.haze); observed.attachPrimitive(group.origin); });
    chart.current = { api, observed, forwardCandles, indicators, groups, trendSegments: [], fitted: false, userViewport: false };
    api.timeScale().subscribeVisibleLogicalRangeChange(() => {
      const current = live.current, scale = api.timeScale();
      const right = (current.layers.profile ? profileStripGeometry(scale.width())?.left : scale.width()) ?? scale.width();
      const visible = (row: { timestamp: string }) => {
        const x = scale.timeToCoordinate(chartTime(row.timestamp));
        return x != null && x >= 0 && x < right;
      };
      const actuals = current.history.filter(visible);
      setViewport({ bars: actuals.length, forward: current.layers.forecast ? (current.forecast?.chart?.steps.filter(visible).length || 0) : 0,
        first: actuals[0]?.timestamp || '', last: actuals.at(-1)?.timestamp || '' });
    });
    api.subscribeCrosshairMove(event => {
      if (!event.point || typeof event.time !== 'number') { setHover(''); return; }
      const current = live.current, labels: string[] = [new Date(event.time * 1000).toISOString().replace('.000Z', ' UTC')];
      const strip = current.layers.profile ? profileStripGeometry(api.timeScale().width()) : null;
      if (strip && event.point.x >= strip.left) {
        const price = observed.coordinateToPrice(event.point.y), profile = current.context?.profile;
        const bin = price == null ? null : profile?.bins?.find(row => row.low <= price && price < row.high);
        if (bin) labels.push(`Volume ${bin.volume.toLocaleString(undefined, { maximumFractionDigits: 0 })} · ${bin.low.toFixed(2)}–${bin.high.toFixed(2)}`,
          `Est. up ${bin.upVolume.toFixed(0)} + down ${bin.downVolume.toFixed(0)} · Estimated Δ ${bin.estimatedDelta?.toFixed(0)} · OHLCV, not measured order flow`);
      } else {
        const bar = event.seriesData.get(observed);
        if (bar && 'open' in bar) labels.push(`Actual O ${bar.open.toFixed(2)} H ${bar.high.toFixed(2)} L ${bar.low.toFixed(2)} C ${bar.close.toFixed(2)}`);
        for (const prior of [false, true]) {
          if (!(prior ? current.layers.replay : current.layers.forecast)) continue;
          const record = prior ? recentReplayForecast(current.forecast) : current.forecast, projection = record?.chart;
          const step = projection?.steps.find(row => chartTime(row.timestamp) === event.time);
          if (!step) continue;
          labels.push(`${current.forecast?.kind === 'study' ? 'Research' : prior ? 'Replay' : 'Forward'} · mean ${step.mean.toFixed(4)}`);
          if (prior && current.forecast?.fitAcceptance?.parameters) {
            const { parameters: p, metrics: m } = current.forecast.fitAcceptance;
            labels.push(`Fit: ${p.historyLimit} input · T ${p.temperature} · top-p ${p.topP} · ${p.sampleCount} samples · seed ${p.seed}`);
            if (m) labels.push(`${m.priceMatches}/${m.bars} wick-range matches · allowance ${m.priceTolerance.toFixed(4)} · MAE ${m.priceMae.toFixed(4)} vs flat ${m.unchangedCloseMae.toFixed(4)}`);
          }
          const haze = garchShadowPoints(record).find(row => chartTime(row.timestamp) === event.time);
          if (haze && current.layers.garch) labels.push(`GARCH σ ${haze.volatilityPercentPerBar?.toFixed(3)}% this bar · scale ${haze.low.toFixed(3)}–${haze.high.toFixed(3)}`);
          if (step.actualClose != null) labels.push(`Actual ${step.actualClose.toFixed(4)} · mean error ${step.meanError?.toFixed(4)}`);
        }
        const trend = current.context?.supertrend?.points.find(row => chartTime(row.timestamp) === event.time);
        if (trend) labels.push(`Supertrend ${trend.direction} · ${trend.value.toFixed(4)}`);
        const projected = current.context?.supertrend?.projection?.find(row => chartTime(row.timestamp) === event.time);
        if (projected) labels.push(`Projected Supertrend ${projected.value.toFixed(4)} · derived from Kronos OHLC, not independent`);
        if (current.layers.zones) {
          const price = observed.coordinateToPrice(event.point.y);
          for (const zone of timeframeZones(current.context)) {
            if (price == null || price < zone.low || price > zone.high) continue;
            const field = zone.kind === 'high' ? 'high' : 'low', lower = current.context!.current, higher = current.context!.higher;
            labels.push(`${zone.label} · ${lower.timeframe} ${field} ${lower[field]} (${lower.barsUsed} bars) · ${higher.timeframe} ${field} ${higher[field]} (${higher.barsUsed} bars)`);
          }
        }
      }
      setHover(labels.join(' · '));
    });
    api.timeScale().subscribeSizeChange(() => { if (!chart.current?.userViewport && !live.current.loadingHistory) fit(); });
    return () => { chart.current = null; api.remove(); };
  }, [identity]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    const priorRange = state.api.timeScale().getVisibleLogicalRange(), shouldFit = !state.fitted;
    state.observed.setData(forecastCandleData(history));
    state.forwardCandles.setData(forecastCandleData(forecast?.chart?.status === 'available' ? forecast.chart.candles || [] : []));
    state.groups.forEach(group => {
      const record = group.replay ? replay : forecast, projection = record?.chart;
      const available = projection?.status === 'available';
      const anchor = available ? [{ time: chartTime(projection.anchorTimestamp), value: projection.anchorPrice }] : [];
      group.mean.setData(available ? [...anchor, ...projection.steps.map(step => ({ time: chartTime(step.timestamp), value: step.mean }))] : []);
      group.haze.setData(garchShadowPoints(record));
      group.origin.setData(record?.history.length ? chartTime(record.history.at(-1)!.timestamp) : null);
    });
    if (shouldFit && history.length && !loadingHistory) fit();
    else if (priorRange) state.api.timeScale().setVisibleLogicalRange(priorRange);
  }, [identity, forecast, history, points, loadingHistory]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    state.groups.forEach(group => {
      group.mean.applyOptions({ visible: true });
      group.haze.setOptions(true, true);
      group.origin.setVisible(true);
    });
    const trend = context?.supertrend;
    const rows = trend?.status === 'available' ? trend.points : [];
    const observedTrend = supertrendDrawing(rows);
    const projected = forecast && trend?.projection?.length ? [...rows.slice(-1), ...trend.projection] : [];
    const projectedTrend = supertrendDrawing(projected);
    const segments = [...observedTrend.segments.map(segment => ({ ...segment, style: LineStyle.Solid })),
      ...projectedTrend.segments.map(segment => ({ ...segment, style: LineStyle.Dashed }))];
    // Whitespace does not break a Lightweight Charts line. Each contiguous run owns a real series.
    segments.forEach((segment, index) => {
      const options = { color: SUPERTREND_COLORS[segment.direction], lineWidth: 2 as const, lineStyle: segment.style, lineType: LineType.Simple,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
      const series = state.trendSegments[index] || (state.trendSegments[index] = state.api.addSeries(LineSeries, options));
      series.applyOptions(options); series.setData(segment.data);
    });
    while (state.trendSegments.length > segments.length) state.api.removeSeries(state.trendSegments.pop()!);
    state.indicators.setTrendSignals([...observedTrend.markers, ...projectedTrend.markers.map(marker => ({ ...marker, projected: true }))]);
    state.indicators.setData(context); state.indicators.setOptions(layers);
  }, [context, identity]);
  useEffect(() => { if (chart.current?.fitted) fit(); }, [visibleHistory]);
  return <div className="forecast-price-view">
    <div className="forecast-chart-frame">
      <button type="button" className="forecast-reset" aria-label="Reset view" title="Reset view" onClick={fit}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M6 2H2v4M10 2h4v4M2 10v4h4M14 10v4h-4" /></svg>
      </button>
      {hover && <div className="forecast-hover" aria-label="Chart crosshair">{hover}</div>}
      {layers.profile && profileMessage && <div role="status" className="forecast-profile-status" aria-label="Volume profile status">{profileMessage}</div>}
      <div ref={container} className="kronos-candles" role="region" aria-label="Interactive forecast candle chart"
        data-visible-history={viewport.bars} data-visible-forecast={viewport.forward} data-visible-start={viewport.first} data-visible-end={viewport.last}
        onWheel={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        onPointerDown={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        title={observedPrice || 'No observed price is available for this view.'}
        aria-description={(observedPrice ? observedPrice + '. ' : '') + viewport.bars + ' actual candles and ' + viewport.forward + ' forward targets currently visible. White is the Kronos ensemble mean close, aligned with the blue/amber forward OHLC candles; violet is per-step GARCH, not cumulative uncertainty. Solid green/red Supertrend uses actual candles; its dashed continuation uses Kronos predicted OHLC. Buy and Sell badges mark direction flips.'} />
      {!history.length && <div className="forecast-empty">{loadingHistory ? 'Loading historical candles…' : 'Historical candles unavailable'}</div>}
      {!!history.length && chartError && <span role="alert" className="forecast-error">{chartError}</span>}
    </div>
  </div>;
}

type ModelPreferences = {
  horizon: string; historyLimit: string; garchReturns: string; samples: string;
  temperature: string; topP: string; topK: string; seed: string; modelVariant: 'mini' | 'small' | 'base';
};
type ForecastPreferences = ModelPreferences & {
  paperStartVersion?: string;
  currentWindow: string; higherWindow: string; profileWindow: string; visibleHistory: string;
};
export function forecastDefaults(timeframe: string): ForecastPreferences {
  const paper = ['15Min','1Hour','2Hour','4Hour','1Day'].includes(timeframe);
  return { horizon: ({ '15Min': '32', '1Hour': '12', '2Hour': '12', '4Hour': '18', '1Day': '12', '1Week': '5' })[timeframe] || '5',
    historyLimit: ({ '15Min': '160', '1Hour': '80', '2Hour': '60', '4Hour': '90', '1Day': '40', '1Week': '48' })[timeframe] || '48',
    paperStartVersion: paper ? 'table6_table8_v1' : undefined,
    garchReturns: timeframe === '1Week' ? '200' : '600', samples: paper ? '10' : '16', temperature: '0.6', topP: paper ? '0.90' : '0.75',
    topK: '0', seed: '443', modelVariant: 'mini', visibleHistory: String(DEFAULT_VISIBLE_HISTORY[timeframe] || 60),
    currentWindow: ({ '15Min': '4', '1Hour': '4', '2Hour': '4', '4Hour': '4', '1Day': '5', '1Week': '4' })[timeframe] || '1',
    higherWindow: '1', profileWindow: '48' };
}
function readForecastPreferences(key: string): Record<string, ForecastPreferences> {
  try {
    const saved = JSON.parse(window.localStorage.getItem(key) || '{}');
    const result: Record<string, ForecastPreferences> = {};
    for (const timeframe of ['15Min', '1Hour', '2Hour', '4Hour', '1Day', '1Week']) {
      const value = saved[timeframe], next = forecastDefaults(timeframe);
      if (!value || typeof value !== 'object') continue;
      for (const field of ['horizon', 'historyLimit', 'garchReturns', 'samples', 'temperature', 'topP', 'topK', 'seed',
        'currentWindow', 'higherWindow', 'profileWindow', 'visibleHistory'] as const) {
        if (typeof value[field] === 'string') next[field] = value[field];
      }
      // Explicit owner-authorized one-time replacement of old operational starts; keep model, seed and GARCH.
      if (next.paperStartVersion && value.paperStartVersion !== next.paperStartVersion) {
        const paper = forecastDefaults(timeframe);
        for (const field of ['horizon','historyLimit','temperature','topP','topK','samples'] as const) next[field] = paper[field];
      }
      if (['mini', 'small', 'base'].includes(value.modelVariant)) next.modelVariant = value.modelVariant;
      result[timeframe] = next;
    }
    return result;
  } catch { return {}; }
}

export default function KronosForecastPanel({ projectId, deckId, cardId, symbol, timeframe, marketControls, marketPending = false }: {
  projectId: string; deckId: string; cardId: string; symbol: string; timeframe: string;
  marketControls?: React.ReactNode;
  marketPending?: boolean;
}) {
  // Browser preferences follow the existing local presentation-preference mechanism.
  // They never rewrite a saved forecast or Card. Editable text can remain empty until corrected.
  const preferenceKey = `trading.forecast.${projectId}.${deckId}.${cardId}`;
  const [preferences, setPreferences] = useState(() => ({ key: preferenceKey, frames: readForecastPreferences(preferenceKey) }));
  useEffect(() => { if (preferences.key !== preferenceKey) setPreferences({ key: preferenceKey, frames: readForecastPreferences(preferenceKey) }); }, [preferenceKey]);
  useEffect(() => {
    if (preferences.key === preferenceKey) {
      try { window.localStorage.setItem(preferenceKey, JSON.stringify(preferences.frames)); } catch { /* Edits still work in this session. */ }
    }
  }, [preferenceKey, preferences]);
  const pref = preferences.key === preferenceKey ? preferences.frames[timeframe] || forecastDefaults(timeframe) : forecastDefaults(timeframe);
  const updatePreferences = (patch: Partial<ForecastPreferences> | ((current: ForecastPreferences) => Partial<ForecastPreferences>)) => setPreferences(current => {
    const frames = current.key === preferenceKey ? current.frames : readForecastPreferences(preferenceKey), base = frames[timeframe] || forecastDefaults(timeframe);
    const next = { key: preferenceKey, frames: { ...frames, [timeframe]: { ...base, ...(typeof patch === 'function' ? patch(base) : patch) } } };
    try { window.localStorage.setItem(preferenceKey, JSON.stringify(next.frames)); } catch { setError('Browser preferences could not be saved; this session still uses your edits.'); }
    return next;
  });
  const { horizon, historyLimit, garchReturns, samples, temperature, topP, topK, seed, modelVariant,
    currentWindow, higherWindow, profileWindow, visibleHistory } = pref;
  const updateModel = (patch: Partial<ModelPreferences>) => updatePreferences(patch);
  const setHorizon = (value: string) => updateModel({ horizon: value });
  const setHistoryLimit = (value: string) => updateModel({ historyLimit: value });
  const setSamples = (value: string) => updateModel({ samples: value });
  const setTemperature = (value: string) => updateModel({ temperature: value });
  const setTopP = (value: string) => updateModel({ topP: value });
  const setSeed = (value: string) => updateModel({ seed: value });
  const [history, setHistory] = useState<ForecastBar[]>([]);
  const [historyMarket, setHistoryMarket] = useState('');
  const [historyFeed, setHistoryFeed] = useState('');
  const [historyError, setHistoryError] = useState('');
  const [savedForecast, setForecast] = useState<Forecast | null>(null);
  const [research, setResearch] = useState<Forecast | null>(null);
  const [runs, setRuns] = useState<Forecast[]>([]);
  const [nextOffset, setNextOffset] = useState<number | null>(null);
  const [reviewBusy, setReviewBusy] = useState(false);
  const reviewSerial = useRef(0);
  const activeResearch = research?.kind === 'study' && research.marketData.symbol === symbol && research.marketData.timeframe === timeframe ? research : null;
  const forecast = activeResearch || (displayableForecast(savedForecast) && savedForecast?.marketData.symbol === symbol && savedForecast.marketData.timeframe === timeframe ? savedForecast : null);
  const [chartContext, setChartContext] = useState<{ key: string; data: ChartContext | null; history?: ForecastBar[]; error: string }>({ key: '', data: null, error: '' });
  const [pending, setPending] = useState<{ kind: 'forecast'; symbol: string; timeframe: string } | null>(null);
  const busy = pending !== null;
  const inFlight = useRef(false);
  const [error, setError] = useState('');
  const [fitStatus, setFitStatus] = useState('');
  const [detailPanel, setDetailPanel] = useState<'settings' | null>(null);
  const serial = useRef(0);
  const displayedSymbol = forecast?.marketData.symbol || symbol;
  const displayedTimeframe = forecast?.marketData.timeframe || timeframe;
  const query = new URLSearchParams({ projectId, deckId, cardId }).toString();
  const request = async (url: string, init?: RequestInit) => {
    const response = await applicationFetch(url, { credentials: 'include', ...init });
    const body = await response.json();
    if (!response.ok) throw new Error(body.error || body.detail || 'Forecast request failed');
    return body;
  };
  const loadRuns = async (offset = 0) => {
    const epoch = reviewSerial.current;
    try {
      const body = await request('/api/trading/forecasts?' + query + '&' + new URLSearchParams({ kind: 'study', symbol, timeframe, limit: '100', offset: String(offset) }));
      if (epoch !== reviewSerial.current) return;
      setRuns(current => offset ? [...current, ...(body.forecasts || [])] : body.forecasts || []);
      setNextOffset(body.nextOffset ?? null);
    } catch (error) { if (epoch === reviewSerial.current) setError(error instanceof Error ? error.message : String(error)); }
  };
  const selectRun = async (id: string) => {
    const epoch = ++reviewSerial.current;
    setResearch(null); setError(''); setFitStatus('');
    if (!id) { setReviewBusy(false); return; }
    setReviewBusy(true);
    try {
      const result = await request('/api/trading/forecasts?' + query + '&forecastId=' + encodeURIComponent(id));
      if (epoch !== reviewSerial.current) return;
      if (result.kind !== 'study' || result.marketData?.symbol !== symbol || result.marketData?.timeframe !== timeframe) throw new Error('Study market context does not match this view.');
      setResearch(result);
    } catch (error) { if (epoch === reviewSerial.current) setError(error instanceof Error ? error.message : String(error)); }
    finally { if (epoch === reviewSerial.current) setReviewBusy(false); }
  };
  useEffect(() => {
    const controller = new AbortController();
    serial.current++;
    reviewSerial.current++; setResearch(null); setRuns([]); setNextOffset(null); setReviewBusy(false);
    setHistory([]); setHistoryMarket(''); setHistoryFeed(''); setHistoryError(''); setError(''); setFitStatus('');
    if (savedForecast && (savedForecast.marketData.symbol !== symbol || savedForecast.marketData.timeframe !== timeframe)) { setForecast(null); }
    if (symbol && timeframe) void request('/api/trading/forecast/history?' + query + '&' + new URLSearchParams({ symbol, timeframe }), { signal: controller.signal }).then(body => {
      if (!controller.signal.aborted) { setHistory(body.history); setHistoryMarket(`${symbol}:${timeframe}`); setHistoryFeed(body.feed || ''); if (body.status !== 'available') setHistoryError(body.diagnostics || body.status); }
    }).catch(error => { if (!controller.signal.aborted) setHistoryError(String(error.message)); });
    return () => controller.abort();
  }, [query, symbol, timeframe]);
  useEffect(() => { if (detailPanel === 'settings') void loadRuns(); }, [detailPanel, query, symbol, timeframe]);
  const contextKey = `${symbol}:${timeframe}:${forecast?.forecastId || forecast?.generatedAt || 'current'}:${currentWindow}:${higherWindow}:${profileWindow}`;
  useEffect(() => {
    const controller = new AbortController();
    setChartContext({ key: contextKey, data: null, error: '' });
    if (!forecast && (!history.length || historyMarket !== `${symbol}:${timeframe}`)) return () => controller.abort();
    if (forecast && !forecast.forecastId) {
      setChartContext({ key: contextKey, data: null, error: 'No saved window reference for chart context; forecast OHLC remains available.' });
      return () => controller.abort();
    }
    const params = new URLSearchParams({ symbol, timeframe, context: 'true' });
    if (![currentWindow, higherWindow, profileWindow].every(value => /^\d+$/.test(value) && Number(value) >= 1 && Number(value) <= 400)) return () => controller.abort();
    params.set('currentWindow', currentWindow); params.set('higherWindow', higherWindow); params.set('profileWindow', profileWindow);
    if (forecast?.forecastId) params.set('forecastId', forecast.forecastId);
    else if (history.at(-1)?.availableAfter) params.set('end', history.at(-1)!.availableAfter!);
    void request('/api/trading/forecast/history?' + query + '&' + params, { signal: controller.signal }).then(body => {
      if (!controller.signal.aborted) setChartContext({ key: contextKey, data: body.chartContext || null, history: body.contextHistory,
        error: body.chartContext ? '' : body.diagnostics || 'Chart context unavailable.' });
    }).catch(error => { if (!controller.signal.aborted) setChartContext({ key: contextKey, data: null, error: String(error.message) }); });
    return () => controller.abort();
  }, [query, contextKey, historyMarket]);
  const activeContext = chartContext.key === contextKey ? chartContext.data : null;
  const contextError = chartContext.key === contextKey ? chartContext.error : '';
  const profileMessage = !timeframe ? 'Choose a supported timeframe.' : activeContext?.profile.status === 'available' ? ''
    : activeContext?.profile.reason || contextError || 'Loading volume profile…';
  const act = async (kind: 'forecast', work: (epoch: number) => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    const epoch = serial.current;
    setPending({ kind, symbol, timeframe }); setError(''); setFitStatus('');
    try { await work(epoch); }
    catch (e) { if (serial.current === epoch) { setFitStatus('Forecast unavailable'); setError(e instanceof Error ? e.message : String(e)); } }
    finally { inFlight.current = false; setPending(null); }
  };
  const generate = () => act('forecast', async epoch => {
    reviewSerial.current++; setResearch(null); setReviewBusy(false);
    // Capture this explicit action; the shared service chooses invocation-time completed history.
    const body = { projectId, deckId, cardId, symbol, timeframe, model_variant: modelVariant, horizon: Number(horizon),
      horizon_mode: 'manual', garch_returns: Number(garchReturns), select_recent_fit: true,
      history_limit: Number(historyLimit), sample_count: Number(samples), seed: Number(seed), temperature: Number(temperature),
      top_p: Number(topP), top_k: 0, include_volatility: true, include_replay: true };
    setForecast(null); setHistoryError('');
    const result = await request('/api/trading/forecast', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    if (serial.current !== epoch) return;
    if (result.status === 'recent_fit_unavailable' || result.fitAcceptance?.rule !== 'terminal_wick_trend_v2' || result.fitAcceptance?.status !== 'accepted') {
      setFitStatus('No recent fit'); return;
    }
    if (!['available', 'invalid_prediction'].includes(result.status) || !result.history?.length || !result.points?.length) {
      throw new Error(`${result.diagnostics || result.status || 'No forecast returned'}`);
    }
    if (result.marketData?.symbol !== body.symbol || result.marketData?.timeframe !== body.timeframe) throw new Error('The service returned a different ticker/timeframe; no result was activated.');
    if (result.forwardQuality?.status !== 'available' || result.chart?.status !== 'available' || result.chart?.quality !== 'available') {
      throw new Error(result.forwardQuality?.reason || result.chart?.reason || 'The forward output did not pass existing path-quality checks.');
    }
    setForecast(result);
  });
  const currentHistory = historyMarket === `${symbol}:${timeframe}` ? history : NO_ACTUALS;
  const researchActual = activeResearch?.studyData?.actual || NO_ACTUALS;
  const observedPrice = observedPriceReadout(forecast?.history || [], activeResearch?.studyData?.indicatorHistory || currentHistory, researchActual, historyFeed, forecast?.marketData.feed || '');
  const whole = (value: string, min: number, max = Number.MAX_SAFE_INTEGER) => value.trim() !== ''
    && Number.isInteger(Number(value)) && Number(value) >= min && Number(value) <= max;
  const validSettings = whole(horizon, 1, 64) && whole(historyLimit, 16, 400) && whole(samples, 1, modelVariant === 'mini' ? 64 : 16)
    && whole(garchReturns, 100, 999) && whole(topK, 0, 2147483647)
    && whole(seed, 0, 2147483647)
    && temperature.trim() !== '' && Number.isFinite(Number(temperature)) && Number(temperature) > 0
    && topP.trim() !== '' && Number(topP) > 0 && Number(topP) <= 1;
  const canForecast = !busy && !marketPending && !!symbol && ['1Hour', '2Hour', '4Hour', '1Day', '1Week'].includes(timeframe) && validSettings;
  return <div className="kronos-panel">
    <div className="forecast-topbar" role="group" aria-label="Forecast chart controls">
      {marketControls || <span className="forecast-instrument">{displayedSymbol} · {displayedTimeframe}</span>}
      <button className="forecast-run" disabled={!canForecast} type="button" onClick={() => { if (canForecast) void generate(); }}>{pending?.kind === 'forecast' ? 'Running…' : 'Forecast'}</button>
      <button type="button" aria-expanded={detailPanel === 'settings'} onClick={() => setDetailPanel(value => value === 'settings' ? null : 'settings')}>Settings</button>
    </div>
    {pending && <div role="status" aria-label="Forecast action status" className="forecast-status">{`Checking recent fit, then forecasting ${pending.symbol} · ${pending.timeframe}…`}{pending.symbol !== symbol || pending.timeframe !== timeframe ? ' Result for the previous selection will not replace this chart.' : ''}</div>}
    {fitStatus && !pending && <div role="status" aria-label="Forecast fit status" className="forecast-status" title={error || undefined}>{fitStatus}</div>}
    {!fitStatus && (error || (!forecast && !pending && historyError)) && <div role="alert" className="forecast-error">{error || historyError}</div>}
    {!pending && (forecast || activeContext?.supertrend?.status === 'available') && <div className="forecast-status forecast-status-row" role="status" aria-label="Forecast summary">
      {forecast && <span title={activeResearch ? JSON.stringify(activeResearch.parameters) : undefined}>{activeResearch
        ? `Research · ${activeResearch.studySummary?.split || 'saved'} · ${activeResearch.studySummary?.validPaths ?? 0}/${activeResearch.studySummary?.requestedPaths ?? activeResearch.parameters.sampleCount} valid paths · not live acceptance`
        : `${forecast.history.length} input · ${forecast.horizon} replay / ${forecast.horizon} forward`}</span>}
      {activeContext?.supertrend?.status === 'available' && <span title="Supertrend · ATR 10 · multiplier 3 · completed actual candles only">Supertrend {activeContext.supertrend.direction === 'up' ? '↑' : '↓'}</span>}
      {forecast && !garchShadowPoints(forecast).length && <span title={forecast.volatilityComparison?.reason || forecast.chart?.haze?.reason}>GARCH unavailable</span>}
      {forecast?.persistence?.status === 'unconfirmed' && <span title={forecast.persistence.reason}>Save unconfirmed</span>}
    </div>}
    {reviewBusy && <div role="status" className="forecast-status">Loading saved test…</div>}
    {activeResearch?.studySummary?.reason && <div role="status" className="forecast-status">{activeResearch.studySummary.reason}</div>}
    <ForecastCandles forecast={forecast} research={!!activeResearch} actual={researchActual}
      history={activeResearch?.studyData?.indicatorHistory || (forecast && chartContext.key === contextKey ? chartContext.history || currentHistory : currentHistory)}
      symbol={displayedSymbol} timeframe={displayedTimeframe}
      observedPrice={observedPrice?.description} context={activeContext}
      visibleHistory={whole(visibleHistory, 10, 400) ? Number(visibleHistory) : DEFAULT_VISIBLE_HISTORY[timeframe]}
      profileMessage={profileMessage} loadingHistory={forecast ? chartContext.key !== contextKey || (!chartContext.data && !chartContext.error) : !!timeframe && historyMarket !== `${symbol}:${timeframe}` && !historyError} />
    <footer className="forecast-attribution"><span>{historyFeed || forecast?.marketData.feed || 'Feed unavailable'} · UTC</span>
      <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">Lightweight Charts™ · © 2025 TradingView, Inc.</a>
    </footer>
    {detailPanel && <aside className="forecast-detail forecast-detail-compact" aria-label="Forecast settings">
      <header><strong>Settings</strong><button type="button" aria-label="Close forecast details" onClick={() => setDetailPanel(null)}>×</button></header>
      <div className="forecast-settings">
        <label style={{ gridColumn: '1 / -1' }}>Saved test run<select aria-label="Saved test run" disabled={busy || reviewBusy} value={activeResearch?.forecastId || ''} onChange={event => { void selectRun(event.target.value); }}>
          <option value="">Current forecast</option>
          {runs.map(run => <option key={run.forecastId} value={run.forecastId}>{run.parameters?.modelVariant || run.modelRef} · {run.studySummary?.window || run.cutoff} · L{run.parameters?.historyLimit} T{run.parameters?.temperature} {run.parameters?.topK ? `k${run.parameters.topK}` : `p${run.parameters?.topP}`} N{run.parameters?.sampleCount} seed{run.parameters?.seed} · {run.status}</option>)}
        </select></label>
        {nextOffset != null && <button type="button" onClick={() => { void loadRuns(nextOffset); }}>More saved tests</button>}
      </div>
      <fieldset className="forecast-settings forecast-model-controls" disabled={busy} aria-label="Model settings">
        <label>Model variant<select aria-label="Forecast model" value={modelVariant} onChange={event => updateModel({ modelVariant: event.target.value as ModelPreferences['modelVariant'] })}>
          <option value="mini">Kronos-mini</option><option value="small">Kronos-small</option><option value="base">Kronos-base</option>
        </select></label>
        <label>Kronos input bars<input aria-label="Input lookback" type="number" min={16} max={400} value={historyLimit} onChange={event => setHistoryLimit(event.target.value.replace(/^0+(?=\d)/, ''))} /></label>
        <label title="Editing sets the exact bar count for the next Forecast.">Forecast bars<input aria-label="Forecast length" type="number" min={1} max={64} value={horizon} onChange={event => setHorizon(event.target.value.replace(/^0+(?=\d)/, ''))} /></label>
        <label>Temperature<input aria-label="Forecast temperature" type="number" min={0.01} step="any" value={temperature} onChange={event => setTemperature(event.target.value)} /></label>
        <label>Top-p<input aria-label="Forecast top-p" type="number" min={0.01} max={1} step="any" value={topP} onChange={event => setTopP(event.target.value)} /></label>
        <label title="Disabled during recent fitting; top-p is used.">Top-k<input aria-label="Forecast top-k" type="number" value={0} disabled readOnly /></label>
        <label>Sample paths<input aria-label="Forecast samples" type="number" min={1} max={modelVariant === 'mini' ? 64 : 16} value={samples} onChange={event => setSamples(event.target.value.replace(/^0+(?=\d)/, ''))} /></label>
        <label>Seed<input aria-label="Forecast seed" type="number" min={0} max={2147483647} value={seed} onChange={event => setSeed(event.target.value.replace(/^0+(?=\d)/, ''))} /></label>
        <label>GARCH historical returns<input aria-label="GARCH returns" type="number" min={100} max={999} value={garchReturns} onChange={event => updateModel({ garchReturns: event.target.value.replace(/^0+(?=\d)/, '') })} /></label>
        {!validSettings && <span role="status" className="forecast-settings-note">Check the model input ranges.</span>}
      </fieldset>
    </aside>}
  </div>;
}
