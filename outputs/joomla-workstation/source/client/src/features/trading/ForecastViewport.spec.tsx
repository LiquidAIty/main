// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Tests forecast series wiring and default viewport independence with a chart API protocol double, separately from loaded visual proof.
 */
import React from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { CandlestickSeries, LineSeries, LineStyle, LineType } from 'lightweight-charts';
import { DEFAULT_VISIBLE_HISTORY, ForecastCandles, forecastDefaults, forecastFitRange, supertrendDrawing, type Forecast } from './KronosForecastPanel';
import { BollingerFilm, ChartIndicators, DirectionStrokes, VolumeMeasurements } from './ChartIndicators';
import type { ComponentResult } from './ForecastWorkbench';

const harness = vi.hoisted(() => ({ series: [] as any[], charts: [] as any[], ranges: [] as any[], size: (() => {}) as () => void, width: 700, markers: [] as any[] }));
vi.mock('lightweight-charts', async importOriginal => {
  const actual = await importOriginal<typeof import('lightweight-charts')>();
  return { ...actual, createSeriesMarkers: (series: { crossings?: unknown[] }, markers: unknown[]) => {
    series.crossings = markers;
    return { setMarkers: (next: unknown[]) => { series.crossings = next; }, detach: vi.fn() };
  }, createChart: (host: HTMLElement, options: unknown) => {
    harness.charts.push({ host, options });
    let range: { from: number; to: number } | null = null, onRange = () => {};
    const times = () => [...new Set(harness.series.flatMap(series => series.data.map((row: any) => row.time)))].sort((a, b) => a - b);
    const scale = { width: () => harness.width, timeToIndex: (time: number) => times().indexOf(time),
      timeToCoordinate: (time: number) => range ? (times().indexOf(time) - range.from + .5) * harness.width / (range.to - range.from + 1) - 1 : null,
      getVisibleLogicalRange: () => range,
      setVisibleLogicalRange: vi.fn((value: typeof range) => { range = value; harness.ranges.push(value); onRange(); }),
      subscribeSizeChange: (callback: () => void) => { harness.size = callback; },
      subscribeVisibleLogicalRangeChange: (callback: () => void) => { onRange = callback; } };
    return { timeScale: () => scale, addSeries: (kind: unknown, options: any, pane = 0) => {
      const series = { kind, options, host, pane, data: [] as any[], setSeriesOrder: vi.fn(), setData(data: any[]) { this.data = data; },
        applyOptions(next: any) { this.options = { ...this.options, ...next }; }, attachPrimitive: vi.fn((primitive: unknown) => {
          if (primitive instanceof ChartIndicators) vi.spyOn(primitive, 'setTrendSignals').mockImplementation(signals => { harness.markers = signals; });
        }) };
      harness.series.push(series); return series;
    }, removeSeries: (series: any) => { harness.series = harness.series.filter(row => row !== series); }, subscribeCrosshairMove: vi.fn(), subscribeClick: vi.fn(), remove: vi.fn() };
  } };
});
afterEach(() => { cleanup(); harness.series = []; harness.charts = []; harness.ranges = []; harness.width = 700; harness.markers = []; vi.unstubAllGlobals(); });

