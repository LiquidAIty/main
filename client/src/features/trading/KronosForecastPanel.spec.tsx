// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies explicit forecast submission and activation, stale-response and failure handling, direction-fit requests, compact settings, fixed colors and read-only view actions.
 */
import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import KronosForecastPanel, { candleColorOptions, observedPriceReadout, forecastDefaults, forecastFitRange, forecastCandleData, forecastObservedHistory, garchShadowPoints, recentReplayForecast, type Forecast } from './KronosForecastPanel';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, profileStripGeometry, timeframeZones, type ChartContext } from './ChartIndicators';
import { ForecastBands } from './ForecastBands';
import { applicationFetch } from '../../lib/applicationApi';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));

// Presentation protocol only; never used as broker/model/persistence acceptance.
const forecast: Forecast = {
  fitAcceptance: { rule: 'terminal_wick_trend_v2', status: 'accepted' },
  forwardQuality: { status: 'available' },
  chart: { status: 'available', quality: 'available' } as Forecast['chart'],
  forecastId: 'forecast-one', status: 'invalid_prediction', generatedAt: '2026-11-06T21:00:00Z',
  cutoff: '2026-11-06T21:00:00Z', modelRef: 'Kronos-mini', modelRevision: 'pinned', horizon: 1, aggregation: 'sample',
  parameters: { historyLimit: 128, sampleCount: 1, seed: 443 },
  marketData: { symbol: 'SPY', timeframe: '1Day', feed: 'iex', fetchedAt: '2026-11-06T21:00:00Z' },
  history: [{ timestamp: '2026-11-06T05:00:00Z', open: 100, high: 105, low: 99, close: 103, volume: 1000 }],
  points: [{ timestamp: '2026-11-09T05:00:00+00:00', open: 103, high: 104, low: 102, close: 106, volume: 900, valid: false }],
  warnings: [], runtime: { device: 'cpu', seconds: 1 },
};
afterEach(() => { cleanup(); window.localStorage.clear(); vi.resetAllMocks(); });
const openSettings = () => { const button = screen.getByRole('button', { name: 'Settings' }); if (button.getAttribute('aria-expanded') !== 'true') fireEvent.click(button); };
describe('Kronos forecast presentation', () => {
  it.each([['1Hour',80,12],['2Hour',60,12],['4Hour',90,18],['1Day',40,12]] as const)(
    'migrates old %s operational starts once and sends exact paper parameters, preserving model/seed/GARCH', async (timeframe, input, horizon) => {
      const key='trading.forecast.p.d.c';
      window.localStorage.setItem(key,JSON.stringify({[timeframe]:{historyLimit:'48',horizon:'5',topP:'.75',samples:'16',
        temperature:'.5',topK:'1',seed:'999',modelVariant:'mini',garchReturns:'345'},'1Week':{historyLimit:'57',horizon:'6',samples:'17',topP:'.8'}}));
      vi.mocked(applicationFetch).mockImplementation(async (_url,init)=>new Response(JSON.stringify(init?.method==='POST'
        ? {status:'recent_fit_unavailable'} : {history:[],status:'available'})));
      render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="RDW" timeframe={timeframe} />);
      openSettings();
      expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe(String(input));
      expect((screen.getByLabelText('Forecast length') as HTMLInputElement).value).toBe(String(horizon));
      expect((screen.getByLabelText('Forecast top-k') as HTMLInputElement).disabled).toBe(true);
      fireEvent.click(screen.getByRole('button',{name:'Forecast'}));
      await waitFor(()=>expect(screen.getByRole('status',{name:'Forecast fit status'}).textContent).toBe('No recent fit'));
      const post=vi.mocked(applicationFetch).mock.calls.find(([,init])=>init?.method==='POST')!;
      expect(JSON.parse(String(post[1]?.body))).toMatchObject({timeframe,history_limit:input,horizon,temperature:.6,top_p:.9,top_k:0,sample_count:10,
        seed:999,model_variant:'mini',garch_returns:345,horizon_mode:'manual'});
      expect(JSON.parse(window.localStorage.getItem(key)!)['1Week']).toMatchObject({historyLimit:'57',horizon:'6',samples:'17',topP:'.8'});
      fireEvent.change(screen.getByLabelText('Input lookback'),{target:{value:'77'}});
      cleanup();
      render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="RDW" timeframe={timeframe} />); openSettings();
      expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('77');
    });
  it.each(['15Min', '1Hour', '1Day', '1Week'])('cleans only obsolete %s browser preferences and keeps compact settings', async timeframe => {
    vi.mocked(applicationFetch).mockImplementation(async () => new Response(JSON.stringify({ history: [], status: 'available' })));
    const pref = { ...forecastDefaults(timeframe), historyLimit: '57', seed: '445', temperature: '.65',
      regressionLookback: '40', configuration: 'baseline', colors: { up: '#fff' }, validationContexts: '1,2,3', layers: { paths: true } };
    const key = 'trading.forecast.project-1.deck_builder.trader';
    window.localStorage.setItem(key, JSON.stringify({ [timeframe]: pref }));
    render(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="RDW" timeframe={timeframe} />);
    openSettings();
    expect(screen.getByRole('group', { name: 'Model settings' }).querySelectorAll('input,select')).toHaveLength(9);
    expect(screen.getByRole('complementary').querySelectorAll('p,details,table,input[type=color],input[type=checkbox]')).toHaveLength(0);
    expect(screen.queryByRole('button', { name: 'Data' })).toBeNull();
    expect(screen.queryByLabelText('Saved forecast')).toBeNull();
    expect(screen.queryByLabelText('Saved validation')).toBeNull();
    const saved = JSON.parse(window.localStorage.getItem(key)!)[timeframe];
    expect(saved.historyLimit).toBe('57'); expect(saved.seed).toBe('445'); expect(saved.temperature).toBe('.65');
    for (const key of ['regressionLookback', 'configuration', 'colors', 'validationContexts', 'layers']) expect(saved).not.toHaveProperty(key);
    expect(screen.getByLabelText('Saved test run')).toBeTruthy();
    expect(vi.mocked(applicationFetch).mock.calls.every(([url, init]) =>
      (String(url).includes('/forecast/history?') || String(url).includes('/forecasts?') && String(url).includes('kind=study')) && init?.method !== 'POST')).toBe(true);
  });
  it('submits one direction-fit action, guards double clicks and never overwrites starting settings with a selected candidate', async () => {
    let complete!: (response: Response) => void;
    const response = new Promise<Response>(resolve => { complete = resolve; });
    vi.mocked(applicationFetch).mockImplementation(async (_url, init) => init?.method === 'POST' ? response
      : new Response(JSON.stringify({ history: [], status: 'available' })));
    const props = { projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader', symbol: 'SPY' };
    const { rerender } = render(<KronosForecastPanel {...props} timeframe="1Day" />);
    openSettings();
    fireEvent.click(screen.getByRole('button', { name: 'Forecast' }));
    expect((screen.getByRole('group', { name: 'Model settings' }) as HTMLFieldSetElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: 'Running…' }));
    const posts = vi.mocked(applicationFetch).mock.calls.filter(([, init]) => init?.method === 'POST');
    expect(posts).toHaveLength(1);
    expect(JSON.parse(String(posts[0][1]?.body))).toMatchObject({ select_recent_fit: true, horizon_mode: 'manual', include_replay: true,
      include_volatility: true, seed: 443, temperature: .6, top_p: .9, top_k: 0, history_limit: 40 });
    await act(async () => complete(new Response(JSON.stringify({ ...forecast, status: 'available',
      parameters: { ...forecast.parameters, historyLimit: 48, temperature: .5, topP: .9, sampleCount: 32 }, forwardQuality: { status: 'available' }, chart: { status: 'available', quality: 'available', steps: [] } }))));
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('40');
    expect((screen.getByLabelText('Forecast temperature') as HTMLInputElement).value).toBe('0.6');
    expect((screen.getByLabelText('Forecast top-p') as HTMLInputElement).value).toBe('0.90');
    expect((screen.getByLabelText('Forecast samples') as HTMLInputElement).value).toBe('10');
    expect(screen.getByRole('status', { name: 'Forecast summary' })).toBeTruthy();
    rerender(<KronosForecastPanel {...props} timeframe="1Hour" />);
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('80');
    expect(screen.queryByRole('status', { name: 'Forecast summary' })).toBeNull();
    expect(screen.getByRole('region').title).not.toContain('103');
  });
  it('reports no acceptable fit without plotting an invented forward forecast', async () => {
    vi.mocked(applicationFetch).mockImplementation(async (_url, init) => new Response(JSON.stringify(init?.method === 'POST'
      ? { status: 'recent_fit_unavailable', history: [], points: [], diagnostics: 'No tested context matched direction; no forward forecast was run.' }
      : { history: [], status: 'available' })));
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="RDW" timeframe="1Day" />);
    fireEvent.click(screen.getByRole('button', { name: 'Forecast' }));
    await waitFor(() => expect(screen.getByRole('status', {name: 'Forecast fit status'}).textContent).toBe('No recent fit'));
    expect(screen.queryByRole('status', { name: 'Forecast summary' })).toBeNull();
  });
  it('loads a rejected saved study only as research, without forecasting or changing live settings', async () => {
    const study: Forecast = { ...forecast, forecastId: 'study-one', kind: 'study',
      fitAcceptance: {rule:'terminal_wick_trend_v2',status:'rejected'},
      parameters:{...forecast.parameters,historyLimit:48,temperature:.5,topP:.75,sampleCount:16,seed:445},
      studySummary:{studyId:'test-study',window:'1Day-04',arm:'fixed',split:'development',validPaths:4,requestedPaths:16},
      studyData:{actual:[],indicatorHistory:forecast.history} };
    vi.mocked(applicationFetch).mockImplementation(async url => new Response(JSON.stringify(
      String(url).includes('forecastId=study-one') && String(url).includes('/forecasts?') ? study
      : String(url).includes('kind=study') ? {forecasts:[study],nextOffset:null} : {history:[],status:'available'})));
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day" />);
    openSettings();
    await waitFor(()=>expect(screen.getByRole('option',{name:/1Day-04/})).toBeTruthy());
    const before=window.localStorage.getItem('trading.forecast.p.d.c');
    fireEvent.change(screen.getByLabelText('Saved test run'),{target:{value:'study-one'}});
    await waitFor(()=>expect(screen.getByRole('status',{name:'Forecast summary'}).textContent).toContain('Research'));
    expect(screen.getByRole('status',{name:'Forecast summary'}).textContent).toContain('not live acceptance');
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('40');
    expect(window.localStorage.getItem('trading.forecast.p.d.c')).toBe(before);
    expect(vi.mocked(applicationFetch).mock.calls.some(([,init])=>init?.method==='POST')).toBe(false);
    fireEvent.change(screen.getByLabelText('Saved test run'),{target:{value:''}});
    expect(screen.queryByRole('status',{name:'Forecast summary'})).toBeNull();
  });
  it('stacks both estimated components to exactly the total profile width', () => {
    const rectangles: { fill: string; rect: number[] }[] = [];
    const ctx = { fillStyle: '', globalAlpha: 1, font: '', strokeStyle: '', lineWidth: 0,
      save() {}, restore() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, fillText() {}, setLineDash() {},
      fillRect(...rect: number[]) { rectangles.push({ fill: this.fillStyle, rect }); }, measureText: () => ({ width: 30 }) };
    const context: ChartContext = { current: { status: 'unavailable', timeframe: '1Hour' }, higher: { status: 'unavailable', timeframe: '1Day' },
      profile: { status: 'available', maximum: 100, pocIndex: 0, bins: [
        { low: 10, high: 11, volume: 100, upVolume: 75, downVolume: 25, estimatedDelta: 50 },
        { low: 9, high: 10, volume: 50, upVolume: 20, downVolume: 30, estimatedDelta: -10 }], levels: [{ label: 'POC', price: 10.5 }] } };
    const before = structuredClone(context), indicator = new ChartIndicators(context, { profile: true, zones: false });
    indicator.attached({ requestUpdate() {}, series: { priceToCoordinate: (price: number) => 120 - price * 10 } } as unknown as Parameters<ChartIndicators['attached']>[0]);
    const renderer = indicator.paneViews()[1].renderer();
    renderer.draw({ useMediaCoordinateSpace(draw: any) { draw({ context: ctx, mediaSize: { width: 700, height: 300 } }); } } as Parameters<typeof renderer.draw>[0]);
    expect(rectangles.filter(row => ['#26a65b', '#ef5350'].includes(row.fill))).toEqual([
      { fill: '#26a65b', rect: [540, 10, 120, 9] }, { fill: '#ef5350', rect: [660, 10, 40, 9] },
      { fill: '#26a65b', rect: [540, 20, 32, 9] }, { fill: '#ef5350', rect: [572, 20, 48, 9] },
    ]);
    expect(context).toEqual(before);
  });
  it('labels displaced zones as high/low references without moving the prices', () => {
    const data: ChartContext = { referenceClose: 30, current: { status: 'available', timeframe: '1Hour', high: 20, low: 10 },
      higher: { status: 'available', timeframe: '1Day', high: 25, low: 5 }, profile: { status: 'unavailable' } };
    expect(timeframeZones(data).map(({ label, low, high }) => ({ label, low, high }))).toEqual([
      { label: 'Reference high zone', low: 20, high: 25 }, { label: 'Support zone', low: 5, high: 10 },
    ]);
    expect(timeframeZones({ ...data, referenceClose: 1 })[1].label).toBe('Reference low zone');
  });
  it('persists independent timeframe overrides across remount without a model request', async () => {
    vi.mocked(applicationFetch).mockImplementation(async () => new Response(JSON.stringify({ history: [], forecasts: [], status: 'available' })));
    const props = { projectId: 'project-1', deckId: 'deck_builder', cardId: 'trader', symbol: 'RDW' };
    const { unmount, rerender } = render(<KronosForecastPanel {...props} timeframe="15Min" />);
    openSettings();
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('160');
    fireEvent.change(screen.getByLabelText('Input lookback'), { target: { value: '57' } });
    fireEvent.change(screen.getByLabelText('GARCH returns'), { target: { value: '175' } });
    fireEvent.change(screen.getByLabelText('Forecast length'), { target: { value: '25' } });
    rerender(<KronosForecastPanel {...props} timeframe="1Day" />);
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('40');
    expect((screen.getByLabelText('GARCH returns') as HTMLInputElement).value).toBe('600');
    unmount();
    render(<KronosForecastPanel {...props} timeframe="15Min" />); openSettings();
    expect((screen.getByLabelText('Input lookback') as HTMLInputElement).value).toBe('57');
    expect((screen.getByLabelText('GARCH returns') as HTMLInputElement).value).toBe('175');
    expect((screen.getByLabelText('Forecast length') as HTMLInputElement).value).toBe('25');
    expect(vi.mocked(applicationFetch).mock.calls.every(([, init]) => init?.method !== 'POST')).toBe(true);
  });
  it('requires an equal-horizon same-market replay ending at the current origin', () => {
    const past: Forecast = { ...forecast, history: [{ ...forecast.history[0], timestamp: '2026-11-05T05:00:00Z' }],
      points: [{ ...forecast.points[0], timestamp: forecast.history[0].timestamp }] };
    const current: Forecast = { ...forecast, recentReplay: { status: 'available', forecast: past, actual: forecast.history } };
    const before = structuredClone(current);
    expect(recentReplayForecast(current)).toBe(past);
    expect(recentReplayForecast({ ...current, horizon: 2 })).toBeNull();
    expect(recentReplayForecast({ ...current, recentReplay: { ...current.recentReplay!, forecast: { ...past, marketData: { ...past.marketData, timeframe: '1Hour' } } } })).toBeNull();
    expect(recentReplayForecast({ ...current, recentReplay: { ...current.recentReplay!, actual: [{ ...forecast.history[0], timestamp: '2026-11-07T05:00:00Z' }] } })).toBeNull();
    expect(current).toEqual(before);
  });
  it('uses only aligned per-step GARCH prices centered on the ensemble mean', () => {
    const retained: Forecast = { ...forecast, volatilityComparison: { status: 'available', timeframe: '1Day' },
      chart: { status: 'available', contributingPaths: 1, requestedPaths: 1, returnedPaths: 1, validPaths: 1, excludedPaths: 0,
        anchorPrice: 103, anchorTimestamp: forecast.history[0].timestamp, trajectories: [],
        steps: [{ timestamp: forecast.points[0].timestamp, step: 1, mean: 106, median: 105, p10: 104, p25: 104, p75: 107, p90: 108, meanMedianAbs: 1, meanMedianPercent: 100 / 105 }],
        haze: { status: 'available', mode: 'per_step', originTimestamp: forecast.history[0].timestamp, originClose: 103,
          points: [{ timestamp: forecast.points[0].timestamp, low: 98, center: 106, high: 109 }] } } };
    const before = structuredClone(retained);
    expect(garchShadowPoints(retained)).toEqual([{ timestamp: forecast.points[0].timestamp, low: 98, center: 106, high: 109 }]);
    expect(retained).toEqual(before);
    for (const changed of [
      { ...retained, marketData: { ...retained.marketData, timeframe: '1Hour' } },
      { ...retained, history: [{ ...retained.history[0], close: 104 }] },
      { ...retained, points: [{ ...retained.points[0], timestamp: '2026-11-10T05:00:00Z' }] },
      { ...retained, chart: { ...retained.chart!, haze: { ...retained.chart!.haze!, mode: 'cumulative' } } },
      forecast,
    ]) expect(garchShadowPoints(changed)).toEqual([]);
  });
  it('paints exact per-step boundaries continuously, clips the profile, and preserves coordinates through scaling', () => {
    const points = [{ timestamp: '2026-11-09T05:00:00Z', low: 95, high: 107 },
      { timestamp: '2026-11-10T05:00:00Z', low: 101, high: 103 }];
    const before = structuredClone(points);
    for (const scale of [1, 2]) {
      const ctx = { save: vi.fn(), restore: vi.fn(), beginPath: vi.fn(), rect: vi.fn(), clip: vi.fn(),
        moveTo: vi.fn(), lineTo: vi.fn(), closePath: vi.fn(), fill: vi.fn(), fillRect: vi.fn(), stroke: vi.fn(), fillStyle: '' };
      const shadow = new ForecastBands(points, true, true, 'rgba(181,143,224,.17)');
      shadow.attached({ requestUpdate: vi.fn(), series: { priceToCoordinate: (price: number) => (200 - price) * scale },
        chart: { timeScale: () => ({ timeToCoordinate: (time: number) => time === Date.parse(points[0].timestamp) / 1000 ? 10 * scale : 30 * scale }) },
      } as unknown as Parameters<ForecastBands['attached']>[0]);
      const view = shadow.paneViews()[0], renderer = view.renderer();
      const target = { useMediaCoordinateSpace(draw: (scope: { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }) => void) {
        draw({ context: ctx as unknown as CanvasRenderingContext2D, mediaSize: { width: 700 * scale, height: 300 } });
      } } as Parameters<typeof renderer.draw>[0];
      renderer.draw(target);
      expect(view.zOrder()).toBe('bottom');
      expect(ctx.rect).toHaveBeenCalledWith(0, 0, 700 * scale - 160, 300);
      expect(ctx.moveTo).toHaveBeenCalledWith(10 * scale, 105 * scale);
      expect(ctx.lineTo.mock.calls).toEqual([[30 * scale, 99 * scale], [30 * scale, 97 * scale], [10 * scale, 93 * scale]]);
      expect(ctx.fill).toHaveBeenCalledTimes(1);
      expect(ctx.stroke).not.toHaveBeenCalled();
      expect(ctx.fillStyle).toBe('rgba(181,143,224,.17)');
      expect(shadow.autoscaleInfo()).toEqual({ priceRange: { minValue: 95, maxValue: 107 } });
      shadow.setOptions(false, true); ctx.fill.mockClear(); renderer.draw(target);
      expect(ctx.fill).not.toHaveBeenCalled(); expect(shadow.autoscaleInfo()).toBeNull();
    }
    expect(points).toEqual(before);
  });
  it.each([true, false])('gives only coincident bounds a centered three-pixel marker (collapsed=%s)', collapsed => {
    const context: ChartContext = { current: { status: 'available', timeframe: '15Min', high: 20, low: 10 },
      higher: { status: 'available', timeframe: '1Hour', high: collapsed ? 20 : 25, low: collapsed ? 10 : 5 }, profile: { status: 'unavailable' } };
    const before = structuredClone(context);
    const rectangles: { coordinates: number[]; alpha: number }[] = [];
    const canvas = { globalAlpha: 1, fillStyle: '', save() {}, restore() {},
      fillRect(...coordinates: number[]) { rectangles.push({ coordinates, alpha: this.globalAlpha }); } };
    const indicator = new ChartIndicators(context, { profile: true, zones: true });
    indicator.attached({ series: { priceToCoordinate: (price: number) => 100 - price }, requestUpdate: vi.fn() } as unknown as Parameters<ChartIndicators['attached']>[0]);
    const renderer = indicator.paneViews()[0].renderer();
    renderer.draw({ useMediaCoordinateSpace(draw: (scope: { context: CanvasRenderingContext2D; mediaSize: { width: number; height: number } }) => void) {
      draw({ context: canvas as unknown as CanvasRenderingContext2D, mediaSize: { width: 700, height: 300 } });
    } } as Parameters<typeof renderer.draw>[0]);
    expect(rectangles).toEqual(collapsed ? [
      { coordinates: [0, 78.5, 540, 3], alpha: .45 }, { coordinates: [0, 88.5, 540, 3], alpha: .45 },
    ] : [{ coordinates: [0, 75, 540, 5], alpha: .12 }, { coordinates: [0, 90, 540, 5], alpha: .12 }]);
    expect(context).toEqual(before);
  });
  it.each([['5Min', '1Min'], ['15Min', '5Min'], ['1Hour', '15Min'], ['1Day', '1Hour'], ['1Week', '1Day'], ['1Month', '1Week']])(
    'shows loading then the required profile source for %s without forecasting', async (timeframe, sourceFrame) => {
      let complete!: (response: Response) => void;
      const contextResponse = new Promise<Response>(resolve => { complete = resolve; });
      vi.mocked(applicationFetch).mockImplementation(async url => String(url).includes('context=true') ? contextResponse
        : new Response(JSON.stringify(String(url).includes('/history?') ? { history: forecast.history, status: 'available', feed: 'iex' } : { forecasts: [] })));
      render(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="RDW" timeframe={timeframe} />);
      await waitFor(() => expect(vi.mocked(applicationFetch).mock.calls.some(([url]) => String(url).includes('context=true'))).toBe(true));
      expect(screen.getByRole('status', { name: 'Volume profile status' }).textContent).toBe('Loading volume profile…');
      await act(async () => { complete(new Response(JSON.stringify({ chartContext: {
        current: { status: 'available', timeframe, high: 105, low: 99 }, higher: { status: 'unavailable', timeframe: 'higher' },
        profile: { status: 'available', maximum: 100, bins: [], source: { timeframe: sourceFrame, barCount: 123, feed: 'iex' } },
      } }))); });
      expect(screen.queryByRole('status', { name: 'Volume profile status' })).toBeNull();
      expect(screen.queryByRole('button', { name: 'Data' })).toBeNull();
      expect(vi.mocked(applicationFetch).mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true);
    });
  it('highlights only the spans between the two observed highs and lows without changing their values', () => {
    const context: ChartContext = { referenceClose: 7.735, current: { status: 'available', timeframe: '1Day', high: 8.04, low: 7.46 },
      higher: { status: 'available', timeframe: '1Week', high: 8.71, low: 7.06 }, profile: { status: 'unavailable' } };
    const before = structuredClone(context);
    expect(timeframeZones(context)).toMatchObject([
      { label: 'Resistance zone', low: 8.04, high: 8.71, color: OBSERVED_CANDLE_COLORS.down },
      { label: 'Support zone', low: 7.06, high: 7.46, color: OBSERVED_CANDLE_COLORS.up },
    ]);
    expect(context).toEqual(before);
    expect(timeframeZones({ ...context, higher: { ...context.higher, status: 'unavailable' } })).toEqual([]);
    expect(timeframeZones(null)).toEqual([]);
    expect(timeframeZones({ ...context, current: context.higher, higher: context.current })).toEqual(timeframeZones(context));
  });
  it('renders original predicted OHLC without substituting sampled-close quartiles or extrema', () => {
    const retained = { ...forecast, points: [{ ...forecast.points[0], open: 102, high: 108, low: 99, close: 106, valid: true }],
      samplePaths: [80, 100, 120, 160].map((close, i) => ({ sampleIndex: i + 1, valid: i !== 3,
        points: [{ ...forecast.points[0], close }] })) };
    const before = structuredClone(retained);
    expect(forecastCandleData(retained.points)).toEqual([
      { time: Date.parse(retained.points[0].timestamp) / 1000, open: 102, high: 108, low: 99, close: 106 },
    ]);
    expect(retained).toEqual(before);
  });
  it('does not fabricate missing or invalid OHLC', () => {
    const points = [forecast.points[0], { ...forecast.points[0], close: null }];
    expect(forecastCandleData(points)).toEqual(points.map(point => ({ time: Date.parse(point.timestamp) / 1000 })));
  });
  it.each([10, 20])('preserves every OHLC value and target timestamp for %s future candles', horizon => {
    const points = Array.from({ length: horizon }, (_, i) => ({ ...forecast.points[0],
      timestamp: new Date(Date.UTC(2026, 10, 9 + i)).toISOString(), open: 100 + i, close: 102 + i,
      high: 103 + i, low: 99 + i, valid: true }));
    expect(forecastCandleData(points)).toEqual(points.map(({ timestamp, open, high, low, close }) => ({
      time: Date.parse(timestamp) / 1000, open, high, low, close,
    })));
  });
  it.each([
    ['Forecast length', '20'], ['Input lookback', '38'], ['Forecast samples', '40'],
    ['Forecast temperature', '0.65'], ['Forecast top-p', '0.8'], ['Forecast seed', '446'],
  ])('lets %s be cleared and replaced without forcing zero or running a model', async (label, replacement) => {
    vi.mocked(applicationFetch).mockResolvedValue(new Response(JSON.stringify({ history: [], forecasts: [], status: 'available' })));
    render(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="RDW" timeframe="1Day" />);
    openSettings();
    const input = screen.getByLabelText(label) as HTMLInputElement;
    fireEvent.change(input, { target: { value: '' } });
    expect(input.value).toBe('');
    const button = screen.getByRole('button', { name: 'Forecast' });
    expect(button.hasAttribute('disabled')).toBe(true);
    fireEvent.click(button);
    fireEvent.change(input, { target: { value: replacement } });
    expect(input.value).toBe(replacement);
    expect(button.hasAttribute('disabled')).toBe(false);
    expect(vi.mocked(applicationFetch).mock.calls.every(([, init]) => init?.method !== 'POST')).toBe(true);
  });
  it('removes integer leading zeros and sends edited settings as numbers only on Forecast', async () => {
    vi.mocked(applicationFetch).mockImplementation(async (_url, init) => new Response(JSON.stringify(
      init?.method === 'POST' ? forecast : { history: [], forecasts: [], status: 'available' })));
    render(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="SPY" timeframe="1Day" />);
    openSettings();
    fireEvent.change(screen.getByLabelText('Forecast length'), { target: { value: '020' } });
    fireEvent.change(screen.getByLabelText('Forecast samples'), { target: { value: '040' } });
    expect((screen.getByLabelText('Forecast length') as HTMLInputElement).value).toBe('20');
    expect((screen.getByLabelText('Forecast samples') as HTMLInputElement).value).toBe('40');
    for (const invalid of ['0', '65', '1.5']) {
      fireEvent.change(screen.getByLabelText('Forecast length'), { target: { value: invalid } });
      expect(screen.getByRole('button', { name: 'Forecast' }).hasAttribute('disabled')).toBe(true);
    }
    fireEvent.change(screen.getByLabelText('Forecast length'), { target: { value: '20' } });
    fireEvent.click(screen.getByRole('button', { name: 'Forecast' }));
    await waitFor(() => expect(vi.mocked(applicationFetch).mock.calls.some(([, init]) => init?.method === 'POST')).toBe(true));
    const [, init] = vi.mocked(applicationFetch).mock.calls.find(([, init]) => init?.method === 'POST')!;
    expect(JSON.parse(String(init?.body))).toMatchObject({ horizon: 20, sample_count: 40, history_limit: 40,
      temperature: .6, top_p: .9, top_k: 0, seed: 443, include_volatility: true, include_replay: true });
  });
  it('pins the profile strip and fits only the displayed endpoint with an eight-pixel gutter', () => {
    for (const width of [420, 700, 1200]) {
      const strip = profileStripGeometry(width)!;
      expect(strip).toEqual({ left: width - 160, width: 160, right: width });
      for (const displayed of [10, 20]) {
        const lastIndex = 47 + displayed;
        const range = forecastFitRange(0, lastIndex, width);
        const spacing = width / (range.to - range.from + 1);
        const candleCenter = (lastIndex - range.from + .5) * spacing - 1;
        expect(strip.left - (candleCenter + .4 * spacing)).toBeCloseTo(8);
      }
    }
    expect(profileStripGeometry(0)).toBeNull();
  });
  it('does not draw invalid predictions as valid candles and does not mutate them', () => {
    const before = JSON.stringify(forecast);
    const data = forecastCandleData(forecast.points);
    expect(data).toEqual([{ time: Date.parse(forecast.points[0].timestamp) / 1000 }]);
    expect('open' in data[0]).toBe(false);
    expect(JSON.stringify(forecast)).toBe(before);
  });
  it('aligns actuals by instant even when the provider uses Z instead of +00:00', () => {
    const actual = forecastCandleData([{ ...forecast.history[0], timestamp: '2026-11-09T05:00:00Z' }]);
    expect(actual[0].time).toBe(forecastCandleData(forecast.points)[0].time);
    expect(actual[0]).toMatchObject({ open: 100, close: 103 });
  });
  it('keeps run input isolated from current market candles and appends only explicit comparison data', () => {
    const original = structuredClone(forecast);
    const later = { ...forecast.history[0], timestamp: forecast.points[0].timestamp, close: 102 };
    const latest = { ...later, timestamp: '2026-11-10T05:00:00Z', close: 110 };
    const rows = forecastObservedHistory(forecast.history,
      [latest, { ...later, timestamp: '2026-11-09T05:00:00Z', close: 104 }, { ...forecast.history[0], close: 999 }], [later]);
    expect(rows.map(row => row.close)).toEqual([103, 102]);
    expect(rows.at(-1)?.timestamp).toBe(later.timestamp);
    expect(forecastObservedHistory(forecast.history, [latest, later], [])).toEqual(forecast.history);
    expect(forecast).toEqual(original);
  });
  it('labels the actual observed series close without substituting the forecast-origin close', () => {
    const later = { ...forecast.history[0], timestamp: '2026-11-13T05:00:00Z', close: 7.735 };
    const original = structuredClone(forecast.history);
    const readout = observedPriceReadout([], [later], [], 'iex')!;
    expect(readout.bar).toEqual(later);
    expect(readout.description).toContain('Observed close 7.735 (axis 7.74)');
    expect(readout.description).toContain('market history · iex · bar start 2026-11-13T05:00:00Z');
    expect(readout.description).toContain('not a live quote');
    expect(observedPriceReadout(forecast.history, [], [], 'iex')?.description).toContain('saved input');
    expect(observedPriceReadout(forecast.history, [later], [], 'iex')?.bar).toEqual(forecast.history[0]);
    expect(observedPriceReadout(forecast.history, [later], [later], 'iex')?.description).toContain('saved comparison actuals');
    expect(forecast.history).toEqual(original);
  });
  it('keeps historical green/red independent of the selected forecast palette', () => {
    const colors = { up: '#12ab34', down: '#ef1234' };
    expect(candleColorOptions(OBSERVED_CANDLE_COLORS)).toMatchObject({ upColor: '#26a65b', downColor: '#ef5350', borderUpColor: '#26a65b', wickDownColor: '#ef5350' });
    expect(candleColorOptions(colors)).toEqual({ upColor: '#12ab34', downColor: '#ef1234', borderUpColor: '#12ab34', borderDownColor: '#ef1234', wickUpColor: '#12ab34', wickDownColor: '#ef1234' });
  });
  it('captures edited next-run parameters and ignores a late response after ticker/timeframe changes', async () => {
    let complete!: (response: Response) => void;
    const response = new Promise<Response>(resolve => { complete = resolve; });
    vi.mocked(applicationFetch).mockImplementation(async (url, init) => init?.method === 'POST' ? response
      : new Response(JSON.stringify(String(url).includes('/history?') ? { history: [], status: 'available' } : { forecasts: [] })));
    const { rerender } = render(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="SPY" timeframe="1Day" />);
    openSettings();
    fireEvent.change(screen.getByLabelText('Input lookback'), { target: { value: '48' } });
    fireEvent.change(screen.getByLabelText('Forecast samples'), { target: { value: '8' } });
    fireEvent.change(screen.getByLabelText('Forecast temperature'), { target: { value: '0.6' } });
    fireEvent.change(screen.getByLabelText('Forecast length'), { target: { value: '10' } });
    fireEvent.click(screen.getByRole('button', { name: 'Forecast' }));
    const post = vi.mocked(applicationFetch).mock.calls.find(([, init]) => init?.method === 'POST')!;
    expect(JSON.parse(String(post[1]?.body))).toMatchObject({ history_limit: 48, sample_count: 8, temperature: .6, horizon: 10 });
    rerender(<KronosForecastPanel projectId="project-1" deckId="deck_builder" cardId="trader" symbol="RDW" timeframe="1Hour" />);
    await act(async () => { complete(new Response(JSON.stringify(forecast))); });
    expect(screen.queryByText(/Forecast complete/)).toBeNull();
    expect(screen.getByRole('region', { name: 'Interactive forecast candle chart' }).title).not.toContain('103');
    expect(screen.getByRole('button', { name: 'Forecast' }).hasAttribute('disabled')).toBe(false);
  });
});
