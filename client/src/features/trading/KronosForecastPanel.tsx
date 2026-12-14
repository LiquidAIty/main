/**
 * Entity: Trading
 * Relationship: Synchronizes observed and forecast candles with independent price, volume and statistical studies on one time axis.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, LineType, PriceScaleMode, createChart, type CandlestickData, type IChartApi, type ISeriesApi, type UTCTimestamp, type WhitespaceData } from 'lightweight-charts';
import { attachBotLayers, attachComponentLayers, type ForecastDisplay } from './ForecastLayers';
import type { BotDisplay, Simulation } from './TradingBotPanel';
import type { ComponentResult } from './ForecastWorkbench';
import type { CountCandle } from './CountEvidence';
import { ForecastOrigin } from './ForecastOrigin';
import { chartDefaults, type StudyDisplay } from './IndicatorPanel';
import { ForecastBands, type GarchShadowPoint } from './ForecastBands';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, INDICATOR_COLORS, QUANT_SUPERTREND_COLORS, SUPERTREND_COLORS, profileStripGeometry, timeframeZones,
  type ChartContext, type KronosCandle, type PriceIndicatorPoint, type SupercandleEvidence, type TrendSignal } from './ChartIndicators';

export type ForecastBar = { timestamp: string; availableAfter?: string; open: number | null; high: number | null; low: number | null; close: number | null; volume: number | null; amount?: number | null; valid?: boolean };
type SampleRange = { timestamp: string; min: number; max: number; p10: number; median: number; p90: number };
export type ForecastStep = { timestamp: string; step: number; mean: number; median: number; p10: number; p25: number; p75: number; p90: number;
  meanMedianAbs: number; meanMedianPercent: number; actualClose?: number; meanError?: number; medianError?: number; actualMagnitudeInSigma?: number };
export type ForecastChart = {
  priceIndicators?: PriceIndicatorPoint[];
  status: string; reason?: string; quality?: string; qualityRule?: string; requestedPaths: number; returnedPaths: number; validPaths: number; excludedPaths: number;
  anchorPrice: number; anchorTimestamp: string; contributingPaths: number; steps: ForecastStep[]; candles?: ForecastBar[];
  meanSource?: string;
  trajectories: { sampleIndex: number; terminalDirection?: 'up' | 'down' | 'unchanged'; points: { timestamp: string; close: number }[] }[];
  haze?: { status: string; mode?: string; reason?: string; originTimestamp: string; originClose: number; points: GarchShadowPoint[] };
  summary?: { terminalMean: number; meanReturnPercent: number; terminalMedian: number; medianReturnPercent: number; pathsAbove: number; pathsBelow: number; pathsUnchanged: number;
    aboveFraction: number; belowFraction: number; meanMedianAvgPercent: number; meanMedianMaxPercent: number;
    volatilityMin?: number; volatilityMax?: number; tendency: string };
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
  forecastId?: string; status: string; generatedAt: string; cutoff: string; lastObservedAt?: string;
  persistence?: { status: string; reference?: string; reason?: string };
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
};
const NO_ACTUALS: ForecastBar[] = [];
const chartTime = (timestamp: string) => Date.parse(timestamp) / 1000 as UTCTimestamp;
const CHART_LAYERS = { forecast: true, garch: true, profile: true, zones: true, poc: true, valueArea: false };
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

type TrendPoint = { timestamp: string; value: number; direction: string };
export function macdCrossovers(points: PriceIndicatorPoint[], bars: Map<number, ForecastBar>): TrendSignal[] {
  const signals: TrendSignal[] = [];
  let previous: number | null = null;
  for (const point of points) {
    if (point.macd == null || point.macdSignal == null || !Number.isFinite(point.macd) || !Number.isFinite(point.macdSignal)) {
      previous = null;
      continue;
    }
    const difference = point.macd - point.macdSignal;
    const direction = previous !== null && previous <= 0 && difference > 0 ? 'up'
      : previous !== null && previous >= 0 && difference < 0 ? 'down' : null;
    const time = chartTime(point.timestamp);
    const candle = bars.get(time);
    const price = direction === 'up' ? candle?.low : candle?.high;
    if (direction && price != null && Number.isFinite(price)) {
      signals.push({ time, price, direction, text: direction === 'up' ? 'MACD Buy' : 'MACD Sell', projected: point.projected });
    }
    previous = difference;
  }
  return signals;
}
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
export function forecastFitRange(firstIndex: number, lastIndex: number, paneWidth: number, profileVisible = true, forecastAtWall = false) {
  const left = firstIndex - .5;
  const rightEdge = (profileVisible ? profileStripGeometry(paneWidth)?.left : paneWidth) ?? paneWidth;
  const rightPadding = forecastAtWall ? 2 : 7;
  const lastCandleSpace = forecastAtWall ? .98 : .9;
  const barSpacing = Math.max(.5, (rightEdge - rightPadding) / Math.max(1, lastIndex - left + lastCandleSpace));
  return { from: left, to: left + paneWidth / barSpacing - 1 };
}
export const DEFAULT_VISIBLE_HISTORY: Record<string, number> = { '15Min': 32, '1Hour': 30, '2Hour': 30, '4Hour': 30, '1Day': 30, '1Week': 24 };
export function visibleHistoryStart(history: ForecastBar[], timeframe: string, count = DEFAULT_VISIBLE_HISTORY[timeframe] || 60) {
  return history[Math.max(0, history.length - count)];
}
export function ForecastCandles({ forecast, history: inputHistory = NO_ACTUALS, actual = NO_ACTUALS, context = null, profileMessage = '', loadingHistory = false, priceLevels = 'custom',
  symbol, timeframe, observedPrice, overlays, targets, origin, originLabel, runKey, colors, shownModels, display, onInspectTime, countCandles, onSelectForecastTime, simulation, botDisplay,
  referenceLevels, supercandle, studies=chartDefaults, readings, plainPriceChart = false, visibleHistory = DEFAULT_VISIBLE_HISTORY[timeframe] || 60 }: {
  studies?: StudyDisplay['choices']; readings?: StudyDisplay['output'];
  forecast?: Forecast | null; history?: ForecastBar[]; actual?: ForecastBar[]; symbol: string; timeframe: string;
  observedPrice?: string; context?: ChartContext | null;
  profileMessage?: string; loadingHistory?: boolean; visibleHistory?: number; overlays?: ComponentResult[]; targets?: string[];
  priceLevels?: 'custom'|'evidence'|'both';
  origin?: ForecastBar; originLabel?: string; runKey?: string; colors?: Record<string, string>; shownModels?: Set<string>; display?: ForecastDisplay;
  onInspectTime?: (timestamp: number|null) => void;
  countCandles?: CountCandle[]; onSelectForecastTime?: (timestamp: number) => void;
  simulation?: Simulation; botDisplay?: BotDisplay;
  referenceLevels?: {price:number;title:string;color:string}[];
  plainPriceChart?: boolean;
  supercandle?: SupercandleEvidence | null;
}) {
  const layers = { ...CHART_LAYERS, profile: !plainPriceChart, liquidity: plainPriceChart,
    zones: !plainPriceChart && priceLevels!=='evidence', priceEvidence: !plainPriceChart && priceLevels!=='custom' };
  const showKronos = forecast?.chart?.status === 'available';
  const selectedKronos = plainPriceChart ? overlays?.find(row => row.component.startsWith('kronos-') &&
    row.native?.candles?.chart?.status === 'available' && (!shownModels || shownModels.has(row.component))) : undefined;
  const showVolatility = !plainPriceChart && garchShadowPoints(forecast).length > 0;
  if (!showKronos && !showVolatility) forecast = null;
  const forecastHistory = runKey ? NO_ACTUALS : forecast?.history || NO_ACTUALS;
  const history = useMemo(() => forecastObservedHistory(forecastHistory, inputHistory, actual), [forecastHistory, inputHistory, actual]);
  const points = forecast?.points || NO_ACTUALS;
  const originTime = origin?.timestamp || forecast?.history.at(-1)?.timestamp;
  const cutoffTime = plainPriceChart && (supercandle || targets?.length || selectedKronos) ? originTime : undefined;
  const plottedHistory = useMemo(() => cutoffTime
    ? history.filter(bar => chartTime(bar.timestamp) <= chartTime(cutoffTime))
    : history, [history, cutoffTime]);
  const identity = [symbol, timeframe, runKey || forecast?.forecastId || forecast?.generatedAt || 'current'].join(':');
  const targetWindow = useMemo(() => plainPriceChart ? targets?.slice(0, 7) : targets, [plainPriceChart, targets]);
  const priceIndicators = [selectedKronos?.native?.candles?.chart?.priceIndicators, forecast?.chart?.priceIndicators,
    context?.priceIndicators, readings?.points].find(points => points?.length) ?? [];
  const studyRef = useRef({ readings, studies });
  studyRef.current = { readings, studies };
  const live = useRef({ layers, history, points, forecast, context, priceIndicators, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime });
  live.current = { layers, history, points, forecast, context, priceIndicators, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime };
  const container = useRef<HTMLDivElement>(null);
  type Group = { mean: ISeriesApi<'Line'>; haze: ForecastBands; origin: ForecastOrigin };
  const chart = useRef<{ api: IChartApi; observed: ISeriesApi<'Candlestick'>; forwardCandles: ISeriesApi<'Candlestick'>; group: Group; paths: ISeriesApi<'Line'>[];
    trendSegments: ISeriesApi<'Line'>[];
    count?: ISeriesApi<'Histogram'>;
    indicators: ChartIndicators; fitted: boolean; userViewport: boolean } | null>(null);
  const forecastLayers = useRef<ReturnType<typeof attachComponentLayers>|null>(null);
  const botLayers = useRef<ReturnType<typeof attachBotLayers>|null>(null);
  const [chartError, setChartError] = useState('');
  const [hover, setHover] = useState('');
  const [viewport, setViewport] = useState({ bars: 0, forward: 0, realized: 0, originVisible: false, first: '', last: '' });
  const fit = () => {
    const state = chart.current, data = live.current;
    if (!state || !data.history.length) return;
    const scale = state.api.timeScale(), width = scale.width();
    const endpoint = data.targets?.length ? {timestamp:data.targets.at(-1)!} : data.layers.forecast && data.forecast?.chart?.status === 'available' && data.points.length ? data.points.at(-1)! : data.history.at(-1)!;
    const preOrigin = data.originTime ? data.history.filter(bar => chartTime(bar.timestamp) <= chartTime(data.originTime!)) : data.history;
    const start = visibleHistoryStart(preOrigin.length ? preOrigin : data.history, timeframe, data.visibleHistory);
    const from = scale.timeToIndex(chartTime(start.timestamp)), to = scale.timeToIndex(chartTime(endpoint.timestamp));
    if (!width || from == null || to == null) return;
    scale.setVisibleLogicalRange(forecastFitRange(from, to, width, data.layers.profile,
      data.layers.liquidity && !!data.targets?.length));
    state.fitted = true;
    state.userViewport = false;
  };
  useEffect(() => {
    if (!container.current) return;
    setChartError(''); setHover(''); live.current.onInspectTime?.(null);
    if (typeof window.matchMedia !== 'function') { setChartError('Chart display APIs are unavailable in this browser.'); return; }
    const data = live.current;
    const margin = data.layers.liquidity ? .07 : .08;
    const api = createChart(container.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: '#071519' }, textColor: '#a8b8bd', fontSize: 11, attributionLogo: false },
      grid: { vertLines: { color: '#14292f' }, horzLines: { color: '#14292f' } }, crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { mode: PriceScaleMode.Normal, borderColor: '#3b5157', minimumWidth: 68,
        entireTextOnly: data.layers.liquidity, scaleMargins: { top: margin, bottom: margin } },
      leftPriceScale: { visible: plainPriceChart && studies.volume.visible, borderColor:'#28434b' },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#3b5157', shiftVisibleRangeOnNewBar: false,
        lockVisibleTimeRangeOnResize: true },
    });
    const line = (color: string, lineWidth: 1 | 2 = 1) => api.addSeries(LineSeries, {
      color, lineWidth, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    const forwardCandles = api.addSeries(CandlestickSeries, { ...candleColorOptions(INDICATOR_COLORS),
      priceLineVisible: false, lastValueVisible: false });
    const group: Group = { mean: line('#f2f4f4', 2),
      haze: new ForecastBands([], true, data.layers.profile, 'rgba(181,143,224,.22)', 'rgba(193,158,237,.65)'),
      origin: new ForecastOrigin(null),
    };
    const observed = api.addSeries(CandlestickSeries, { ...candleColorOptions(OBSERVED_CANDLE_COLORS), priceLineVisible: false, lastValueVisible: true });
    const indicators = new ChartIndicators(data.context, data.layers);
    observed.attachPrimitive(indicators);
    observed.attachPrimitive(group.haze); observed.attachPrimitive(group.origin);
    const instance = { api, observed, forwardCandles, indicators, group, paths: [], trendSegments: [], fitted: false, userViewport: false } as NonNullable<typeof chart.current>;
    chart.current = instance;
    let pendingFit = 0;
    let corrected = false;
    api.timeScale().subscribeVisibleLogicalRangeChange(() => {
      const current = live.current, scale = api.timeScale();
      const right = (current.layers.profile ? profileStripGeometry(scale.width())?.left : scale.width()) ?? scale.width();
      const visible = (row: { timestamp: string }) => {
        const x = scale.timeToCoordinate(chartTime(row.timestamp));
        return x != null && x >= 0 && x < right;
      };
      const actuals = current.history.filter(visible);
      const future = current.targets?.map(timestamp => ({ timestamp })) || current.forecast?.chart?.steps || [];
      const forward = future.filter(visible).length;
      const originVisible = !!current.originTime && visible({ timestamp: current.originTime });
      setViewport({ bars: actuals.length, forward, realized: current.actual.filter(visible).length, originVisible,
        first: actuals[0]?.timestamp || '', last: actuals.at(-1)?.timestamp || '' });
      // Lightweight Charts applies its target range on a paint. A new series or
      // axis resize can land in that same paint, so verify the first settled fit.
      if (current.targets?.length && !current.loadingHistory && !instance.userViewport && !corrected && !pendingFit) {
        pendingFit = requestAnimationFrame(() => {
          pendingFit = requestAnimationFrame(() => {
            pendingFit = 0;
            corrected = true;
            if (chart.current !== instance || instance.userViewport) return;
            const settled = live.current;
            if ((settled.originTime && !visible({ timestamp: settled.originTime })) ||
              settled.targets?.some(timestamp => !visible({ timestamp }))) fit();
          });
        });
      }
    });
    api.subscribeCrosshairMove(event => {
      if (!event.point || typeof event.time !== 'number') { setHover(''); live.current.onInspectTime?.(null); return; }
      const current = live.current, labels: string[] = [new Date(event.time * 1000).toISOString().replace('.000Z', ' UTC')];
      if (current.layers.liquidity) {
        const outcome = current.actual.find(bar => chartTime(bar.timestamp) === event.time);
        const detail = event.paneIndex ? '' : indicators.inspect(event.time, event.point.x, event.point.y);
        const data=studyRef.current;
        const idx=data.readings?.points.findIndex(point=>chartTime(point.timestamp)===event.time) ?? -1;
        const extras=data.readings?.lines.flatMap(row=>{
          const value=row.values[idx];
          return value==null ? [] : [row.name+' '+value.toLocaleString('en-US',{maximumFractionDigits:5})];
        }) || [];
        const volume=current.history.find(bar=>chartTime(bar.timestamp)===event.time)?.volume;
        const realized = outcome?.close != null ? 'Realized close ' + observed.priceFormatter().format(outcome.close) : '';
        const study = current.priceIndicators.find(row => chartTime(row.timestamp) === event.time);
        const stats = study && [
          study.projected ? 'Projected indicators' : 'Observed indicators',
          data.studies.ema.visible && data.studies.ema.length===9 && study.ema9 != null ? `EMA 9 ${study.ema9.toFixed(2)}` : '',
          data.studies.macd.visible && study.macd != null && study.macdSignal != null ? `MACD ${study.macd.toFixed(2)} / signal ${study.macdSignal.toFixed(2)}` : '',
          data.studies.composite.visible && study.bollingerMacdMean != null ? `Normalized Bollinger/MACD average ${study.bollingerMacdMean.toFixed(2)}` : '',
          data.studies.anchored.visible && study.vwap != null ? `Swing-anchored VWAP ${study.vwap.toFixed(2)}` : '',
          data.studies.volatility.visible && study.bollingerWidthChange != null ? `Band width change ${study.bollingerWidthChange.toFixed(3)}` : '',
          data.studies.bands.visible && data.studies.bands.length===20 && data.studies.bands.multiplier===2 && study.bollingerUpper!=null
            ? `Price bands ${study.bollingerLower?.toFixed(2)}–${study.bollingerUpper.toFixed(2)}` : '',
        ].filter(Boolean).join(' · ');
        setHover([detail, realized, !study?.projected && (!current.originTime || event.time<=chartTime(current.originTime)) && data.studies.volume.visible && volume!=null
          ? 'Volume '+volume.toLocaleString('en-US') : '',...extras,stats].filter(Boolean).join(' · '));
        const timestamp = event.time * 1000;
        current.onInspectTime?.(current.targets?.some(target => Date.parse(target) === timestamp) ? timestamp : null);
        return;
      }
      const strip = current.layers.profile ? profileStripGeometry(api.timeScale().width()) : null;
      if (strip && event.point.x >= strip.left) {
        current.onInspectTime?.(null);
        const price = observed.coordinateToPrice(event.point.y), profile = current.context?.profile;
        const bin = price == null ? null : profile?.bins?.find(row => row.low <= price && price < row.high);
        if (bin) labels.push(`Volume ${bin.volume.toLocaleString(undefined, { maximumFractionDigits: 0 })} · ${bin.low.toFixed(2)}–${bin.high.toFixed(2)}`,
          `Est. up ${bin.upVolume.toFixed(0)} + down ${bin.downVolume.toFixed(0)} · Estimated Δ ${bin.estimatedDelta?.toFixed(0)} · OHLCV, not measured order flow`);
      } else {
        const timestamp = event.time * 1000;
        current.onInspectTime?.(current.targets?.some(target => Date.parse(target) === timestamp) ? timestamp : null);
        const count = current.countCandles?.find(item => chartTime(item.target) === event.time);
        if (count) labels.push(count.count == null ? 'Count unavailable' : 'Count ' + count.count.toFixed(3));
        const bar = event.seriesData.get(observed);
        if (bar && 'open' in bar) {
          const realized = current.originTime && event.time > chartTime(current.originTime);
          labels.push(`${realized ? 'Realized' : 'Observed'} O ${bar.open.toFixed(2)} H ${bar.high.toFixed(2)} L ${bar.low.toFixed(2)} C ${bar.close.toFixed(2)}`);
        }
        const step = current.forecast?.chart?.steps.find(row => chartTime(row.timestamp) === event.time);
        if (step) {
          if (current.showKronos) labels.push(`Forecast mean ${step.mean.toFixed(4)}`);
          const haze = garchShadowPoints(current.forecast).find(row => chartTime(row.timestamp) === event.time);
          if (haze && current.showVolatility) labels.push(`GARCH σ ${haze.volatilityPercentPerBar?.toFixed(3)}% this bar`);
        }
        const trend = current.context?.supertrend?.points.find(row => chartTime(row.timestamp) === event.time);
        if (trend) labels.push(`Supertrend ${trend.direction} · ${trend.value.toFixed(4)}`);
        const projected = current.context?.supertrend?.projection?.find(row => chartTime(row.timestamp) === event.time);
        if (projected && current.showKronos) labels.push(`Projected Supertrend ${projected.value.toFixed(4)} · derived from Kronos OHLC`);
        if (current.layers.zones) {
          const price = observed.coordinateToPrice(event.point.y);
          for (const zone of timeframeZones(current.context)) {
            if (price == null || price < zone.low || price > zone.high) continue;
            const field = zone.kind === 'high' ? 'high' : 'low', lower = current.context!.current, higher = current.context!.higher;
            labels.push(`${zone.label} · ${lower.timeframe} ${field} ${lower[field]} (${lower.barsUsed} bars) · ${higher.timeframe} ${field} ${higher[field]} (${higher.barsUsed} bars)`);
          }
        }
        if (current.layers.priceEvidence) {
          const evidence = current.context?.marketEvidence;
          const levels = [...(current.context?.priceEvidence?.levels || []), ...(evidence?.options?.levels || [])];
          for (const level of levels) {
            const y = observed.priceToCoordinate(level.price);
            if (y != null && Math.abs(event.point.y-y)<=5) {
              labels.push(`${level.label} · ${level.price.toFixed(2)} · ${level.openInterest!=null?
                level.openInterest.toLocaleString()+' published contracts':'estimated volume allocation'}`);
              if (level.grossGammaUsdPer1pct!=null) {
                labels.push(`Indicative gross gamma $${Math.round(level.grossGammaUsdPer1pct).toLocaleString()} per 1% move`);
              }
            }
          }
          const tape=evidence?.tape;
          if (tape?.start && Date.parse(tape.start)===timestamp && tape.delta!=null) {
            labels.push(`Inferred Delta ${tape.delta.toLocaleString()} · ${((tape.classifiedShare||0)*100).toFixed(0)}% of volume classified`);
          }
        }
      }
      setHover(labels.join(' · '));
    });
    api.subscribeClick(event => {
      if (typeof event.time !== 'number') return;
      const timestamp = event.time * 1000;
      const current = live.current;
      if (current.countCandles?.some(item => Date.parse(item.target) === timestamp)) {
        current.onSelectForecastTime?.(timestamp);
      }
    });
    api.timeScale().subscribeSizeChange(() => { if (!instance.fitted && !live.current.loadingHistory) fit(); });
    return () => { if (pendingFit) cancelAnimationFrame(pendingFit); chart.current = null; api.remove(); };
  }, [identity]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    if (!countCandles?.length) {
      if (state.count) state.api.removeSeries(state.count);
      state.count = undefined;
      return;
    }
    if (!state.count) {
      state.count = state.api.addSeries(HistogramSeries, {
        title: 'Count', base: 0, priceLineVisible: false, lastValueVisible: false,
        priceFormat: { type: 'price', precision: 2, minMove: .01 },
      }, 1);
      state.api.panes()[1]?.setStretchFactor(.28);
    }
    state.count.setData(countCandles.map(item => item.count == null ? { time: chartTime(item.target) }
      : { time: chartTime(item.target), value: item.count, color: item.count < 0 ? '#cb697f' : item.count > 0 ? '#59b9a6' : '#82949a' }));
  }, [identity, countCandles]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    const priorRange = state.api.timeScale().getVisibleLogicalRange(), shouldFit = !state.fitted;
    state.observed.setData(forecastCandleData(plottedHistory));
    state.forwardCandles.setData(showKronos && !plainPriceChart ? forecastCandleData(forecast?.chart?.candles || [])
      : targetWindow?.map(t => ({time:chartTime(t)})) || (showVolatility ? points.map(row => ({ time: chartTime(row.timestamp) })) : []));
    const projection = forecast?.chart;
    const available = showKronos && projection?.status === 'available';
    const anchor = available ? [{ time: chartTime(projection.anchorTimestamp), value: projection.anchorPrice }] : [];
    const { group } = state;
    group.mean.setData(available && !plainPriceChart ? [...anchor, ...projection.steps.map(step => ({ time: chartTime(step.timestamp), value: step.mean }))] : []);
    group.haze.setData(showVolatility ? garchShadowPoints(forecast) : []);
    group.origin.setData(!plainPriceChart && originTime ? chartTime(originTime) : null, originLabel);
    const trajectories = available && !plainPriceChart ? projection.trajectories || [] : [];
    trajectories.forEach((path, index) => {
      const series = state.paths[index] || (state.paths[index] = state.api.addSeries(LineSeries, {
        lineWidth: 1, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      }));
      series.applyOptions({ color: path.terminalDirection === 'down' ? 'rgba(229,173,54,.26)' : path.terminalDirection === 'up' ? 'rgba(110,197,204,.26)' : 'rgba(168,184,189,.2)' });
      series.setData([...anchor, ...path.points.map(point => ({ time: chartTime(point.timestamp), value: point.close }))]);
    });
    while (state.paths.length > trajectories.length) state.api.removeSeries(state.paths.pop()!);
    group.mean.setSeriesOrder(state.paths.length + state.trendSegments.length + 2);
    if (shouldFit && history.length && !loadingHistory) fit();
    else if (priorRange) state.api.timeScale().setVisibleLogicalRange(priorRange);
  }, [identity, forecast, history, plottedHistory, points, targetWindow, originTime, originLabel, loadingHistory, showKronos, showVolatility, plainPriceChart]);
  useEffect(() => {
    const instance = chart.current;
    if (!instance || !overlays || plainPriceChart) return;
    const scale = instance.api.timeScale();
    const range = scale.getVisibleLogicalRange();
    const attached = attachComponentLayers(instance.api, instance.observed, overlays);
    forecastLayers.current = attached;
    if (range) scale.setVisibleLogicalRange(range);
    return () => {
      if (forecastLayers.current === attached) forecastLayers.current = null;
      if (chart.current !== instance) return;
      const previousRange = scale.getVisibleLogicalRange();
      attached.detach();
      if (previousRange) scale.setVisibleLogicalRange(previousRange);
    };
  }, [identity, overlays, plainPriceChart]);
  useEffect(() => {
    const visible = new Set(shownModels ?? overlays?.map(result=>result.component));
    if (plainPriceChart) for (const row of overlays ?? []) {
      if (row.task==='variance'||row.component.startsWith('kronos-')) visible.delete(row.component);
    }
    forecastLayers.current?.update(visible, colors, display);
  }, [identity, shownModels, overlays, colors, display, plainPriceChart]);
  useEffect(() => {
    const instance = chart.current;
    if (!instance || !simulation) return;
    const scale = instance.api.timeScale();
    const range = scale.getVisibleLogicalRange();
    const plottedSimulation = cutoffTime ? {
      ...simulation,
      actual: simulation.actual.filter(bar => chartTime(bar.timestamp) <= chartTime(cutoffTime)),
    } : simulation;
    const attached = attachBotLayers(instance.api, instance.observed, plottedSimulation, symbol);
    botLayers.current = attached;
    if (range) scale.setVisibleLogicalRange(range);
    return () => {
      botLayers.current = null;
      if (chart.current !== instance) return;
      const previousRange = scale.getVisibleLogicalRange();
      attached.detach();
      if (previousRange) scale.setVisibleLogicalRange(previousRange);
    };
  }, [identity, simulation, symbol, cutoffTime]);
  useEffect(() => {
    if (botDisplay) botLayers.current?.update(botDisplay);
  }, [identity, simulation, botDisplay]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    if (plainPriceChart) {
      const projection = selectedKronos?.native?.candles?.chart ?? forecast?.chart;
      const points = priceIndicators;
      const observed = new Map(plottedHistory.map(bar => [chartTime(bar.timestamp), bar]));
      const projected = new Map((projection?.candles ?? []).slice(0, 7).map(bar => [chartTime(bar.timestamp), bar]));
      const past = points.filter(point => !point.projected && observed.has(chartTime(point.timestamp)));
      const future = points.filter(point => point.projected && projected.has(chartTime(point.timestamp)));
      const active: (ISeriesApi<'Line'> | ISeriesApi<'Histogram'>)[] = [];
      const lower = (key: string) => studies[key].pane === 'lower';
      const enabled = (key:string) => studies[key].visible;
      const rows = plottedHistory.filter(bar => observed.has(chartTime(bar.timestamp)));
      const lowerPresent = Object.values(studies).some(opt=>opt.visible && opt.pane==='lower');
      if (enabled('volume')) {
        const bars = state.api.addSeries(HistogramSeries, {
          priceScaleId:'left', priceFormat:{ type:'volume' }, lastValueVisible:false, priceLineVisible:false, base:0,
        }, 1);
        active.push(bars);
        bars.setData(rows.map(bar=>bar.volume == null || bar.open == null || bar.close == null || bar.valid === false
          ? {time:chartTime(bar.timestamp)} : {time:chartTime(bar.timestamp), value:bar.volume,
            color:bar.close>=bar.open?'#279969bb':'#dc5858bb'}));
        state.api.priceScale('left',1).applyOptions({visible:true, borderColor:'#28434b',
          scaleMargins:{top:.24,bottom:.04}});
      }
      function line(key:string, color:string, dashed:boolean, values:{time:UTCTimestamp;value?:number}[], width:1|2|3=1) {
        const pane = lower(key) ? 1 : 0;
        const scale = !pane ? 'right' : key==='volume' ? 'left' : 'study-'+key;
        const series = state!.api.addSeries(LineSeries, { color, lineWidth:width, priceScaleId:scale,
          lineStyle:dashed?LineStyle.Dashed:LineStyle.Solid, priceLineVisible:false, lastValueVisible:false,
          crosshairMarkerVisible:false, ...(pane ? {} : {autoscaleInfoProvider:()=>null}) },pane);
        active.push(series);
        series.setData(values.map(({time,value})=>value==null?{time}:{time,value}));
      }
      for (const [part, projectedPart] of [[past,false],[future,true]] as const) {
        if (!part.length) continue;
        const values = projectedPart ? [...past.slice(-1), ...part] : part;
        const field = (key:string, name:keyof PriceIndicatorPoint, width:1|2|3, color=studies[key].color) => {
          if (!enabled(key)) return;
          line(key,color,projectedPart,values.map(point=>{
            const value=point[name];
            return {time:chartTime(point.timestamp),value:typeof value==='number'?value:undefined};
          }),width);
        };
        if (studies.ema.length===9) field('ema','ema9',2);
        field('composite','bollingerMacdMeanPrice',1);
        field('anchored','vwap',3);
        field('macd','macd',2);
        field('macd','macdSignal',2,'#65b9e8');
        if (studies.bands.length===20 && studies.bands.multiplier===2) {
          field('bands','bollingerUpper',1);
          field('bands','bollingerMiddle',1,studies.bands.color==='#8db5d0'?'#7199b6':studies.bands.color);
          field('bands','bollingerLower',1);
        }
      }
      for (const reading of readings?.lines || []) {
        if (!reading.values.length || !enabled(reading.id)) continue;
        const values = readings!.points.flatMap((point,i) => {
          const time=chartTime(point.timestamp);
          return observed.has(time) ? [{time,value:reading.values[i]??undefined}] : [];
        });
        line(reading.id,studies[reading.id].color,false,values,reading.id==='bands'?1:2);
      }
      if (enabled('volatility')) {
        const events = state.api.addSeries(LineSeries,{priceScaleId:'width-change',lineVisible:false,
          pointMarkersVisible:true,pointMarkersRadius:2,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false},1);
        active.push(events);
        events.setData(past.flatMap(point=>{
          const delta=point.bollingerWidthChange;
          if (!delta) return [];
          return [{time:chartTime(point.timestamp), value:1, color:delta>0?studies.volatility.color:'#ffdc59'}];
        }));
        events.priceScale().applyOptions({scaleMargins:{top:.025,bottom:.88}});
      }
      if (lowerPresent) state.api.panes()[1]?.setStretchFactor(.52);
      const crosses = enabled('macd') ? macdCrossovers([...past,...future],new Map([...observed,...projected])) : [];
      state.indicators.setTrendSignals(crosses);
      const pivot = readings?.points.at(-1)?.vwapAnchorTimestamp ?? past.at(-1)?.vwapAnchorTimestamp;
      state.indicators.setAnchor(enabled('anchored') && !lower('anchored') && pivot ? observed.get(chartTime(pivot)) : undefined,
        studies.anchored.color);
      state.indicators.setData(context);
      state.indicators.setOptions(layers);
      return () => { if (chart.current === state) for (const series of active.reverse()) state.api.removeSeries(series); };
    }
    const trend = context?.supertrend;
    // Indicator context can have a longer warm-up than the forecast result. Adding
    // its extra dates to the chart would shift the logical indices of the candles.
    const observedBars = new Map(history.map(bar => [chartTime(bar.timestamp), bar]));
    const rows = trend?.status === 'available' ? trend.points.filter(point => observedBars.has(chartTime(point.timestamp))) : [];
    const observedTrend = supertrendDrawing(rows);
    const projected = !plainPriceChart && showKronos && trend?.projection?.length ? [...rows.slice(-1), ...trend.projection] : [];
    const projectedTrend = supertrendDrawing(projected);
    const segments = [...observedTrend.segments.map(segment => ({ ...segment, style: LineStyle.Solid })),
      ...projectedTrend.segments.map(segment => ({ ...segment, style: LineStyle.Dashed }))];
    // Whitespace does not break a Lightweight Charts line. Each contiguous run owns a real series.
    segments.forEach((segment, index) => {
      const colors = plainPriceChart ? QUANT_SUPERTREND_COLORS : SUPERTREND_COLORS;
      const options = { color: colors[segment.direction], lineWidth: plainPriceChart ? 1 as const : 2 as const,
        lineStyle: segment.style, lineType: plainPriceChart ? LineType.WithSteps : LineType.Simple,
        priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
      const series = state.trendSegments[index] || (state.trendSegments[index] = state.api.addSeries(LineSeries, options));
      series.applyOptions(options); series.setData(segment.data);
    });
    while (state.trendSegments.length > segments.length) state.api.removeSeries(state.trendSegments.pop()!);
    const observedMarkers = plainPriceChart ? observedTrend.markers.map(marker => {
      const candle = observedBars.get(marker.time);
      return { ...marker, price: (marker.direction === 'up' ? candle?.low : candle?.high) ?? marker.price };
    }) : observedTrend.markers;
    state.indicators.setTrendSignals([...observedMarkers, ...projectedTrend.markers.map(marker => ({ ...marker, projected: true }))]);
    state.indicators.setData(context); state.indicators.setOptions(layers);
    return undefined;
  }, [context, history, identity, showKronos, priceLevels, plainPriceChart, selectedKronos, forecast, plottedHistory, readings, studies]);
  useEffect(()=>{
    const indicator=chart.current?.indicators;
    if(!indicator)return;
    const projection=plainPriceChart?(selectedKronos?.native?.candles?.chart??forecast?.chart):null;
    const bars=new Map(projection?.candles?.map(bar=>[chartTime(bar.timestamp),bar]));
    const means=new Map(projection?.steps?.map(step=>[chartTime(step.timestamp),step]));
    const times=[...new Set([...bars.keys(),...means.keys()])].sort((a,b)=>a-b);
    const fitness=selectedKronos ? supercandle?.marks.find(mark=>mark.component===selectedKronos.component)?.fitFactor ?? undefined : undefined;
    const kronos = times.flatMap<KronosCandle>(time=>{
      const bar=bars.get(time), step=means.get(time);
      if(bar?.valid!==false&&bar?.open!=null&&bar.close!=null&&bar.low!=null&&bar.high!=null&&
          [bar.open,bar.close,bar.low,bar.high].every(Number.isFinite)&&bar.low<=Math.min(bar.open,bar.close)&&bar.high>=Math.max(bar.open,bar.close)){
        return [{timestamp:bar.timestamp,mean:step?.mean??bar.close,close:bar.close,open:bar.open,ohlc:{low:bar.low,high:bar.high},fitness}];
      }
      return step && Number.isFinite(step.mean) ? [{timestamp:step.timestamp,mean:step.mean,close:step.mean,fitness}] : [];
    });
    const lastObserved = plottedHistory.at(-1);
    indicator.setInstruments({supercandle,kronos,originTime,originClose:origin?.close??undefined,
      lastObserved:lastObserved?.timestamp, observedClose:lastObserved?.close??undefined});
  },[identity,supercandle,forecast,plainPriceChart,selectedKronos,originTime,origin?.close,plottedHistory]);
  useEffect(()=>{
    const series=chart.current?.observed;
    if(!series||!referenceLevels?.length)return;
    const lines=referenceLevels.map(level=>series.createPriceLine({...level,lineWidth:1,lineStyle:2,axisLabelVisible:true}));
    return ()=>{if(chart.current?.observed===series)for(const line of lines)series.removePriceLine(line);};
  },[identity,referenceLevels]);
  return <div className="forecast-price-view">
    <div className="forecast-chart-frame">
      <button type="button" className="forecast-reset" aria-label="Reset view" title="Reset view" onClick={fit}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M6 2H2v4M10 2h4v4M2 10v4h4M14 10v4h-4" /></svg>
      </button>
      {hover && <div className="forecast-hover" aria-label="Chart crosshair"
        style={plainPriceChart ? { top: 'auto', bottom: 30, maxHeight: '38%', overflow: 'hidden' } : undefined}>{hover}</div>}
      {layers.profile && profileMessage && <div role="status" className="forecast-profile-status" aria-label="Volume profile status">{profileMessage}</div>}
      <div ref={container} className="kronos-candles" role="region" aria-label="Interactive forecast candle chart"
        data-visible-history={viewport.bars} data-visible-forecast={viewport.forward} data-visible-realized={viewport.realized}
        data-origin-visible={viewport.originVisible} data-visible-start={viewport.first} data-visible-end={viewport.last}
        onWheel={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        onPointerDown={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        title={observedPrice || 'No observed price is available for this view.'}
        aria-description={(observedPrice ? observedPrice + '. ' : '') + viewport.bars + ' actual candles and ' + viewport.forward + ' forward targets currently visible. '
          + (showKronos ? 'White is the Kronos ensemble mean close, aligned with the blue/amber OHLC candles. ' : '')
          + (showVolatility ? 'Violet shows per-step GARCH volatility. ' : '')
          + (context?.supertrend ? 'Green/red Supertrend and Buy/Sell badges identify direction flips on the plotted candles.' : '')} />
      {!history.length && <div className="forecast-empty">{loadingHistory ? 'Loading historical candles…' : 'Historical candles unavailable'}</div>}
      {!!history.length && chartError && <span role="alert" className="forecast-error">{chartError}</span>}
    </div>
  </div>;
}

type ForecastPreferences = { currentWindow: string; higherWindow: string; profileWindow: string; visibleHistory: string };

export function forecastDefaults(timeframe: string): ForecastPreferences {
  return { visibleHistory: String(DEFAULT_VISIBLE_HISTORY[timeframe] || 60),
    currentWindow: ({ '15Min': '4', '1Hour': '4', '2Hour': '4', '4Hour': '4', '1Day': '5', '1Week': '4' })[timeframe] || '1',
    higherWindow: '1', profileWindow: '48' };
}

export { default } from './ForecastWorkbench';