it('aligns the Bollinger film to real price touches and keeps volume and EMA crossings beneath the candle dates', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const history = fixture('1Day', 1).history;
  const dates = history.slice(-3).map(bar => bar.timestamp);
  const context = { current: { status: 'unavailable', timeframe: '1Day' }, higher: { status: 'unavailable', timeframe: '1Week' },
    liquidity: { volumeMix: [{ timestamp: dates[2], upVolume: 60, downVolume: 40, anchoredVwap: 100.5,
      occupiedIntervals: 4, intensity: 25 }] },
    profile: { status: 'unavailable' }, observedTrend: { averages: [{ period: 21,
      points: dates.map((timestamp, i) => ({ timestamp, ema: [100,101,103][i], wilder: [101,102,102][i], direction: i<2 ? -1 : 1 })) }],
      momentum: [
        ...history.slice(-23,-3).map(({timestamp})=>({timestamp,fast:100,slow:100.25})),
        ...dates.map((timestamp, i) => ({ timestamp, fast: [100, 101, 103][i], slow: [101, 102, 102][i] })),
      ],
      bollinger: dates.map((timestamp, i) => ({ timestamp, upper: [105, 100.5, 105][i], center: 100, lower: 97 })),
    } };
  render(<ForecastCandles forecast={null} history={history} symbol="RDW" timeframe="1Day" context={context} plainPriceChart />);
  const [price, strip] = harness.charts;
  expect(harness.charts).toHaveLength(2);
  expect(price.host.parentElement.nextElementSibling).toBe(strip.host);
  expect(price.options.timeScale.visible).not.toBe(false);
  expect(strip.options.timeScale.visible).toBe(false);
  const support = harness.series.filter(series => ['Volume', 'Estimated down-volume', 'EMA 9', 'Cycle EMA', 'Volatility regime', 'Bollinger bandwidth (%)'].includes(series.options.title));
  expect(support).toHaveLength(6);
  expect(support.every(series => series.host === strip.host)).toBe(true);
  const volume = support.find(series => series.options.title === 'Volume');
  const sell = support.find(series => series.options.title === 'Estimated down-volume');
  expect(volume.data.at(-1).value).toBe(1000);
  expect(sell.data.at(-1).value).toBe(400);
  const regime = support.find(series => series.options.title === 'Volatility regime');
  const bandwidth = support.find(series => series.options.title === 'Bollinger bandwidth (%)');
  expect(regime.pane).toBeGreaterThan(volume.pane);
  expect(regime.pane).toBe(bandwidth.pane);
  expect(bandwidth.data.map((point:{value:number})=>point.value)).toEqual([8,3.5,8]);
  expect(regime.options.priceScaleId).toBe('volatility');
  expect(regime.data.map((point: { value: number; color: string }) => [point.value, point.color]))
    .toEqual([[-.2, '#e6cf8094']]);
  const cap = volume.attachPrimitive.mock.calls.map((call: unknown[]) => call[0])
    .find((primitive: unknown) => primitive instanceof VolumeMeasurements);
  expect(cap).toBeInstanceOf(VolumeMeasurements);
  expect(cap.points.at(-1)).toMatchObject({ volume:1000,occupancy:4,intensity:25 });
  expect(cap.points.at(-1).expansion).toBeGreaterThan(0);
  expect(cap.points.at(-1).spread).toBeCloseTo(.675);
  const film = harness.series.filter(series => series.host===price.host && series.kind===CandlestickSeries)
    .flatMap(series => series.attachPrimitive.mock.calls.map((call: unknown[]) => call[0]))
    .find((primitive: unknown) => primitive instanceof BollingerFilm);
  expect(film.touches).toEqual([{ time: Date.parse(dates[1])/1000, edge:'upper', price:100.5, reach:102 }]);
  const anchored = harness.series.find(series => series.options.title === 'Session-anchored VWAP');
  expect(anchored.host).toBe(strip.host);
  expect(anchored.pane).toBe(volume.pane);
  expect(anchored.options.priceScaleId).toBe('momentum');
  expect(anchored.data.at(-1).value).toBe(100.5);
  expect(harness.series.some(series => ['EMA 21','Cycle Wilder'].includes(series.options.title))).toBe(false);
  expect(support.find(series => series.options.title === 'Cycle EMA').options.lineStyle).toBe(LineStyle.Dashed);
  for (const title of ['EMA 9', 'Cycle EMA']) {
    const ema = support.find(series => series.options.title === title);
    expect(ema.pane).toBe(volume.pane);
    expect(ema.options.priceScaleId).toBe('momentum');
    expect(ema.crossings).toEqual([expect.objectContaining({
      time: Date.parse(dates[2])/1000, price: 103, color: '#ff35e9', shape:'circle',
    })]);
  }
});

