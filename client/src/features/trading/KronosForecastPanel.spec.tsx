// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies explicit forecast submission and activation, stale-response and failure handling, direction-fit requests, compact settings, fixed colors and read-only view actions.
 */
import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import KronosForecastPanel, { candleColorOptions, observedPriceReadout, forecastDefaults, forecastFitRange, forecastCandleData, forecastObservedHistory, garchShadowPoints, type Forecast } from './KronosForecastPanel';
import { ChartIndicators, OBSERVED_CANDLE_COLORS, profileStripGeometry, timeframeZones, type ChartContext } from './ChartIndicators';
import { ForecastBands } from './ForecastBands';
import { applicationFetch } from '../../lib/applicationApi';
vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));

// Presentation protocol only; never used as broker/model/persistence acceptance.
const forecast: Forecast = {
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
async function selectModel(name: string) {
  const checkbox = await screen.findByRole<HTMLInputElement>('checkbox', { name: `Selected ${name}` });
  if (!checkbox.checked) fireEvent.click(checkbox);
}
describe('Kronos forecast presentation', () => {
  it('passes the saved daily Kronos Base paths to Options', async () => {
    const bar={...forecast.history[0],availableAfter:forecast.cutoff};
    const targets=[forecast.points[0].timestamp];
    const component='kronos-base.ohlc';
    const send=vi.fn();
    vi.mocked(applicationFetch).mockImplementation(async (url,init)=>{
      const path=String(url);
      if(path.includes('/models?'))return Response.json({models:[{id:component,family:'Kronos Base',group:'Foundation',use:'Candles',task:'ohlc'}]});
      if(path.includes('/history?'))return Response.json({history:[bar],status:'available',feed:'iex'});
      if(path.endsWith('/workbench-runs')||path.includes('/workbench-runs/'))return Response.json({workbenchRunId:'fixture-run',status:'completed'});
      expect(JSON.parse(String(init?.body))).toMatchObject({component,operation:'current'});
      return Response.json({component,status:'complete',phase:'current',task:'ohlc',family:'Kronos Base',
        forecastId:forecast.forecastId,cutoff:bar.availableAfter,origin:bar,history:[bar],actual:[],targets,
        native:{label:'Sampled candles',lines:[],bands:[],levels:[],candles:{...forecast,
          chart:{status:'available',quality:'available',steps:[],trajectories:[]},
          samplePaths:[{sampleIndex:1,valid:true,points:[{...forecast.points[0],high:107,valid:true}]}]}}});
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day"
      backtestEnabled={false} onUseOptionsForecast={send}/>);
    const model=await screen.findByRole('group',{name:'Kronos Base Candles'});
    await selectModel('Kronos Base Candles');
    fireEvent.click(within(model).getByRole('button',{name:'Expand details for Kronos Base Candles'}));
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    fireEvent.click(await within(model).findByRole('button',{name:'Use in Options'}));
    expect(send).toHaveBeenCalledWith(forecast.forecastId,targets);
  });

  it('runs the current forecast when a checked daily bot is invalid at 1H', async () => {
    const bar={...forecast.history[0],availableAfter:'2026-11-06T21:00:00Z'};
    const work: Array<Record<string,unknown>>=[];
    vi.mocked(applicationFetch).mockImplementation(async (url,init)=>{
      const path=String(url);
      if(path.includes('/models?'))return Response.json({
        models:[{id:'bolt.sequence',family:'Chronos-Bolt',group:'Foundation',use:'Price path',task:'sequence'}],
        bots:[{id:'turtle',name:'Turtle',rules:'Daily breakout'}],
      });
      if(path.includes('/history?'))return Response.json({history:[bar],status:'available'});
      if(path.endsWith('/workbench-runs')){
        work.push(JSON.parse(String(init?.body)));
        return Response.json({workbenchRunId:'fixture-run',status:'running'});
      }
      if(path.includes('/workbench-runs/fixture-run?'))return Response.json({workbenchRunId:'fixture-run',status:'completed'});
      const args=JSON.parse(String(init?.body));
      work.push({...args,path});
      return Response.json({status:'complete',component:args.component,cutoff:bar.availableAfter,origin:bar,history:[bar],
        actual:[],targets:[bar.timestamp],seconds:1,native:{label:'Model result',lines:[],levels:[],bands:[]}});
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Hour"/>);
    fireEvent.click(screen.getByRole('tab',{name:/Trading Bots/}));
    await screen.findByRole('option',{name:'Turtle'});
    fireEvent.change(screen.getByLabelText('Historical strategy'),{target:{value:'turtle'}});
    fireEvent.click(screen.getByRole('tab',{name:/Forecast Models/}));
    await selectModel('Chronos-Bolt Price path');
    expect(screen.getByRole('status',{name:'Backtest run status'}).textContent).toContain('daily timeframe');
    expect(screen.getByRole('button',{name:'Run'})).toHaveProperty('disabled',false);
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    await waitFor(()=>expect(screen.getByRole('status',{name:'Forecast run status'}).textContent).toContain('1/1 complete'));
    expect(work).toHaveLength(2);
    expect(work[0]).toMatchObject({current:['bolt.sequence'],historical:[],bot:null});
    expect(work[1]).toMatchObject({operation:'current',component:'bolt.sequence',workbenchRunId:'fixture-run'});
  });

  it('ends candle and volume loading when every selected historical window fails', async () => {
    const bar={...forecast.history[0],availableAfter:'2026-11-06T21:00:00Z'};
    let finish!:()=>void;
    const waitForFailure=new Promise<void>(done=>{finish=done;});
    vi.mocked(applicationFetch).mockImplementation(async (url)=>{
      const path=String(url);
      if(path.includes('/models?'))return Response.json({
        models:[{id:'bolt.sequence',family:'Chronos-Bolt',group:'Foundation',use:'Price path',task:'sequence'}],
      });
      if(path.includes('/history?'))return Response.json({history:[bar],status:'available'});
      if(path.endsWith('/workbench-runs'))return Response.json({workbenchRunId:'fixture-run',status:'running'});
      if(path.includes('/workbench-runs/fixture-run?'))return Response.json({workbenchRunId:'fixture-run',status:'failed'});
      await waitForFailure;
      return Response.json({status:'unavailable',reason:'Historical origin unavailable'});
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day"/>);
    await selectModel('Chronos-Bolt Price path');
    await waitFor(()=>expect(screen.getByRole('button',{name:'Run'})).toHaveProperty('disabled',false));
    fireEvent.click(screen.getByRole('checkbox',{name:'Forecast'}));
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    expect(screen.getByText('Loading historical candles…')).toBeTruthy();
    await act(async()=>finish());
    await screen.findByText('Historical candles unavailable');
    expect(screen.queryByText('Loading historical candles…')).toBeNull();
    expect(screen.getByRole('status',{name:'Volume profile status'}).textContent).toBe('Volume profile unavailable');
    expect(screen.getByRole('status',{name:'Backtest run status'}).textContent).toContain('3 unsuccessful');
  });

  it('runs selected current and historical models, isolates an error, and preserves selection when changing layers or saving a setup', async () => {
    const models=[{id:'kronos-small.ohlc',family:'Kronos Small',group:'Foundation',use:'Candles',task:'ohlc'},
      {id:'bolt.sequence',family:'Chronos-Bolt',group:'Foundation',use:'Price path',task:'sequence'},
      {id:'failure',family:'Unavailable model',group:'Foundation',use:'Price path',task:'sequence'}];
    const calls:any[]=[];
    const bar={...forecast.history[0],availableAfter:'2026-11-06T21:00:00Z'};
    let release!:()=>void;
    const pending=new Promise<void>(done=>{release=done;});
    vi.mocked(applicationFetch).mockImplementation(async (url,init)=>{
      if(String(url).includes('/models?')) return new Response(JSON.stringify({models}));
      if(String(url).includes('/history?')) return new Response(JSON.stringify({history:[bar],status:'available',feed:'iex'}));
      if(String(url).endsWith('/workbench-runs'))return Response.json({workbenchRunId:'fixture-run',status:'running'});
      if(String(url).includes('/workbench-runs/fixture-run?')) return Response.json({workbenchRunId:'fixture-run',status:'partial',
        configuration:{symbol:'SPY',timeframe:'1Day',dataCutoff:bar.availableAfter},unresolvedSlots:[]});
      const args=JSON.parse(String(init?.body));calls.push(args);
      if(args.operation==='backtest') await pending;
      return new Response(JSON.stringify({status:args.component==='failure'?'error':'complete',reason:args.component==='failure'?'Test dependency':undefined,
        component:args.component,task:'ohlc',family:'Kronos Small',cutoff:bar.availableAfter,origin:bar,history:[bar],actual:[],targets:[forecast.points[0].timestamp],
        native:{label:'Ensemble mean',lines:[],levels:[],bands:[],...(args.component==='kronos-small.ohlc'
          ? {candles:{chart:{status:'available',candles:[bar],
            steps:[{timestamp:bar.timestamp,mean:103,p10:100,p90:105}],trajectories:[{points:[{timestamp:bar.timestamp,close:103}]}]}}} : {})},seconds:1}));
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day"/>);
    await selectModel('Kronos Small Candles');
    await selectModel('Chronos-Bolt Price path');
    await waitFor(()=>expect((screen.getByRole('button',{name:'Run'}) as HTMLButtonElement).disabled).toBe(false));
    const extra = screen.getByLabelText('Selected Unavailable model Price path');
    expect((extra as HTMLInputElement).checked).toBe(false);
    fireEvent.click(extra);
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    const kronos = within(screen.getByRole('group',{name:'Kronos Small Candles'}));
    const bolt = within(screen.getByRole('group',{name:'Chronos-Bolt Price path'}));
    await kronos.findByLabelText('Forecast complete');
    await screen.findByLabelText('Forecast error · Test dependency');
    await bolt.findByLabelText('Forecast complete');
    expect(screen.getByRole('button',{name:'Running…'})).toBeTruthy();
    expect(screen.getByRole('status',{name:'Forecast run status'}).textContent).toBe('Forecast · 2/3 complete · 1 unsuccessful');
    expect(screen.getByRole('status',{name:'Backtest run status'}).textContent).toBe('Backtest · Running · 0/9 complete');
    const count=calls.length;
    const chart = screen.getByLabelText('Interactive forecast candle chart');
    const show = kronos.getByLabelText('Show on chart Kronos Small Candles');
    const showBolt = bolt.getByLabelText('Show on chart Chronos-Bolt Price path');
    const include = kronos.getByRole('checkbox',{name:'Selected Kronos Small Candles'});
    fireEvent.click(include);
    expect(kronos.getByLabelText('Forecast complete')).toBeTruthy();
    expect((show as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByRole('button',{name:'Running…'})).toBeTruthy();
    fireEvent.click(include);
    if(show.getAttribute('aria-pressed')!=='true')fireEvent.click(show);
    if(showBolt.getAttribute('aria-pressed')!=='true')fireEvent.click(showBolt);
    fireEvent.click(show);
    expect(show.getAttribute('aria-pressed')).toBe('false');
    expect((kronos.getByRole('checkbox',{name:'Selected Kronos Small Candles'}) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(kronos.getByRole('button',{name:'Focus this model Kronos Small Candles'}));
    expect(show.getAttribute('aria-pressed')).toBe('true');
    expect(showBolt.getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(bolt.getByRole('button',{name:'Focus this model Chronos-Bolt Price path'}));
    expect(screen.getAllByRole('button',{name:/Exit Focus/})).toHaveLength(1);
    fireEvent.click(bolt.getByRole('button',{name:'Exit Focus for Chronos-Bolt Price path'}));
    expect(show.getAttribute('aria-pressed')).toBe('false');
    expect(showBolt.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(kronos.getByRole('button',{name:'Model color for Kronos Small Candles'}));
    expect(kronos.getByRole('group',{name:'Color palette for Kronos Small Candles'})).toBeTruthy();
    fireEvent.click(kronos.getByRole('button',{name:'Rose for Kronos Small Candles'}));
    fireEvent.click(kronos.getByRole('button',{name:'Model settings for Kronos Small Candles'}));
    expect(kronos.getByText('12 bars · shared run setting')).toBeTruthy();
    expect((kronos.getByRole('checkbox',{name:'Candles for Kronos Small Candles'}) as HTMLInputElement).checked).toBe(true);
    expect((kronos.getByRole('checkbox',{name:'Mean close for Kronos Small Candles'}) as HTMLInputElement).checked).toBe(false);
    const samples=kronos.getByRole('checkbox',{name:'Sampled paths for Kronos Small Candles'});
    expect((samples as HTMLInputElement).checked).toBe(false);
    fireEvent.click(samples);
    fireEvent.click(screen.getByRole('button',{name:'Show selected'}));
    expect(show.getAttribute('aria-pressed')).toBe('true');
    fireEvent.click(show);
    fireEvent.click(kronos.getByRole('button',{name:'Expand details for Kronos Small Candles'}));
    expect(kronos.getByText('Ensemble mean')).toBeTruthy();
    const divider=screen.getByRole('separator',{name:'Resize chart and model palette'});
    const chartPercent=Number(divider.getAttribute('aria-valuenow'));
    fireEvent.keyDown(divider,{key:'ArrowDown'});
    expect(divider.getAttribute('aria-valuenow')).toBe(String(chartPercent+4));
    fireEvent.keyDown(divider,{key:'ArrowUp'});
    expect(divider.getAttribute('aria-valuenow')).toBe(String(chartPercent));
    fireEvent.click(screen.getByRole('button',{name:/Expand chart/}));
    expect(screen.queryByRole('combobox',{name:'Forecast view'})).toBeNull();
    expect(screen.getByRole('region',{name:'Interactive forecast candle chart'})).toBe(chart);
    fireEvent.click(screen.getByRole('button',{name:/Show model results/}));
    expect(screen.getByRole('combobox',{name:'Forecast view'})).toBeTruthy();
    fireEvent.change(screen.getByRole('textbox',{name:'Find a model'}),{target:{value:'Kronos Small'}});
    expect(screen.queryByRole('group',{name:'Chronos-Bolt Price path'})).toBeNull();
    fireEvent.click(screen.getByRole('tab',{name:/Forecast Models/}));
    expect(screen.getByRole('group',{name:'Chronos-Bolt Price path'})).toBeTruthy();
    expect(calls).toHaveLength(count);
    fireEvent.click(kronos.getByRole('button',{name:'Focus this model Kronos Small Candles'}));
    fireEvent.click(screen.getByRole('button',{name:'Setups'}));
    fireEvent.change(screen.getByLabelText('Setup name'),{target:{value:'Daily'}});
    fireEvent.click(screen.getByRole('button',{name:'Save setup'}));
    const setup=JSON.parse(localStorage.getItem('trading.forecast.setups.projectId=p&deckId=d&cardId=c')!).Daily;
    expect(setup.models).toContain('kronos-small.ohlc');expect(setup.visible).not.toContain('kronos-small.ohlc');
    expect(setup.colors).toEqual({'kronos-small.ohlc':'#eb9db0'});
    expect(setup.chartShare).toBeCloseTo(chartPercent/100);
    expect(setup.display).toEqual({'kronos-small.ohlc':{samples:true}});
    expect(calls).toHaveLength(count);
    await act(async()=>release());
    await waitFor(()=>expect(screen.getByRole('button',{name:'Run'})).toBeTruthy());
    expect(screen.getByText('Saved run is partial.')).toBeTruthy();
    expect(screen.queryByText('fixture-run')).toBeNull();
    expect(calls.filter(r=>r.operation==='current')).toHaveLength(3);
    expect(calls.filter(r=>r.operation==='backtest')).toHaveLength(9);
    expect(new Set(calls.map(r=>r.end)).size).toBe(1);
    fireEvent.change(screen.getByLabelText('Forecast view'),{target:{value:'1'}});
    expect(screen.getByRole('region',{name:'Interactive forecast candle chart'})).toBeTruthy();
    expect(calls).toHaveLength(12);
    fireEvent.click(screen.getByRole('button',{name:'Setups'}));
    fireEvent.click(screen.getByRole('button',{name:'Daily · SPY · 1Day'}));
    expect(kronos.getByRole('button',{name:'Show on chart Kronos Small Candles'}).getAttribute('aria-pressed')).toBe('false');
    fireEvent.click(kronos.getByRole('button',{name:'Model color for Kronos Small Candles'}));
    expect(kronos.getByRole('button',{name:'Rose for Kronos Small Candles'}).getAttribute('aria-pressed')).toBe('true');
    expect(calls).toHaveLength(12);
  }, 15_000);
  it('runs one phase at a time, retains the other phase, and keeps chart inspection read-only', async () => {
    const models=[
      {id:'bolt.sequence',family:'Chronos-Bolt',group:'Foundation',use:'Price path',task:'sequence'},
      {id:'garch.variance',family:'GARCH',group:'Risk',use:'Volatility',task:'variance'},
    ];
    const bar={...forecast.history[0],availableAfter:'2026-11-06T21:00:00Z'};
    const operations: string[]=[];
    vi.mocked(applicationFetch).mockImplementation(async (url,init)=>{
      const path=String(url);
      if(path.includes('/models?'))return Response.json({models,bots:[{id:'turtle',name:'Turtle',rules:'Daily breakout'}]});
      if(path.includes('/history?'))return Response.json({history:[bar],status:'available'});
      if(path.endsWith('/workbench-runs'))return Response.json({workbenchRunId:'fixture-run',status:'running'});
      if(path.includes('/workbench-runs/fixture-run?'))return Response.json({workbenchRunId:'fixture-run',status:'completed'});
      const args=JSON.parse(String(init?.body));
      if(path.endsWith('/bot-backtest')){
        operations.push('bot');
        const cutoff=new Date(Date.UTC(2026,10,6-args.offset,21)).toISOString();
        return Response.json({cutoff,origin:bar,history:[bar],actual:[],capital:10000,baseline:{endingValue:10000,fills:[],decisions:[],computeSeconds:0.1}});
      }
      operations.push(args.operation);
      const historical=args.operation==='backtest';
      const day=6-Number(historical?args.offset:0)-(historical&&args.component==='garch.variance'?1:0);
      const cutoff=new Date(Date.UTC(2026,10,day,21)).toISOString();
      return Response.json({status:'complete',component:args.component,cutoff,origin:bar,history:[bar],actual:historical?[bar]:[],
        targets:[bar.timestamp],seconds:1,native:{label:'Model result',lines:[],levels:[],bands:[]}});
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day"/>);
    await selectModel('Chronos-Bolt Price path');
    await waitFor(()=>expect((screen.getByRole('button',{name:'Run'}) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('tab',{name:/Trading Bots/}));
    fireEvent.change(screen.getByLabelText('Historical strategy'),{target:{value:'turtle'}});
    fireEvent.click(screen.getByRole('checkbox',{name:'Include model replays'}));
    fireEvent.click(screen.getByRole('tab',{name:/Forecast Models/}));

    const forecastCheckbox=screen.getByRole('checkbox',{name:'Forecast'});
    const backtestCheckbox=screen.getByRole('checkbox',{name:'Backtest'});
    const forecastStatus=screen.getByRole('status',{name:'Forecast run status'});
    const backtestStatus=screen.getByRole('status',{name:'Backtest run status'});
    fireEvent.click(backtestCheckbox);
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    await screen.findByRole('button',{name:'Run'});
    expect(operations).toEqual(['current','current']);
    expect(forecastStatus.textContent).toBe('Forecast · 2/2 complete');
    expect(backtestStatus.textContent).toBe('Backtest · Not run');

    fireEvent.click(forecastCheckbox);
    expect((screen.getByRole('button',{name:'Run'}) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(backtestCheckbox);
    expect(operations).toHaveLength(2);
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    await screen.findByRole('button',{name:'Run'});
    expect(operations.filter(operation=>operation==='current')).toHaveLength(2);
    expect(operations.filter(operation=>operation==='backtest')).toHaveLength(6);
    expect(operations.filter(operation=>operation==='bot')).toHaveLength(3);
    expect(forecastStatus.textContent).toBe('Forecast · 2/2 complete');
    expect(backtestStatus.textContent).toBe('Backtest · 9/9 complete');

    const view=screen.getByRole('combobox',{name:'Forecast view'}) as HTMLSelectElement;
    expect(view.value).toBe('1');
    expect(screen.getByText('Some results use a different cutoff from this chart.')).toBeTruthy();
    expect((screen.getByRole('button',{name:'Focus this model GARCH Volatility'}) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(view,{target:{value:'0'}});
    expect(screen.queryByText('Some results use a different cutoff from this chart.')).toBeNull();
    expect((screen.getByRole('button',{name:'Focus this model GARCH Volatility'}) as HTMLButtonElement).disabled).toBe(false);
    fireEvent.change(view,{target:{value:'3'}});
    expect(screen.getByRole('option',{name:'Backtest · 2026-11-03 21:00'})).toHaveProperty('selected',true);
    expect(operations).toHaveLength(11);

    fireEvent.click(screen.getByRole('tab',{name:/Trading Bots/}));
    expect((screen.getByLabelText('Historical strategy') as HTMLSelectElement).value).toBe('turtle');
    fireEvent.click(screen.getByRole('button',{name:'Entries'}));
    expect(operations).toHaveLength(11);
    fireEvent.click(screen.getByRole('checkbox',{name:'Include model replays'}));
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    await screen.findByRole('button',{name:'Run'});
    expect(operations.slice(11)).toEqual(['bot','bot','bot']);
    expect(forecastStatus.textContent).toBe('Forecast · 2/2 complete');
    expect(backtestStatus.textContent).toBe('Backtest · 3/3 complete');
    fireEvent.change(screen.getByLabelText('Capital'),{target:{value:'15000'}});
    expect(forecastStatus.textContent).toBe('Forecast · 2/2 complete');
    expect(backtestStatus.textContent).toBe('Backtest · Not run');
    expect(view.value).toBe('0');
    expect(operations).toHaveLength(14);
    fireEvent.click(screen.getByRole('tab',{name:/Forecast Models/}));
    expect(screen.getByRole('checkbox',{name:'Selected Chronos-Bolt Price path'})).toHaveProperty('checked',true);
  }, 15_000);
  it('keeps the newer result when a superseded request resolves after abort', async () => {
    const bar={...forecast.history[0],availableAfter:'2026-11-06T21:00:00Z'};
    let release!:()=>void;
    let oldSignal:AbortSignal|null|undefined;
    const oldResponse=new Promise<void>(done=>{release=done;});
    vi.mocked(applicationFetch).mockImplementation(async (url,init)=>{
      if(String(url).includes('/models?'))return Response.json({models:[
        {id:'bolt.sequence',family:'Chronos-Bolt',group:'Foundation',use:'Price path',task:'sequence'},
      ]});
      if(String(url).includes('/history?'))return Response.json({history:[bar],status:'available'});
      if(String(url).endsWith('/workbench-runs'))return Response.json({workbenchRunId:'fixture-run',status:'running'});
      const args=JSON.parse(String(init?.body));
      if(args.horizon===12){oldSignal=init?.signal;await oldResponse;}
      return Response.json({status:'complete',component:args.component,cutoff:bar.availableAfter,
        origin:bar,history:[bar],actual:[],targets:[forecast.points[0].timestamp],seconds:1,
        native:{label:`Horizon ${args.horizon} output`,lines:[],levels:[],bands:[]}});
    });
    render(<KronosForecastPanel projectId="p" deckId="d" cardId="c" symbol="SPY" timeframe="1Day"/>);
    await selectModel('Chronos-Bolt Price path');
    await waitFor(()=>expect(screen.getByRole('button',{name:'Run'})).toHaveProperty('disabled',false));
    fireEvent.click(screen.getByRole('checkbox',{name:'Backtest'}));
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    await waitFor(()=>expect(oldSignal).toBeDefined());
    fireEvent.change(screen.getByLabelText('Forecast horizon'),{target:{value:'5'}});
    expect(oldSignal?.aborted).toBe(true);
    fireEvent.click(screen.getByRole('button',{name:'Run'}));
    fireEvent.click(screen.getByRole('button',{name:'Expand details for Chronos-Bolt Price path'}));
    await screen.findByText('Horizon 5 output');
    await act(async()=>release());
    expect(screen.queryByText('Horizon 12 output')).toBeNull();
    expect(screen.getByText('Horizon 5 output')).toBeTruthy();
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
});
