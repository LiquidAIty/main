/**
 * Entity: Trading
 * Relationship: Presents Quant candles, selected forecast layers and studies, including MACD Buy/Sell events, with Market Memory and synchronized volume.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { BarSeries, CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, LineType, PriceScaleMode, createChart, type CandlestickData, type IChartApi, type ISeriesApi, type UTCTimestamp, type WhitespaceData } from 'lightweight-charts';
import type { ChartColumn, ChartType } from './IndicatorSheet';
import { attachBotLayers, attachComponentLayers, type ForecastDisplay } from './ForecastLayers';
import type { BotDisplay, Simulation } from './TradingBotPanel';
import type { ComponentResult } from './ForecastWorkbench';
import type { AssignedBotReview } from './QuantBacktests';
import type { CountCandle } from './CountEvidence';
import { ForecastOrigin } from './ForecastOrigin';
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
export const DEFAULT_VISIBLE_HISTORY: Record<string, number> = { '15Min': 30, '1Hour': 30, '2Hour': 30, '4Hour': 30, '1Day': 30, '1Week': 30 };
export function visibleHistoryStart(history: ForecastBar[], timeframe: string, count = DEFAULT_VISIBLE_HISTORY[timeframe] || 30) {
  return history[Math.max(0, history.length - count)];
}
export function ForecastCandles({ forecast, history: inputHistory = NO_ACTUALS, actual = NO_ACTUALS, context = null, profileMessage = '', loadingHistory = false, priceLevels = 'custom', showGamma=false,
  symbol, timeframe, observedPrice, overlays, targets, origin, originLabel, runKey, colors, shownModels, display, onInspectTime, countCandles, onSelectForecastTime, simulation, botDisplay,
  referenceLevels, supercandle, plainPriceChart = false, plots, chartType='standard', displayCandles, macdSignals, assignment, showMarketMemory,
  visibleHistory = DEFAULT_VISIBLE_HISTORY[timeframe] || 30 }: {
  plots?:ChartColumn[]; chartType?:ChartType; displayCandles?:ForecastBar[];
  macdSignals?:{points:PriceIndicatorPoint[];color?:string};
  forecast?: Forecast | null; history?: ForecastBar[]; actual?: ForecastBar[]; symbol: string; timeframe: string;
  observedPrice?: string; context?: ChartContext | null;
  profileMessage?: string; loadingHistory?: boolean; visibleHistory?: number; overlays?: ComponentResult[]; targets?: string[];
  priceLevels?: 'custom'|'evidence'|'both'; showGamma?:boolean;
  origin?: ForecastBar; originLabel?: string; runKey?: string; colors?: Record<string, string>; shownModels?: Set<string>; display?: ForecastDisplay;
  onInspectTime?: (timestamp: number|null) => void;
  countCandles?: CountCandle[]; onSelectForecastTime?: (timestamp: number) => void;
  simulation?: Simulation; botDisplay?: BotDisplay; assignment?:AssignedBotReview;
  referenceLevels?: {price:number;title:string;color:string}[];
  plainPriceChart?: boolean;
  showMarketMemory?: boolean;
  supercandle?: SupercandleEvidence | null;
}) {
  const layers = { ...CHART_LAYERS, gamma:showGamma, profile: !plainPriceChart,
    liquidity: showMarketMemory ?? plainPriceChart,
    zones: !plainPriceChart && priceLevels!=='evidence', priceEvidence: !plainPriceChart && priceLevels!=='custom' };
  const showKronos = forecast?.chart?.status === 'available';
  const selectedKronos = plainPriceChart ? overlays?.find(row => row.component.startsWith('kronos-') &&
    row.native?.candles?.chart?.status === 'available' && display?.[row.component]?.candles!==false &&
    (!shownModels || shownModels.has(row.component))) : undefined;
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
  const identity = [symbol, timeframe, chartType, runKey || forecast?.forecastId || forecast?.generatedAt || 'current'].join(':');
  const targetWindow = useMemo(() => plainPriceChart ? targets?.slice(0, 7) : targets, [plainPriceChart, targets]);
  const live = useRef({ layers, history, points, forecast, context, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime });
  live.current = { layers, history, points, forecast, context, loadingHistory, visibleHistory, showKronos, showVolatility, targets: targetWindow, actual, originTime, onInspectTime, countCandles, onSelectForecastTime };
  const container = useRef<HTMLDivElement>(null);
  const liquidityAxis=useRef<HTMLDivElement>(null);
  type Group = { mean: ISeriesApi<'Line'>; haze: ForecastBands; origin: ForecastOrigin };
  const chart = useRef<{ api: IChartApi; observed: ISeriesApi<'Candlestick'|'Bar'|'Line'>; forwardCandles: ISeriesApi<'Candlestick'>; group: Group; paths: ISeriesApi<'Line'>[];
    trendSegments: ISeriesApi<'Line'>[];
    count?: ISeriesApi<'Histogram'>;
    volume?: ISeriesApi<'Histogram'>;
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
    const margin = data.layers.liquidity ? .025 : .08;
    const indicators = new ChartIndicators(data.context, data.layers, labels=>{
      const axis=liquidityAxis.current;
      if(!axis)return;
      // Use the existing left volume scale, accounting for the chart's negative margin.
      const width=api.priceScale('left').width()-6;
      axis.style.width=width+'px';
      axis.style.fontSize=Math.min(10,width/5.5)+'px';
      while(axis.childElementCount>labels.length)axis.lastElementChild!.remove();
      labels.forEach(({text,y,detail},i)=>{
        const label=(axis.children.item(i) as HTMLElement|null)??axis.appendChild(document.createElement('span'));
        if(label.textContent!==text)label.textContent=text;
        if(label.title!==detail)label.title=detail;
        label.style.cssText='position:absolute;inset:0 0 auto;pointer-events:auto;transform:translateY('+(y-6)+'px)';
      });
    });
    const priceLabels=plainPriceChart ? {priceFormat:{type:'custom' as const,minMove:.01,
      formatter:(price:number)=>price.toFixed(2),tickmarksFormatter:(prices:number[])=>indicators.priceTicks(prices)}} : {};
    const api = createChart(container.current, {
      autoSize: true, layout: { background: { type: ColorType.Solid, color: '#101010' }, textColor: '#a8b8bd', fontSize: 11, attributionLogo: false,
        panes: { separatorColor: 'transparent', separatorHoverColor: 'transparent' } },
      grid: { vertLines: { color: '#262626' }, horzLines: { color: '#262626' } }, crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { mode: PriceScaleMode.Normal, borderColor: '#3b5157', minimumWidth: 68,
        entireTextOnly: data.layers.liquidity, scaleMargins: { top: margin, bottom: margin } },
      leftPriceScale: { visible: plainPriceChart, minimumWidth:plainPriceChart?42:0, borderColor:'#28434b' },
      timeScale: { timeVisible: true, secondsVisible: false, borderColor: '#3b5157', shiftVisibleRangeOnNewBar: false,
        lockVisibleTimeRangeOnResize: true },
    });
    const line = (color: string, lineWidth: 1 | 2 = 1) => api.addSeries(LineSeries, {
      color, lineWidth, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false,
    });
    const forwardCandles = api.addSeries(CandlestickSeries, { ...priceLabels, ...candleColorOptions(INDICATOR_COLORS),
      priceLineVisible: false, lastValueVisible: false });
    const group: Group = { mean: line('#f2f4f4', 2),
      haze: new ForecastBands([], true, data.layers.profile, 'rgba(181,143,224,.22)', 'rgba(193,158,237,.65)'),
      origin: new ForecastOrigin(null),
    };
    const common={...priceLabels,priceLineVisible:false,lastValueVisible:true};
    const observed:ISeriesApi<'Candlestick'|'Bar'|'Line'> = chartType==='bars'
      ? api.addSeries(BarSeries,{...common,upColor:OBSERVED_CANDLE_COLORS.up,downColor:OBSERVED_CANDLE_COLORS.down})
      : chartType==='line' ? api.addSeries(LineSeries,{...common,color:'#79cbd1',lineWidth:2})
      : api.addSeries(CandlestickSeries,{...common,...candleColorOptions(OBSERVED_CANDLE_COLORS),
        ...(chartType==='hollow'?{upColor:'transparent'}:{})});
    observed.attachPrimitive(indicators);
    observed.attachPrimitive(group.haze); observed.attachPrimitive(group.origin);
    const instance = { api, observed, forwardCandles, indicators, group, paths: [], trendSegments: [], fitted: false, userViewport: false } as NonNullable<typeof chart.current>;
    chart.current = instance;
    if (plainPriceChart) {
      instance.volume = api.addSeries(HistogramSeries, {
        priceScaleId:'left', priceFormat:{type:'volume'}, priceLineVisible:false, lastValueVisible:false, base:0,
      },1);
      api.panes()[1].setStretchFactor(.13);
      api.priceScale('left',1).applyOptions({entireTextOnly:true,scaleMargins:{top:.08,bottom:.02}});
    }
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
        const detail = indicators.inspect(event.time, event.point.x, event.point.y);
        const gamma=current.layers.gamma?current.context?.marketEvidence?.options?.gammaLevels?.filter(level=>{
          const y=observed.priceToCoordinate(level.price);
          return y!=null&&Math.abs(event.point!.y-y)<5;
        }).map(level=>level.label+' '+level.price.toFixed(2)+' · $'+Math.round(level.grossGammaUsdPer1pct!).toLocaleString()+' per 1% move').join(' · '):'';
        const realized = outcome?.close != null ? 'Realized close ' + observed.priceFormatter().format(outcome.close) : '';
        const volume = current.history.find(bar=>chartTime(bar.timestamp)===event.time)?.volume;
        setHover(event.paneIndex === 1 && volume != null ? 'Volume '+volume.toLocaleString('en-US')
          : [detail, realized, gamma].filter(Boolean).join(' · '));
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
    api.timeScale().subscribeSizeChange(() => { if (!instance.userViewport && !live.current.loadingHistory) fit(); });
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
    const synthetic=chartType==='heikin' && displayCandles?.length
      ? new Map(displayCandles.map(bar=>[bar.timestamp,bar])) : null;
    const bars = synthetic ? plottedHistory.map(bar=>synthetic.get(bar.timestamp) ?? bar) : plottedHistory;
    state.observed.setData(chartType==='line' ? bars.map(bar=>bar.close==null||bar.valid===false
      ? {time:chartTime(bar.timestamp)} : {time:chartTime(bar.timestamp),value:bar.close}) : forecastCandleData(bars));
    state.volume?.setData(plottedHistory.map(bar => bar.open==null || bar.close==null || bar.volume==null || bar.valid===false
      ? {time:chartTime(bar.timestamp)}
      : {time:chartTime(bar.timestamp),value:bar.volume,color:bar.close>=bar.open?'#26a65b':'#ef5350'}));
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
  }, [identity, forecast, history, plottedHistory, points, targetWindow, originTime, originLabel, loadingHistory, showKronos, showVolatility, plainPriceChart, displayCandles]);
  useEffect(()=>{
    const owner=chart.current;
    if (!owner || !plainPriceChart || !plots?.length) return;
    const times=new Set(plottedHistory.map(b=>b.timestamp));
    const lines=plots.map(plot=>{
      const rsi=plot.scale==='study-rsi'&&plot.pane===0;
      const series=owner.api.addSeries(LineSeries,{priceScaleId:rsi?'right':plot.scale,color:plot.color,lineWidth:plot.width,
        ...(rsi?{autoscaleInfoProvider:()=>({priceRange:{minValue:0,maxValue:100}})}:{}),
        lastValueVisible:false,priceLineVisible:false,crosshairMarkerVisible:false,lineStyle:plot.projected?LineStyle.Dashed:LineStyle.Solid},rsi?2:plot.pane);
      if(rsi&&!plot.projected){
        owner.api.panes()[2]?.setStretchFactor(.28);
        for(const price of [30,70])series.createPriceLine({price,color:'#a088c2',lineWidth:1,
          lineStyle:LineStyle.Dotted,axisLabelVisible:true,title:'RSI'});
      }
      series.setData(plot.times.flatMap((t,i)=>{
        if(plot.projected?!targetWindow?.some(v=>chartTime(v)===chartTime(t)):!times.has(t))return [];
        const value=plot.values[i];
        return [value==null?{time:chartTime(t)}:{time:chartTime(t),value}];
      }));
      return series;
    });
    return ()=>{if(chart.current===owner)for(const line of lines)owner.api.removeSeries(line);};
  },[plots,plottedHistory,identity,plainPriceChart,targetWindow]);
  useEffect(() => {
    const instance = chart.current;
    if (!instance || !overlays?.length) return;
    const scale = instance.api.timeScale();
    const range = scale.getVisibleLogicalRange();
    const attached = attachComponentLayers(instance.api, instance.observed, overlays, !plainPriceChart);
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
    // The first visible Kronos candle series is already drawn by the forecast primitive.
    const options=selectedKronos ? {...display,[selectedKronos.component]:{...display?.[selectedKronos.component],candles:false}} : display;
    forecastLayers.current?.update(visible, colors, options);
  }, [identity, shownModels, overlays, colors, display, selectedKronos]);
  useEffect(() => {
    const instance = chart.current;
    if (!instance || (!simulation&&!assignment)) return;
    const scale = instance.api.timeScale();
    const range = scale.getVisibleLogicalRange();
    const plottedSimulation = cutoffTime && simulation ? {
      ...simulation,
      actual: simulation.actual.filter(bar => chartTime(bar.timestamp) <= chartTime(cutoffTime)),
    } : simulation;
    const attached = attachBotLayers(instance.api, instance.observed, plottedSimulation, symbol, !plainPriceChart, assignment, assignment?.history);
    botLayers.current = attached;
    if (range) scale.setVisibleLogicalRange(range);
    return () => {
      botLayers.current = null;
      if (chart.current !== instance) return;
      const previousRange = scale.getVisibleLogicalRange();
      attached.detach();
      if (previousRange) scale.setVisibleLogicalRange(previousRange);
    };
  }, [identity, simulation, symbol, cutoffTime, plainPriceChart, assignment]);
  useEffect(() => {
    if (botDisplay) botLayers.current?.update(botDisplay);
  }, [identity, simulation, botDisplay, assignment]);
  useEffect(() => {
    const state = chart.current;
    if (!state) return;
    if (plainPriceChart) {
      const observed=new Map(plottedHistory.filter(bar=>bar.valid!==false).map(bar=>[chartTime(bar.timestamp),bar]));
      state.indicators.setTrendSignals(macdSignals ? macdCrossovers(macdSignals.points,observed)
        .map(signal=>({...signal,color:macdSignals.color})) : []);
      state.indicators.setData(context);
      state.indicators.setOptions(layers);
      return;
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
  }, [context, history, identity, showKronos, priceLevels, showGamma, plainPriceChart, selectedKronos, forecast, plottedHistory, macdSignals, showMarketMemory]);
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
      observed:plottedHistory,targets:targetWindow,
      lastObserved:lastObserved?.timestamp, observedClose:lastObserved?.close??undefined});
  },[identity,supercandle,forecast,plainPriceChart,selectedKronos,originTime,origin?.close,plottedHistory,targetWindow]);
  useEffect(()=>{
    const series=chart.current?.observed;
    if(!series||!referenceLevels?.length)return;
    const lines=referenceLevels.map(level=>series.createPriceLine({...level,lineWidth:1,lineStyle:2,axisLabelVisible:true}));
    return ()=>{if(chart.current?.observed===series)for(const line of lines)series.removePriceLine(line);};
  },[identity,referenceLevels]);
  return <div className="forecast-price-view">
    <div className="forecast-chart-frame">
      {plainPriceChart&&<div ref={liquidityAxis} style={{position:'absolute',inset:'0 auto 0 0',zIndex:3,
        pointerEvents:'none',font:'400 10px/12px Arial, sans-serif',whiteSpace:'nowrap',textAlign:'center',color:'#9fb9c4'}}/>}
      {chartType==='heikin' && <small style={{position:'absolute',top:4,left:76,zIndex:2,pointerEvents:'none'}}>
        {displayCandles?'Heikin Ashi · averaged':'Standard candles · Heikin Ashi unavailable'}</small>}
      <button type="button" className="forecast-reset" aria-label="Reset view" title="Reset view" onClick={fit}>
        <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true"><path d="M6 2H2v4M10 2h4v4M2 10v4h4M14 10v4h-4" /></svg>
      </button>
      {hover && <div className="forecast-hover" aria-label="Chart crosshair"
        style={plainPriceChart ? { top: 'auto', bottom: 30, maxHeight: hover.includes('V/O/I deltas') ? 'calc(100% - 40px)' : '25%', overflow: 'hidden' } : undefined}>{hover}</div>}
      {layers.profile && profileMessage && <div role="status" className="forecast-profile-status" aria-label="Volume profile status">{profileMessage}</div>}
      <div ref={container} className={plainPriceChart ? 'kronos-candles market-memory' : 'kronos-candles'} role="region" aria-label="Interactive forecast candle chart"
        data-visible-history={viewport.bars} data-visible-forecast={viewport.forward} data-visible-realized={viewport.realized}
        data-origin-visible={viewport.originVisible} data-visible-start={viewport.first} data-visible-end={viewport.last}
        onWheel={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        onPointerDown={() => { if (chart.current) { chart.current.userViewport = true; chart.current.fitted = true; } }}
        title={observedPrice || 'No observed price is available for this view.'}
        aria-description={(observedPrice ? observedPrice + '. ' : '') + viewport.bars + ' actual candles and ' + viewport.forward + ' forward targets currently visible. '
          + (showKronos ? 'White is the Kronos ensemble mean close, aligned with the blue/amber OHLC candles. ' : '')
          + (showVolatility ? 'Violet shows per-step GARCH volatility. ' : '')
          + (!plainPriceChart && context?.supertrend ? 'Green/red Supertrend and Buy/Sell badges identify direction flips on the plotted candles.' : '')} />
      {!history.length && <div className="forecast-empty">{loadingHistory ? 'Loading historical candles…' : 'Historical candles unavailable'}</div>}
      {!!history.length && chartError && <span role="alert" className="forecast-error">{chartError}</span>}
    </div>
  </div>;
}

type ForecastPreferences = { currentWindow: string; higherWindow: string; profileWindow: string; visibleHistory: string };

export function forecastDefaults(timeframe: string): ForecastPreferences {
  return { visibleHistory: String(DEFAULT_VISIBLE_HISTORY[timeframe] || 30),
    currentWindow: ({ '15Min': '4', '1Hour': '4', '2Hour': '4', '4Hour': '4', '1Day': '5', '1Week': '4' })[timeframe] || '1',
    higherWindow: '1', profileWindow: '48' };
}

export { default } from './ForecastWorkbench';