it('plots recorded intraday direction strokes and specialist paths with the hourly candles', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const history = fixture('15Min', 1).history.slice(-8);
  const opening = history[4], target = history[5];
  render(<ForecastCandles forecast={null} symbol="USO" timeframe="5Min" history={history}
    plainPriceChart intradayForecasts={{
      candles:[{ ...target, close:101.5 }],
      paths:[{model:'Bolt upside', color:'#52d7a2',weight:.5,
        points:[{timestamp:opening.timestamp,value:101},{timestamp:target.timestamp,value:101.5}]}],
      directions:[{timestamp:opening.timestamp,target:target.timestamp,origin:101,signals:{HMM:1,MLP:-1}}],
    }}/>);
  const priceSeries = harness.series.filter(series=>series.host===harness.charts[0].host);
  const directionStrokes = priceSeries.flatMap(series=>series.attachPrimitive.mock.calls.map((call:unknown[])=>call[0]))
    .find((primitive:unknown)=>primitive instanceof DirectionStrokes);
  expect(directionStrokes.points).toEqual([{time:Date.parse(opening.timestamp)/1000,origin:101,signals:{HMM:1,MLP:-1}}]);
  expect(priceSeries.find(series=>series.options.borderUpColor==='#d8ae66').data[0].close).toBe(101.5);
  expect(priceSeries.find(series=>series.options.color==='#52d7a28b').data.map((row:{value:number})=>row.value)).toEqual([101,101.5]);
});

it('uses separate native series at every flip and inactive gap, never diagonal bridges', () => {
  const points = ['up','up','down','down','up','none','up','up','down'].map((direction,i) => ({
    timestamp: new Date(Date.UTC(2026,10,i+1)).toISOString(), value: 100+i, direction }));
  const result = supertrendDrawing(points);
  expect(result.segments.map(segment => segment.data.map(row => row.value))).toEqual([[100,101],[102,103],[104],[106,107],[108]]);
  expect(result.markers.map(marker => marker.text)).toEqual(['Sell','Buy','Sell']);
  expect(result.markers.map(marker => marker.time)).toEqual([2,4,8].map(i=>Date.parse(points[i].timestamp)/1000));
});

it('renders a valid native forecast without eligibility metadata',()=>{
  vi.stubGlobal('matchMedia',()=>({}));
  const record=fixture('1Day',5);
  render(<ForecastCandles forecast={record} history={record.history} symbol="RDW" timeframe="1Day" />);
  expect(harness.series.find(series => series.kind === LineSeries && series.options.color === '#f2f4f4').data).toHaveLength(6);
  expect(harness.series.find(series => series.kind === CandlestickSeries && series.options.upColor === '#6ec5cc').data).toHaveLength(5);
  expect(screen.queryByText('Kronos · UNQUALIFIED')).toBeNull();
});

it('clears existing mean, haze, forward candles and conditional trend when a new click has no accepted output', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record=fixture('1Day',5);
  const props={history:record.history,symbol:'RDW',timeframe:'1Day'};
  const {rerender}=render(<ForecastCandles {...props} forecast={record} />);
  expect(harness.series.some(series=>series.kind===LineSeries && series.data.length)).toBe(true);
  rerender(<ForecastCandles {...props} forecast={null} />);
  // Reinitialization retires the old chart; inspect its latest native series.
  const latest=harness.series.slice(-3);
  expect(latest.filter(series=>series.kind===LineSeries).every(series=>series.data.length===0)).toBe(true);
  expect(latest.find(series=>series.kind===CandlestickSeries && series.options.upColor==='#6ec5cc').data).toEqual([]);
});

