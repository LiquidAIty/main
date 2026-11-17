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
import { ChartIndicators } from './ChartIndicators';

const harness = vi.hoisted(() => ({ series: [] as any[], ranges: [] as any[], size: (() => {}) as () => void, width: 700, markers: [] as any[] }));
vi.mock('lightweight-charts', async importOriginal => {
  const actual = await importOriginal<typeof import('lightweight-charts')>();
  return { ...actual, createChart: () => {
    let range: { from: number; to: number } | null = null, onRange = () => {};
    const times = () => [...new Set(harness.series.flatMap(series => series.data.map((row: any) => row.time)))].sort((a, b) => a - b);
    const scale = { width: () => harness.width, timeToIndex: (time: number) => times().indexOf(time),
      timeToCoordinate: (time: number) => range ? (times().indexOf(time) - range.from + .5) * harness.width / (range.to - range.from + 1) - 1 : null,
      getVisibleLogicalRange: () => range,
      setVisibleLogicalRange: vi.fn((value: typeof range) => { range = value; harness.ranges.push(value); onRange(); }),
      subscribeSizeChange: (callback: () => void) => { harness.size = callback; },
      subscribeVisibleLogicalRangeChange: (callback: () => void) => { onRange = callback; } };
    return { timeScale: () => scale, addSeries: (kind: unknown, options: any) => {
      const series = { kind, options, data: [] as any[], setData(data: any[]) { this.data = data; },
        applyOptions(next: any) { this.options = { ...this.options, ...next }; }, attachPrimitive: vi.fn((primitive: unknown) => {
          if (primitive instanceof ChartIndicators) vi.spyOn(primitive, 'setTrendSignals').mockImplementation(signals => { harness.markers = signals; });
        }) };
      harness.series.push(series); return series;
    }, removeSeries: (series: any) => { harness.series = harness.series.filter(row => row !== series); }, subscribeCrosshairMove: vi.fn(), remove: vi.fn() };
  } };
});
afterEach(() => { cleanup(); harness.series = []; harness.ranges = []; harness.width = 700; harness.markers = []; vi.unstubAllGlobals(); });

it('uses separate native series at every flip and inactive gap, never diagonal bridges', () => {
  const points = ['up','up','down','down','up','none','up','up','down'].map((direction,i) => ({
    timestamp: new Date(Date.UTC(2026,10,i+1)).toISOString(), value: 100+i, direction }));
  const result = supertrendDrawing(points);
  expect(result.segments.map(segment => segment.data.map(row => row.value))).toEqual([[100,101],[102,103],[104],[106,107],[108]]);
  expect(result.markers.map(marker => marker.text)).toEqual(['Sell','Buy','Sell']);
  expect(result.markers.map(marker => marker.time)).toEqual([2,4,8].map(i=>Date.parse(points[i].timestamp)/1000));
});

it.each(['missing', 'rejected', 'old_rule'])('does not render a %s acceptance as a replay or forward result', state => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record = fixture('1Day', 5);
  record.fitAcceptance = state === 'missing' ? undefined : { rule: state === 'old_rule' ? 'old' : 'terminal_wick_trend_v2', status: state === 'rejected' ? 'rejected' : 'accepted' };
  render(<ForecastCandles forecast={record} history={record.history} symbol="RDW" timeframe="1Day" />);
  expect(harness.series.filter(series=>series.kind===LineSeries).every(series=>series.data.length===0)).toBe(true);
  expect(harness.series.find(series=>series.kind===CandlestickSeries && series.options.upColor==='#6ec5cc').data).toEqual([]);
});

it('clears existing mean, haze, forward candles and conditional trend when a new click has no accepted output', () => {
  vi.stubGlobal('matchMedia', () => ({}));
  const record=fixture('1Day',5);
  const props={history:record.history,symbol:'RDW',timeframe:'1Day'};
  const {rerender}=render(<ForecastCandles {...props} forecast={record} />);
  expect(harness.series.some(series=>series.kind===LineSeries && series.data.length)).toBe(true);
  rerender(<ForecastCandles {...props} forecast={null} />);
  // Reinitialization retires the old chart; inspect its latest native series.
  const latest=harness.series.slice(-4);
  expect(latest.filter(series=>series.kind===LineSeries).every(series=>series.data.length===0)).toBe(true);
  expect(latest.find(series=>series.kind===CandlestickSeries && series.options.upColor==='#6ec5cc').data).toEqual([]);
});

function fixture(timeframe: string, horizon: number): Forecast {
  const duration = ({ '15Min': 15 * 60, '1Hour': 3600, '1Day': 86400, '1Week': 7 * 86400 })[timeframe]! * 1000;
  const bar = (i: number) => ({ timestamp: new Date(Date.UTC(2025, 0, 1) + i * duration).toISOString(), open: 100, high: 102, low: 98, close: 101, volume: 1000 });
  const points = Array.from({ length: horizon }, (_, i) => bar(400 + i)), history = Array.from({ length: 400 }, (_, i) => bar(i));
  const record: Forecast = { fitAcceptance: { rule: 'terminal_wick_trend_v2', status: 'accepted' }, forwardQuality: { status: 'available' }, status: 'available', forecastId: timeframe, generatedAt: history.at(-1)!.timestamp, cutoff: history.at(-1)!.timestamp,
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
  const actual = history.slice(-horizon), prior = { ...record, history: history.slice(-horizon - 48, -horizon), points: actual };
  prior.chart = { ...record.chart!, anchorTimestamp: prior.history.at(-1)!.timestamp,
    steps: record.chart!.steps.map((step, i) => ({ ...step, timestamp: actual[i].timestamp })),
    trajectories: record.chart!.trajectories.map(path => ({ ...path, points: path.points.map((point, i) => ({ ...point, timestamp: actual[i].timestamp })) })) };
  record.recentReplay = { status: 'available', forecast: prior, actual };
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
  expect(harness.series).toHaveLength(7); // Two observed segments, one projected segment, means and candles.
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
  expect(harness.series.filter(series => series.kind === LineSeries && series.data.length)).toHaveLength(2);
  expect(harness.series.filter(series => series.options.color === '#26a65b1a')).toHaveLength(0);
  expect(harness.series.filter(series => series.options.color === '#ef53501a')).toHaveLength(0);
  const mean = harness.series.find(series => series.options.color === '#f2f4f4' && series.data[0]?.time === Date.parse(record.chart!.anchorTimestamp) / 1000);
  const replay = harness.series.find(series => series.options.color === '#f2f4f4' && series !== mean);
  expect(replay.data.slice(1).map((row: any) => row.time)).toEqual(record.recentReplay!.actual!.map(row => Date.parse(row.timestamp) / 1000));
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
