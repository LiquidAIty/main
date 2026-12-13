/**
 * Entity: Trading
 * Relationship: Displays observed market candles, native forecasts, weighted vintage clouds and synchronized volume, trend and momentum panes.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, LineType, PriceScaleMode, createChart, createSeriesMarkers, type CandlestickData, type IChartApi, type ISeriesApi, type ISeriesMarkersPluginApi, type SeriesMarker, type Time, type UTCTimestamp, type WhitespaceData } from 'lightweight-charts';
import { attachBotLayers, attachComponentLayers, type ForecastDisplay } from './ForecastLayers';
import type { BotDisplay, Simulation } from './TradingBotPanel';
import type { ComponentResult } from './ForecastWorkbench';
import type { CountCandle } from './CountEvidence';
import { ForecastOrigin } from './ForecastOrigin';
import { ForecastBands, type GarchShadowPoint } from './ForecastBands';
import { BollingerFilm, ChartIndicators, DirectionStrokes, VolumeMeasurements, OBSERVED_CANDLE_COLORS, INDICATOR_COLORS, QUANT_SUPERTREND_COLORS, SUPERTREND_COLORS, profileStripGeometry, timeframeZones,
  type ChartContext, type KronosCandle, type SupercandleEvidence, type TrendSignal } from './ChartIndicators';

export type ForecastBar = { timestamp: string; availableAfter?: string; open: number | null; high: number | null; low: number | null; close: number | null; volume: number | null; amount?: number | null; valid?: boolean };
export type IntradayForecasts = {
  candles: ForecastBar[];
  paths: { model:string; color:string; side?:number; weight?:number|null; measured?:boolean;
    points:{timestamp:string;value:number}[] }[];
  directions: { timestamp:string; target:string; origin:number; signals:Record<string,number> }[];
};
type SampleRange = { timestamp: string; min: number; max: number; p10: number; median: number; p90: number };
export type ForecastStep = { timestamp: string; step: number; mean: number; median: number; p10: number; p25: number; p75: number; p90: number;
  meanMedianAbs: number; meanMedianPercent: number; actualClose?: number; meanError?: number; medianError?: number; actualMagnitudeInSigma?: number };
type VintageTarget = {
  timestamp:string; p10:number; p25:number; median:number; p75:number; p90:number;
  outerLow:number; outerHigh:number; dispersion:number; effectiveOrigins:number;
  origins:{origin:string; weight:number; open:number; high:number; low:number; close:number}[];
};
export type ForecastChart = {
  cloud?: {calibration:string; trainingSessions:number; targets:VintageTarget[]};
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
  referenceLevels, supercandle, intradayForecasts, plainPriceChart = false, visibleHistory = DEFAULT_VISIBLE_HISTORY[timeframe] || 60 }: {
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
  intradayForecasts?: IntradayForecasts;
}) {
  const layers = { ...CHART_LAYERS, profile: !plainPriceChart, liquidity: plainPriceChart,
    zones: !plainPriceChart && priceLevels!=='evidence', priceEvidence: !plainPriceChart && priceLevels!=='custom' };
  const showKronos = forecast?.chart?.status === 'available';
  const selectedKronos = plainPriceChart ? overlays?.find(row => row.component.startsWith('kronos-') &&
    row.native?.candles?.chart?.status === 'available' && (!shownModels || shownModels.has(row.component))) : undefined;
  const cloud = forecast?.chart?.cloud ?? selectedKronos?.native?.candles?.chart?.cloud ??
    overlays?.find(row=>row.native?.candles?.chart?.cloud && (!shownModels || shownModels.has(row.component)))?.native?.candles?.chart?.cloud;
  const [cloudTime, setCloudTime] = useState<number>();
  const cloudTarget = cloud?.targets.find(row=>chartTime(row.timestamp)===cloudTime) ?? cloud?.targets.at(0);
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
  const targetWindow = useMemo(() => plainPriceChart && !cloud ? targets?.slice(0, 7) : targets, [plainPriceChart, targets, cloud]);
  const harvestReadouts = useMemo(() => {
    const readouts = new Map<string,string[]>();
    const receipts = new Map(simulation?.baseline.harvests?.map(fill => [fill.orderId,fill]));
    for (const fill of simulation?.baseline.fills ?? []) {
      const receipt = receipts.get(fill.orderId), evidence = receipt?.liquidityEvidence;
      if (!receipt || !evidence) continue;
      const text = (receipt.harvestKind === 'profit' ? 'Count harvest' : 'Protective Count reset')
        + ' · ' + fill.quantity + ' of ' + evidence.targetQuantity + ' shares at $' + fill.price.toFixed(2)
        + ' · net $' + receipt.incrementalNet.toFixed(2)
        + (evidence.boundary != null ? ' · boundary $' + evidence.boundary.toFixed(2) : '')
        + (evidence.normalizedPressure != null ? ' · relative pressure ' + evidence.normalizedPressure.toFixed(2) : '')
        + (evidence.reasons.length ? ' · ' + evidence.reasons.map(reason => reason.replace(/-/g,' ')).join(', ') : '');
      readouts.set(fill.session,[...(readouts.get(fill.session) ?? []),text]);
    }
    return readouts;
  }, [simulation]);
  const live = useRef({ layers, history, points, forecast, context, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime, harvestReadouts });
  live.current = { layers, history, points, forecast, context, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime, harvestReadouts };
  const container = useRef<HTMLDivElement>(null);
  const studyContainer = useRef<HTMLDivElement>(null);
  type Group = { mean: ISeriesApi<'Line'>; haze: ForecastBands; origin: ForecastOrigin };
  type LowerPanes = { api: IChartApi; volume: ISeriesApi<'Histogram'>; sell: ISeriesApi<'Histogram'>; regime: ISeriesApi<'Histogram'>;
    measurements: VolumeMeasurements;
    fast: ISeriesApi<'Line'>; fastCrossings: ISeriesMarkersPluginApi<Time>;
    cycleEma: ISeriesApi<'Line'>; cycleCrossings: ISeriesMarkersPluginApi<Time>; vwap: ISeriesApi<'Line'>;
    trend: ISeriesApi<'Line'>; range: ISeriesApi<'Line'>; liquidity: ChartIndicators;
    bandwidth: ISeriesApi<'Line'>; bandFilm: BollingerFilm };
  const chart = useRef<{ api: IChartApi; observed: ISeriesApi<'Candlestick'>; forwardCandles: ISeriesApi<'Candlestick'>; group: Group; paths: ISeriesApi<'Line'>[];
    trendSegments: ISeriesApi<'Line'>[];
    lower?: LowerPanes;
    intraday?: { strokes: DirectionStrokes; range: ForecastBands; paths: ISeriesApi<'Line'>[] };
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
    const indicators = new ChartIndicators(data.context, { ...data.layers, liquidity: false });
    observed.attachPrimitive(indicators);
    observed.attachPrimitive(group.haze); observed.attachPrimitive(group.origin);
    const intraday = intradayForecasts ? { strokes:new DirectionStrokes(),
      range:new ForecastBands([],true,false,'rgba(124,155,205,.11)'),paths:[] as ISeriesApi<'Line'>[] } : undefined;
    if (intraday) { observed.attachPrimitive(intraday.range); observed.attachPrimitive(intraday.strokes); }
    let lower: LowerPanes | undefined;
    if (plainPriceChart && studyContainer.current) {
      const lowerApi = createChart(studyContainer.current, {
        autoSize: true, handleScale: false, handleScroll: false,
        layout: { background: { type: ColorType.Solid, color: '#071519' }, textColor: '#a8b8bd', fontSize: 10, attributionLogo: false },
        grid: { vertLines: { color: '#14292f' }, horzLines: { color: '#14292f' } },
        rightPriceScale: { borderColor: '#3b5157', minimumWidth: 68, scaleMargins: { top: .12, bottom: .12 } },
        timeScale: { visible: false, shiftVisibleRangeOnNewBar: false, lockVisibleTimeRangeOnResize: true },
      });
      const lowerLine = (title: string, color: string, pane: number, lineWidth: 1 | 2 = 1,
        priceScaleId = 'right', lineStyle = LineStyle.Solid) => lowerApi.addSeries(LineSeries, {
        title, color, lineWidth, priceScaleId, lineStyle, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
      }, pane);
      const volumeOptions = { base: 0, priceFormat: { type: 'volume' as const }, priceLineVisible: false, lastValueVisible: false };
      const range = lowerLine('Observed range scale', 'transparent', 0);
      const liquidity = new ChartIndicators(data.context, { profile: false, zones: false, liquidity: true });
      range.attachPrimitive(liquidity);
      const volume = lowerApi.addSeries(HistogramSeries, { ...volumeOptions, title: 'Volume', color: '#28966b' }, 1);
      const sell = lowerApi.addSeries(HistogramSeries, { ...volumeOptions, title: 'Estimated down-volume', color: '#c45858' }, 1);
      lowerApi.priceScale?.('right', 1).applyOptions({ scaleMargins: { top: .34, bottom: .12 } });
      const measurements = new VolumeMeasurements();
      volume.attachPrimitive(measurements);
      const fast = lowerLine('EMA 9', '#ffad55', 1, 2, 'momentum');
      const cycleEma = lowerLine('Cycle EMA', '#94d6bf', 1, 1, 'momentum', LineStyle.Dashed);
      const vwap = lowerLine('Session-anchored VWAP', '#dfd49a', 1, 1, 'momentum');
      const regime = lowerApi.addSeries(HistogramSeries, { title: 'Volatility regime', base: 0,
        priceScaleId: 'volatility', priceLineVisible: false, lastValueVisible: false,
        autoscaleInfoProvider: () => ({ priceRange: { minValue: -1, maxValue: 0 } }) }, 2);
      const bandFilm = new BollingerFilm();
      observed.attachPrimitive(bandFilm);
      lower = { api: lowerApi, volume, sell, regime, measurements, fast, range, liquidity, cycleEma, vwap,
        fastCrossings: createSeriesMarkers(fast, []),
        cycleCrossings: createSeriesMarkers(cycleEma, []),
        trend: lowerLine('Observed Supertrend', '#83b5a2', 0),
        bandwidth: lowerLine('Bollinger bandwidth (%)', '#77a8d592', 2), bandFilm };
      [.8, 1, .9].forEach((size, pane) => lowerApi.panes?.()[pane]?.setStretchFactor(size));
      lowerApi.subscribeCrosshairMove(event => {
        if (!event.point || typeof event.time !== 'number' || event.paneIndex !== 0) { setHover(''); return; }
        const averages = live.current.context?.observedTrend?.averages;
        const cycle = averages?.find(item => item.period === 21) ?? averages?.[0];
        const point = cycle?.points.find(item => chartTime(item.timestamp) === event.time);
        const description = point && cycle ? `${cycle.period}-bar EMA/Wilder trend ${point.direction > 0 ? 'up' : point.direction < 0 ? 'down' : 'neutral'}` : '';
        setHover([liquidity.inspect(event.time, event.point.x, event.point.y), description].filter(Boolean).join(' · '));
      });
    }
    const instance = { api, observed, forwardCandles, indicators, group, paths: [], trendSegments: [], lower, intraday,
      fitted: false, userViewport: false } as NonNullable<typeof chart.current>;
    chart.current = instance;
    let pendingFit = 0;
    let corrected = false;
    api.timeScale().subscribeVisibleLogicalRangeChange(range => {
      if (range && lower) lower.api.timeScale().setVisibleLogicalRange(range);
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
        const detail = indicators.inspect(event.time, event.point.x, event.point.y);
        const realized = outcome?.close != null ? 'Realized close ' + observed.priceFormatter().format(outcome.close) : '';
        const fills = current.harvestReadouts.get(new Date(event.time * 1000).toISOString().slice(0,10)) ?? [];
        setHover([detail, realized, ...fills].filter(Boolean).join(' · '));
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
    const selectForecastTime: Parameters<IChartApi['subscribeClick']>[0] = event => {
      if (typeof event.time !== 'number') return;
      const timestamp = event.time * 1000;
      const current = live.current;
      if (current.countCandles?.some(item => Date.parse(item.target) === timestamp)) {
        current.onSelectForecastTime?.(timestamp);
      }
    };
    api.subscribeClick(selectForecastTime);
    lower?.api.subscribeClick(selectForecastTime);
    api.timeScale().subscribeSizeChange(() => { if (!instance.fitted && !live.current.loadingHistory) fit(); });
    return () => { if (pendingFit) cancelAnimationFrame(pendingFit); chart.current = null; lower?.api.remove(); api.remove(); };
  }, [identity, plainPriceChart]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    const graph = state.lower?.api ?? state.api;
    if (!countCandles?.length) {
      if (state.count) graph.removeSeries(state.count);
      state.count = undefined;
      return;
    }
    if (!state.count) {
      const pane = state.lower ? 3 : 1;
      state.count = graph.addSeries(HistogramSeries, {
        title: 'Count', base: 0, priceLineVisible: false, lastValueVisible: false,
        priceFormat: { type: 'price', precision: 2, minMove: .01 },
      }, pane);
      const countPane = graph.panes?.()[pane];
      countPane?.setStretchFactor(state.lower ? .6 : .28);
      if (state.lower) countPane?.moveTo(1);
    }
    const visible = state.lower ? new Set([...plottedHistory.map(b => chartTime(b.timestamp)), ...(targetWindow ?? []).map(chartTime)]) : undefined;
    state.count.setData(countCandles.filter(item => !visible || visible.has(chartTime(item.target))).map(item => item.count == null ? { time: chartTime(item.target) }
      : { time: chartTime(item.target), value: item.count, color: item.count < 0 ? '#cb697f' : item.count > 0 ? '#59b9a6' : '#82949a' }));
  }, [identity, plainPriceChart, countCandles, plottedHistory, targetWindow]);
  useEffect(() => {
    const state = chart.current, lower = state?.lower;
    if (!state || !lower) return;
    const candles = new Map(plottedHistory.map(bar => [chartTime(bar.timestamp), bar]));
    const times = [...new Set([...forecastCandleData(plottedHistory).map(bar => bar.time as UTCTimestamp),
      ...(targetWindow ?? []).map(chartTime)])].sort((a, b) => a - b);
    const visibleTimes = new Set(times);
    const volumeMix = new Map(context?.liquidity?.volumeMix?.map(row => [chartTime(row.timestamp), row]));
    const totalVolume = new Map<UTCTimestamp, number>();
    const downVolume = new Map<UTCTimestamp, number>();
    for (const time of times) {
      const bar = candles.get(time);
      if (!bar || bar.valid === false || bar.volume == null || !Number.isFinite(bar.volume) || bar.volume < 0
          || bar.open == null || bar.close == null) continue;
      const mix = volumeMix.get(time);
      const measured = mix ? mix.upVolume + mix.downVolume : 0;
      const downFraction = mix && measured > 0 ? mix.downVolume / measured : Number(bar.close < bar.open);
      totalVolume.set(time, bar.volume);
      if (downFraction > 0) downVolume.set(time, bar.volume * downFraction);
    }
    lower.volume.setData(times.map(time => totalVolume.has(time) ? { time, value: totalVolume.get(time)! } : { time }));
    lower.sell.setData(times.map(time => downVolume.has(time) ? { time, value: downVolume.get(time)! } : { time }));
    lower.range.setData(times.map(time => {
      const bar = candles.get(time);
      return bar && bar.valid !== false && bar.close != null && Number.isFinite(bar.close) ? { time, value: bar.close } : { time };
    }));
    lower.liquidity.setData(context);
    const opening = context?.liquidity?.openingRange;
    const levels = opening?.ranges.flatMap(range => [{ price: range.high, color: '#7bafab8c', title: `${range.minutes}m high` },
      { price: range.low, color: '#c29e718c', title: `${range.minutes}m low` }]) ?? [];
    if (opening?.premarketHigh != null) levels.push({ price: opening.premarketHigh, color: '#b5ccec', title: 'Premarket high' });
    if (opening?.drive) levels.push({ price: opening.drive.close, color: '#58e6bf', title: 'Confirmed 2m opening drive' },
      { price: opening.drive.invalidationLow, color: '#ed9d91', title: '2m drive invalidation' });
    const rangeLines = levels.map(level => lower.range.createPriceLine({ ...level, lineWidth: 1,
      lineStyle: LineStyle.Dotted, axisLabelVisible: false }));
    const momentumHistory = context?.observedTrend?.momentum ?? [];
    const momentum = momentumHistory.filter(row => visibleTimes.has(chartTime(row.timestamp)));
    const setCrossovers = (points: typeof momentum, line: ISeriesApi<'Line'>, markers: ISeriesMarkersPluginApi<Time>) => {
      const crossings: SeriesMarker<UTCTimestamp>[] = [];
      let previousSide = 0;
      const data = points.map(row => {
        const time = chartTime(row.timestamp);
        const side = Math.sign(row.fast - row.slow);
        if (side && previousSide && side !== previousSide) {
          crossings.push({time, price:row.fast, position:'atPriceMiddle', shape:'circle', color:'#ff35e9', size:.55});
        }
        if (side) previousSide = side;
        return { time, value: row.fast };
      });
      line.setData(data);
      markers.setMarkers(crossings);
    };
    setCrossovers(momentum, lower.fast, lower.fastCrossings);
    const averages = context?.observedTrend?.averages;
    const cycle = averages?.find(item => item.period === 21) ?? averages?.[0];
    setCrossovers((cycle?.points ?? []).filter(point => visibleTimes.has(chartTime(point.timestamp)))
      .map(point => ({ timestamp: point.timestamp, fast: point.ema, slow: point.wilder })), lower.cycleEma, lower.cycleCrossings);
    lower.vwap.setData(times.map(time => {
      const value = volumeMix.get(time)?.anchoredVwap;
      return value == null ? { time } : { time, value };
    }));
    lower.trend.setData((context?.supertrend?.points ?? []).filter(row => visibleTimes.has(chartTime(row.timestamp)))
      .map(row => ({ time: chartTime(row.timestamp), value: row.value, color: row.direction === 'up' ? '#65b895' : '#df8388' })));
    const bandHistory = context?.observedTrend?.bollinger ?? [];
    lower.bandFilm.setData(bandHistory.flatMap(row => {
      const time = chartTime(row.timestamp), bar = candles.get(time);
      if (!bar || bar.valid === false || bar.high == null || bar.low == null || bar.close == null) return [];
      return [{time, upper:row.upper, center:row.center, lower:row.lower, high:bar.high, low:bar.low, close:bar.close}];
    }));
    lower.bandwidth.setData(bandHistory.filter(row => row.center && visibleTimes.has(chartTime(row.timestamp)))
      .map(row => ({time:chartTime(row.timestamp),value:100*(row.upper-row.lower)/Math.abs(row.center)})));
    let previousBandwidth: number | undefined;
    const expansions = new Map<UTCTimestamp,number>();
    lower.regime.setData(bandHistory.flatMap(row => {
      const bandwidth = row.center ? (row.upper - row.lower) / Math.abs(row.center) : undefined;
      const prior = previousBandwidth;
      previousBandwidth = bandwidth;
      const time = chartTime(row.timestamp);
      const bar = candles.get(time);
      if (!bar || bar.valid === false || bandwidth === undefined || prior === undefined || Math.abs(bandwidth - prior) < 1e-9) return [];
      if (bandwidth > prior) {
        expansions.set(time, bandwidth - prior);
        return [];
      }
      return [{ time, value: -.2, color: '#e6cf8094' }];
    }));
    const spreads = new Map<UTCTimestamp,number>();
    const recentMagnitudes: number[] = [];
    let magnitudeSum = 0;
    for (const row of momentumHistory) {
      const difference = row.fast - row.slow;
      const magnitude = Math.abs(difference);
      if (recentMagnitudes.length === 20 && magnitude > magnitudeSum / 20) {
        spreads.set(chartTime(row.timestamp), Math.sign(difference) * (magnitude - magnitudeSum / 20));
      }
      recentMagnitudes.push(magnitude);
      magnitudeSum += magnitude;
      if (recentMagnitudes.length > 20) magnitudeSum -= recentMagnitudes.shift()!;
    }
    lower.measurements.setData([...totalVolume].flatMap(([time, volume]) => {
      const mix = volumeMix.get(time);
      const expansion = expansions.get(time) ?? 0;
      const spread = spreads.get(time) ?? 0;
      if (!mix?.occupiedIntervals && !expansion && !spread) return [];
      return [{time,volume,occupancy:mix?.occupiedIntervals ?? 0,intensity:mix?.intensity ?? 0,expansion,spread}];
    }));
    const range = state.api.timeScale().getVisibleLogicalRange();
    if (range) lower.api.timeScale().setVisibleLogicalRange(range);
    return () => {
      if (chart.current === state) rangeLines.forEach(line => lower.range.removePriceLine(line));
    };
  }, [identity, plainPriceChart, plottedHistory, targetWindow, context]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    const priorRange = state.api.timeScale().getVisibleLogicalRange(), shouldFit = !state.fitted;
    state.observed.setData(forecastCandleData(plottedHistory));
    state.forwardCandles.setData(intradayForecasts ? forecastCandleData(intradayForecasts.candles)
      : cloud ? cloud.targets.map(row=>({time:chartTime(row.timestamp)}))
      : showKronos && !plainPriceChart ? forecastCandleData(forecast?.chart?.candles || [])
      : targetWindow?.map(t => ({time:chartTime(t)})) || (showVolatility ? points.map(row => ({ time: chartTime(row.timestamp) })) : []));
    if (state.intraday && intradayForecasts) {
      const overlay = state.intraday;
      state.forwardCandles.applyOptions({upColor:'#d8ae6650',downColor:'#d8ae6650',
        borderUpColor:'#d8ae66',borderDownColor:'#d8ae66',wickUpColor:'#d8ae66',wickDownColor:'#d8ae66'});
      state.forwardCandles.setSeriesOrder(2);
      overlay.strokes.setData(intradayForecasts.directions.map(row=>({time:chartTime(row.timestamp),origin:row.origin,signals:row.signals})));
      const upside = intradayForecasts.paths.find(path=>path.side===1);
      const downside = new Map(intradayForecasts.paths.find(path=>path.side===-1)?.points
        .map(point=>[chartTime(point.timestamp),point.value]));
      overlay.range.setData((upside?.points??[]).flatMap(point=>{
        const low = downside.get(chartTime(point.timestamp));
        return low!=null && low<=point.value ? [{timestamp:point.timestamp,low,high:point.value}] : [];
      }));
      intradayForecasts.paths.forEach(({color,weight,measured,points},index)=>{
        const opacity = measured ? 1 : weight == null ? .45 : .22 + .65 * Math.max(0,Math.min(1,weight));
        const stroke = /^#[0-9a-f]{6}$/i.test(color) ? color+Math.round(opacity*255).toString(16).padStart(2,'0') : color;
        const series=overlay.paths[index]??(overlay.paths[index]=state.api.addSeries(LineSeries,{
          color:stroke,lineWidth:2,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false,
        }));
        series.applyOptions({color:stroke});
        series.setData(points.map(point=>({time:chartTime(point.timestamp),value:point.value})));
      });
      while (overlay.paths.length>intradayForecasts.paths.length) state.api.removeSeries(overlay.paths.pop()!);
    }
    const projection = forecast?.chart;
    const available = showKronos && projection?.status === 'available';
    const anchor = available ? [{ time: chartTime(projection.anchorTimestamp), value: projection.anchorPrice }] : [];
    const { group } = state;
    group.mean.setData(available && !plainPriceChart && !projection.cloud ? [...anchor, ...projection.steps.map(step => ({ time: chartTime(step.timestamp), value: step.mean }))] : []);
    group.haze.setData(showVolatility ? garchShadowPoints(forecast) : []);
    group.origin.setData(!plainPriceChart && originTime ? chartTime(originTime) : null, originLabel);
    const trajectories = available && !plainPriceChart && !projection.cloud ? projection.trajectories || [] : [];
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
  }, [identity, forecast, history, plottedHistory, points, targetWindow, originTime, originLabel, loadingHistory, showKronos, showVolatility, plainPriceChart, intradayForecasts, cloud]);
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
    const attached = attachBotLayers(instance.api, instance.observed, plottedSimulation, symbol, !plainPriceChart);
    botLayers.current = attached;
    if (range) scale.setVisibleLogicalRange(range);
    return () => {
      botLayers.current = null;
      if (chart.current !== instance) return;
      const previousRange = scale.getVisibleLogicalRange();
      attached.detach();
      if (previousRange) scale.setVisibleLogicalRange(previousRange);
    };
  }, [identity, simulation, symbol, cutoffTime, plainPriceChart]);
  useEffect(() => {
    if (botDisplay) botLayers.current?.update(botDisplay);
  }, [identity, simulation, botDisplay]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    const trend = plainPriceChart ? undefined : context?.supertrend;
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
    state.indicators.setData(context); state.indicators.setOptions({ ...layers, liquidity: false });
  }, [context, history, identity, showKronos, priceLevels, plainPriceChart]);
  useEffect(()=>{
    const indicator=chart.current?.indicators;
    if(!indicator)return;
    const projection=plainPriceChart&&!cloud?(selectedKronos?.native?.candles?.chart??forecast?.chart):null;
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
      observedClose:lastObserved?.close??undefined});
  },[identity,supercandle,forecast,plainPriceChart,selectedKronos,originTime,origin?.close,plottedHistory,cloud]);
  useEffect(()=>{
    const series=chart.current?.observed;
    if(!series||!referenceLevels?.length)return;
    const lines=referenceLevels.map(level=>series.createPriceLine({...level,lineWidth:1,lineStyle:2,axisLabelVisible:true}));
    return ()=>{if(chart.current?.observed===series)for(const line of lines)series.removePriceLine(line);};
  },[identity,referenceLevels]);
  useEffect(()=>{
    const api=chart.current?.api;
    if (!api || !cloud?.targets.length) return;
    const byOrigin = new Map<string, CandlestickData<UTCTimestamp>[]>();
    for (const target of cloud.targets) {
      for (const row of target.origins) {
        const data = byOrigin.get(row.origin) ?? [];
        // Compositing all vintages at a target gives the same total opacity for any overlap count.
        const alpha = 1 - .45 ** row.weight;
        const color = row.close >= row.open ? `rgba(62,209,162,${alpha})` : `rgba(243,113,82,${alpha})`;
        data.push({time:chartTime(target.timestamp), open:row.open, high:row.high, low:row.low, close:row.close,
          color, borderColor:color, wickColor:color});
        byOrigin.set(row.origin,data);
      }
    }
    const candles = Array.from(byOrigin.values(),data=>{
      const series=api.addSeries(CandlestickSeries,{priceLineVisible:false,lastValueVisible:false,borderVisible:false});
      series.setData(data);
      return series;
    });
    const lines = (['outerLow','p10','p25','median','p75','p90','outerHigh'] as const).map(field=>{
      const outer=field==='outerHigh'||field==='outerLow';
      const middle=field==='median';
      const central=field==='p25'||field==='p75';
      const series=api.addSeries(LineSeries,{color:middle?'#dfefda':outer?'#6b869388':central?'#46b99c99':'#79cdebaf',
        lineStyle:outer?LineStyle.Dotted:LineStyle.Solid,lineWidth:middle?2:1,priceLineVisible:false,
        lastValueVisible:false,crosshairMarkerVisible:false});
      series.setData(cloud.targets.map(row=>({time:chartTime(row.timestamp),value:row[field]})));
      return series;
    });
    const inspect=(event:{time?:Time})=>setCloudTime(typeof event.time==='number'?event.time:undefined);
    api.subscribeCrosshairMove(inspect);
    return ()=>{
      if(chart.current?.api!==api) return;
      api.unsubscribeCrosshairMove(inspect);
      for(const series of [...lines,...candles]) api.removeSeries(series);
    };
  },[identity,cloud]);
  return <div className={plainPriceChart ? 'forecast-price-view forecast-price-view--studies' : 'forecast-price-view'}>
    {cloudTarget && <div className="forecast-price-readout" title="Effective origin count measures concentration of weights. Forecast vintages share information. Outer bounds are sample extremes.">
      {cloudTarget.timestamp.slice(0,10)} · median ${cloudTarget.median.toFixed(2)} · 10–90% ${cloudTarget.p10.toFixed(2)}–${cloudTarget.p90.toFixed(2)}
      {' · '}σ ${cloudTarget.dispersion.toFixed(2)} · {cloudTarget.effectiveOrigins.toFixed(1)} effective origins · {cloud?.calibration}
    </div>}
    <div className="forecast-chart-frame">
      <button type="button" className="forecast-reset" aria-label="Reset view" title="Reset view" onClick={fit}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M6 2H2v4M10 2h4v4M2 10v4h4M14 10v4h-4" /></svg>
      </button>
      {hover && <div className="forecast-hover" aria-label="Chart crosshair"
        style={plainPriceChart ? { top: 'auto', bottom: 30, maxHeight: '25%', overflow: 'hidden' } : undefined}>{hover}</div>}
      {layers.profile && profileMessage && <div role="status" className="forecast-profile-status" aria-label="Volume profile status">{profileMessage}</div>}
      <div ref={container} className="kronos-candles" role="region" aria-label="Interactive forecast candle chart"
        data-visible-history={viewport.bars} data-visible-forecast={viewport.forward} data-visible-realized={viewport.realized}
        data-origin-visible={viewport.originVisible} data-visible-start={viewport.first} data-visible-end={viewport.last}
        onWheel={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        onPointerDown={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        title={observedPrice || 'No observed price is available for this view.'}
        aria-description={(observedPrice ? observedPrice + '. ' : '') + viewport.bars + ' actual candles and ' + viewport.forward + ' forward targets currently visible. '
          + (cloud ? 'Weighted median and central quantiles together with the dotted outer sample range. ' :
            showKronos ? 'White is the Kronos ensemble mean close, aligned with the blue/amber OHLC candles. ' : '')
          + (showVolatility ? 'Violet shows per-step GARCH volatility. ' : '')
          + (!plainPriceChart && context?.supertrend ? 'Green/red Supertrend and Buy/Sell badges identify direction flips on the plotted candles.' : '')} />
      {!history.length && <div className="forecast-empty">{loadingHistory ? 'Loading historical candles…' : 'Historical candles unavailable'}</div>}
      {!!history.length && chartError && <span role="alert" className="forecast-error">{chartError}</span>}
    </div>
    {plainPriceChart && <div ref={studyContainer} className="forecast-study-strip" role="region"
      aria-label="Volume, momentum, opening range, trend and liquidity indicators" />}
  </div>;
}

type ForecastPreferences = { currentWindow: string; higherWindow: string; profileWindow: string; visibleHistory: string };

export function forecastDefaults(timeframe: string): ForecastPreferences {
  return { visibleHistory: String(DEFAULT_VISIBLE_HISTORY[timeframe] || 60),
    currentWindow: ({ '15Min': '4', '1Hour': '4', '2Hour': '4', '4Hour': '4', '1Day': '5', '1Week': '4' })[timeframe] || '1',
    higherWindow: '1', profileWindow: '48' };
}

export { default } from './ForecastWorkbench';