it('keeps aligned GARCH and Kronos layers visible when their qualification fails', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record = fixture('1Week', 5);
  record.volatilityComparison = { status: 'available', timeframe: '1Week' };
  record.chart!.haze = { status: 'available', mode: 'per_step', originTimestamp: record.history.at(-1)!.timestamp,
    originClose: 101, points: record.points.map(row => ({ timestamp: row.timestamp, center: 102, low: 100, high: 104 })) };
  render(<ForecastCandles forecast={record} symbol="RDW" timeframe="1Week" />);
  expect(harness.series.find(series => series.options.color === '#f2f4f4').data).toHaveLength(6);
  expect(harness.series.find(series => series.options.upColor === '#6ec5cc').data).toHaveLength(5);
  expect(screen.getByRole('region').getAttribute('data-visible-forecast')).toBe('5');
});

function fixture(timeframe: string, horizon: number): Forecast {
  const duration = ({ '15Min': 15 * 60, '1Hour': 3600, '1Day': 86400, '1Week': 7 * 86400 })[timeframe]! * 1000;
  const bar = (i: number) => ({ timestamp: new Date(Date.UTC(2025, 0, 1) + i * duration).toISOString(), open: 100, high: 102, low: 98, close: 101, volume: 1000 });
  const points = Array.from({ length: horizon }, (_, i) => bar(400 + i)), history = Array.from({ length: 400 }, (_, i) => bar(i));
  const record: Forecast = {
    status: 'available', forecastId: timeframe, generatedAt: history.at(-1)!.timestamp, cutoff: history.at(-1)!.timestamp,
    modelRef: 'Kronos-mini', modelRevision: 'fixture', horizon, aggregation: 'arithmetic_mean_of_samples',
    parameters: { historyLimit: 48, sampleCount: 3, seed: 443 }, marketData: { symbol: 'RDW', timeframe, feed: 'iex', fetchedAt: '' },
    history: history.slice(-48), points, warnings: [], runtime: { device: 'fixture', seconds: null },
    chart: { status: 'available', requestedPaths: 3, returnedPaths: 3, validPaths: 3, excludedPaths: 0, contributingPaths: 3,
      anchorPrice: 101, anchorTimestamp: history.at(-1)!.timestamp,
      candles: points.map(row => ({ ...row, close: 102 })),
      trajectories: [0, 1, 2].map(i => ({ sampleIndex: i + 1, terminalDirection: (['down', 'unchanged', 'up'] as const)[i], points: points.map(row => ({ timestamp: row.timestamp, close: [100, 101, 105][i] })) })),
      steps: points.map((row, i) => ({ timestamp: row.timestamp, step: i + 1, mean: 102, median: 101, meanMedianAbs: 1, meanMedianPercent: 100 / 101, p10: 100.2, p25: 100.5, p75: 103, p90: 104.2 })) },
    // The full history is supplied independently to the chart below.
    observedIndicators: { lastClose: 101, sma20: 101 },
  };
  return record;
}

it.each([['15Min', 26], ['1Hour', 7], ['1Day', 5], ['1Week', 5]] as const)('renders %s observed Supertrend and its distinct predicted-OHLC continuation without resetting the viewport', (timeframe, horizon) => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record = fixture(timeframe, horizon);
  const points = record.history.slice(9).map((bar, i) => ({ timestamp: bar.timestamp, value: 99 + i * .2, direction: i < 20 ? 'down' : 'up' }));
  const context = { current: { status: 'unavailable', timeframe }, higher: { status: 'unavailable', timeframe: 'higher' },
    profile: { status: 'unavailable' }, supertrend: { status: 'available', direction: 'up', points,
      projection: record.points.map(row => ({ timestamp: row.timestamp, value: 103, direction: 'up' })) } };
  const props = { forecast: record, symbol: 'RDW', timeframe, context };
  const { rerender } = render(<ForecastCandles {...props} />);
  const up = harness.series.find(series => series.options.color === '#4caf50');
  const down = harness.series.find(series => series.options.color === '#ff5252');
  expect(up.options).toMatchObject({ lineType: LineType.Simple, lineWidth: 2 });
  expect(down.options).toMatchObject({ lineType: LineType.Simple, lineWidth: 2 });
  expect(up.data).toEqual(points.filter(row => row.direction === 'up').map(row => ({ time: Date.parse(row.timestamp)/1000, value: row.value })));
  expect(down.data.filter((row: any) => 'value' in row)).toHaveLength(20);
  expect(up.data.at(-1).time).toBe(Date.parse(record.history.at(-1)!.timestamp)/1000);
  const projected = harness.series.find(series => series.options.color === '#4caf50' && series.options.lineStyle === LineStyle.Dashed);
  expect(projected.options).toMatchObject({ lineType: LineType.Simple, lineWidth: 2 });
  expect(projected.data).toEqual([points.at(-1)!, ...context.supertrend.projection].map(row => ({ time: Date.parse(row.timestamp)/1000, value: row.value })));
  expect(projected.data.at(-1).time).toBe(Date.parse(record.points.at(-1)!.timestamp)/1000);
  expect(harness.series).toHaveLength(9); // Three trend segments, three paths, the mean, and two candle series.
  expect(harness.markers).toMatchObject([{ text: 'Buy', time: Date.parse(points[20].timestamp)/1000, price: points[20].value, direction: 'up' }]);
  fireEvent.wheel(screen.getByRole('region'));
  const resets = harness.ranges.length;
  rerender(<ForecastCandles {...props} context={{ ...context }} />);
  expect(harness.ranges.length).toBe(resets);
});

it.each([['15Min', 26], ['1Hour', 7], ['1Day', 5], ['1Week', 5]] as const)('fits only the intended %s history plus full forecast and keeps model/settings unchanged', (timeframe, horizon) => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record = fixture(timeframe, horizon), before = structuredClone(record), pref = forecastDefaults(timeframe);
  const step = Date.parse(record.history[1].timestamp) - Date.parse(record.history[0].timestamp);
  const history = Array.from({ length: 400 }, (_, i) => ({ ...record.history[0], timestamp: new Date(Date.parse(record.history.at(-1)!.timestamp) - (399 - i) * step).toISOString() }));
  const props = { forecast: record, history, symbol: 'RDW', timeframe };
  const { rerender } = render(<ForecastCandles {...props} />);
  const expected = forecastFitRange(400 - DEFAULT_VISIBLE_HISTORY[timeframe], 399 + horizon, 700);
  expect(harness.ranges.at(-1)).toEqual(expected);
  expect(screen.getByRole('region').getAttribute('data-visible-history')).toBe(String(DEFAULT_VISIBLE_HISTORY[timeframe]));
  expect(screen.getByRole('region').getAttribute('data-visible-forecast')).toBe(String(horizon));
  expect(harness.series.filter(series => series.kind === CandlestickSeries)).toHaveLength(2);
  const futureCandles = harness.series.find(series => series.kind === CandlestickSeries && series.options.upColor === '#6ec5cc');
  expect(futureCandles.data).toEqual(record.chart!.candles!.map(row => ({
    time: Date.parse(row.timestamp) / 1000, open: row.open, high: row.high, low: row.low, close: row.close })));
  expect(harness.series.filter(series => series.kind === LineSeries && series.data.length)).toHaveLength(4);
  expect(harness.series.filter(series => series.options.color === '#26a65b1a')).toHaveLength(0);
  expect(harness.series.filter(series => series.options.color === '#ef53501a')).toHaveLength(0);
  const mean = harness.series.find(series => series.options.color === '#f2f4f4' && series.data[0]?.time === Date.parse(record.chart!.anchorTimestamp) / 1000);
  expect(mean.data[0]).toEqual({ time: Date.parse(record.chart!.anchorTimestamp) / 1000, value: 101 });
  expect(mean.data.slice(1).map((row: any) => row.value)).toEqual(record.chart!.steps.map(row => row.mean));
  fireEvent.wheel(screen.getByRole('region'));
  const count = harness.ranges.length;
  harness.width = 1000;
  harness.size();
  expect(harness.ranges).toHaveLength(count); // User viewport is not reset on resize.
  rerender(<ForecastCandles {...props} context={{ current: { status: 'unavailable', timeframe }, higher: { status: 'unavailable', timeframe: 'higher' }, profile: { status: 'unavailable' } }} />);
  expect(harness.ranges).toHaveLength(count); // Data-only context update is not a fit action.
  fireEvent.click(screen.getByRole('button', { name: 'Reset view' }));
  expect(harness.ranges.at(-1)).toEqual(forecastFitRange(400 - DEFAULT_VISIBLE_HISTORY[timeframe], 399 + horizon, 1000));
  expect(record).toEqual(before);
});

it('keeps native candle layers attached through color, display and visibility changes', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record = fixture('1Day', 5);
  const actual = record.points.map(bar => ({ ...bar, close: 99 }));
  const props = { history: record.history, actual, origin: record.history.at(-1), targets: actual.map(bar => bar.timestamp),
    symbol: 'SPY', timeframe: '1Day', runKey: 'historical-origin' };
  const id = 'kronos-small.ohlc';
  const overlays:ComponentResult[] = [{
    component:id,family:'Kronos Small',use:'Candles',task:'ohlc',status:'complete',phase:'backtest',cutoff:record.cutoff,
    history:record.history,actual,origin:record.history.at(-1)!,targets:props.targets,seconds:1,
    native:{label:'Candles',candles:record,value:0,detail:{},levels:[],lines:[],bands:[]},
  }];
  const chartProps = {...props,overlays};
  const shown = new Set([id]);
  const { rerender } = render(<ForecastCandles {...chartProps} shownModels={shown} />);
  const chart = screen.getByRole('region');
  const before = harness.ranges.at(-1);
  const placements = harness.ranges.length;
  harness.width = 900;
  harness.size();
  expect(harness.ranges).toHaveLength(placements);
  const candles = harness.series.find(series => series.kind === CandlestickSeries && series.options.upColor === '#79cbd188');
  expect(candles.options.visible).toBe(true);
  const originalData = candles.data;
  const optional = harness.series.filter(series => series.kind === LineSeries && series.data.length);
  expect(optional).toHaveLength(4);
  expect(optional.every(series => !series.options.visible)).toBe(true);
  const colors = {[id]:'#eb9db0'};
  rerender(<ForecastCandles {...chartProps} colors={colors} shownModels={new Set()} />);
  expect(candles.data).toBe(originalData);
  expect(candles.options.visible).toBe(false);
  rerender(<ForecastCandles {...chartProps} colors={colors} shownModels={shown} display={{[id]:{mean:true}}} />);
  expect(candles.data).toBe(originalData);
  expect(candles.options.visible).toBe(true);
  expect(candles.options.upColor).toBe('#eb9db088');
  expect(optional.filter(series => series.options.visible)).toHaveLength(1);
  expect(harness.ranges.at(-1)).toEqual(before);
  expect(harness.ranges.at(-1)).toEqual(before);
  harness.width = 700;
  fireEvent.wheel(chart);
  const trend = [{ timestamp: '2024-01-01T00:00:00Z', value: 75, direction: 'up' },
    { timestamp: props.origin!.timestamp, value: 100, direction: 'up' }];
  rerender(<ForecastCandles {...chartProps} shownModels={shown} context={{ current: { status: 'unavailable', timeframe: '1Day' },
    higher: { status: 'unavailable', timeframe: '1Week' }, profile: { status: 'unavailable' },
    supertrend: { status: 'available', direction: 'up', points: trend } }} />);
  expect(screen.getByRole('region')).toBe(chart);
  expect(chart.getAttribute('data-visible-realized')).toBe('5');
  expect(chart.getAttribute('data-origin-visible')).toBe('true');
  expect(chart.getAttribute('data-visible-end')).toBe(actual.at(-1)!.timestamp);
  expect(harness.ranges.at(-1)).toEqual(before);
  expect(harness.series.flatMap(series => series.data).some(row => row.time === Date.parse(trend[0].timestamp) / 1000)).toBe(false);
});
