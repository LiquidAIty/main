// @vitest-environment jsdom

/**
 * Entity: Trading
 * Relationship: Verifies Trading workspace views, scoped option reads, plan evidence and order-control boundaries.
 */

import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { TradingState } from '../features/trading/tradingState';
import { PaperExecutionOrder } from '../features/trading/PaperOpeningOrder';
import { QuantBacktests } from '../features/trading/QuantBacktests';
import TradingUI from './tradingui';
import type { AgentCardInstance } from '../types/agentgraph';
const trader: AgentCardInstance = { id: 'card_trading_workbench', title: 'Trader', templateId: 'trader', runtime: { kind: 'hermes', mode: 'delegate', profile: 'trading' }, position: { x: 0, y: 0 } };
const execution = { runtime: 'hermes' as const, profile: 'trading', sessionId: 'session-one', turnId: 'turn-one', toolCallId: 'call-one' };

const snapshot: TradingState = {
  cardId: 'card_trading_workbench',
  paperOnly: true,
  executionApproved: false,
  timeframe: '5Min',
  jobs: [{
    jobId: 'job-one', symbol: 'RDW', assetClass: 'equity', state: 'monitoring',
    action: 'HOLD', executionState: 'blocked_pending_separate_approval',
    budgetCeilingUsd: 5_000, maxLossUsd: 100, realizedPnlUsd: null,
    plan: {
      allowedDirections: ['long'], expectedRiskReward: 2,
      entryConditions: ['Approved evidence confirms entry.'],
      stopConditions: ['Stop at the authorized level.'],
      exitConditions: ['Exit at the authorized target.'],
      invalidationConditions: ['Evidence is invalidated.'],
      dataRequirements: ['Fresh paper market data.'],
    },
    sourceExecution: execution, createdAt: '2026-09-03T00:00:00Z',
    updatedAt: '2026-09-03T00:01:00Z', decisions: [], interventions: [],
    market: {
      status: 'available', provider: 'alpaca', feed: 'iex', timeframe: '5Min',
      fetchedAt: '2026-09-03T00:01:00Z', observedAt: '2026-09-03T00:01:00Z',
      freshness: 'fresh', currentPrice: 11,
      bars: [{ timestamp: '2026-09-03T00:00:00Z', open: 10, high: 12, low: 9, close: 11, volume: 100 }],
      diagnostics: null,
    },
    position: null, orders: [], fills: [], events: [],
    lifecycle: { status: 'observed', diagnostics: null },
  }],
  portfolio: {
    portfolioValueUsd: 100_000, cashUsd: 95_000, buyingPowerUsd: null,
    dailyPnlUsd: 250, totalUnrealizedPnlUsd: null, maxDrawdownUsd: -500,
    maxDrawdownPercent: -0.5, unavailableMetrics: ['buyingPowerUsd'],
    realizedPnlUsd: 0, recordedRealizedPnlUsd: 0, wins: 0, losses: 0,
    flat: 0, closedTrades: 0,
    equityCurve: [{
      timestamp: '2026-09-03T00:00:00Z', valueUsd: 100_000,
      drawdownUsd: 0, drawdownPercent: 0,
    }],
  },
  positions: [],
  connection: {
    provider: 'alpaca', status: 'available', mode: 'paper', accountStatus: 'ACTIVE',
    fetchedAt: '2026-09-03T00:01:00Z', diagnostics: null,
  },
  commands: {
    exit: { available: false, reason: 'order_submission_blocked' },
    cancel: { available: false, reason: 'order_submission_blocked' },
  },
  engine: { status: 'available', paperOnly: true },
  researchDecisions: [],
  observedAt: '2026-09-03T00:01:00Z',
};

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Trading agent UI', () => {
  // The retained fixture defaults to retired 5m. Select an offered interval explicitly; no fallback.
  const selectInitialTimeframe = () => {
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    fireEvent.change(screen.getByLabelText('Trading timeframe'), { target: { value: '1Hour' } });
  };
  const visibleChart = () => screen.getAllByTestId('trading-candles').find(frame => !frame.closest('[hidden]'))!;
  const chartOptions = () => JSON.parse(decodeURIComponent(
    new URL(visibleChart().getAttribute('src')!).hash.slice(1),
  ));
  const readResponse = (url: string | URL | Request) => new Response(JSON.stringify(String(url).includes('/forecasts?') ? { forecasts: [] } : String(url).includes('/history?') ? { history: [], status: 'available' } : snapshot), { status: 200 });
  it('opens the assigned bot from saved evidence and changes only checked assignments under a stopped master', async () => {
    let assignments = ['SPY','QQQ'].map((instrument,index)=>({id:`assignment-${index}`,instrument,bot:'channel_20_10',
      strategy:'channel_20_10',status:index===0?'open':'waiting_for_entry',running:true,openQuantity:index===0?1:0,timeframe:'1Day'}));
    const fetch=vi.fn(async (url:string|URL|Request,init?:RequestInit)=>{
      const path=String(url);
      if(path.includes('assignmentId=assignment-0'))return new Response(JSON.stringify({
        ...assignments[0],history:[],parameters:{strategy:{donchianEntryLength:20}},fills:[],
      }));
      if(path.includes('/api/trading/automation')) {
        if(init?.method==='POST'){
          const {assignmentIds,running}=JSON.parse(String(init.body));
          assignments=assignments.map(row=>assignmentIds.includes(row.id)?{...row,running}:row);
        }
        return new Response(JSON.stringify({running:false,available:true,assignments}));
      }
      return readResponse(url);
    });
    vi.stubGlobal('fetch',fetch);
    render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader}/>);
    fireEvent.click(screen.getByRole('tab',{name:'Bots'}));
    await screen.findByRole('button',{name:'Open candles for SPY · Turtle'});
    fireEvent.click(screen.getByRole('checkbox',{name:'Select SPY · Turtle'}));
    fireEvent.click(screen.getByRole('checkbox',{name:'Select QQQ · Turtle'}));
    fireEvent.click(screen.getByRole('button',{name:'Stop selected'}));
    await screen.findByRole('button',{name:'Start SPY · Turtle'});
    expect(screen.getByRole('button',{name:'Start QQQ · Turtle'})).toBeTruthy();
    expect(screen.getByText('0 running')).toBeTruthy();
    expect(fetch.mock.calls.filter(([,init])=>init?.method==='POST').map(([,init])=>JSON.parse(String(init?.body))))
      .toEqual([{projectId:'project-one',deckId:'deck_builder',cardId:trader.id,running:false,
        assignmentIds:['assignment-0','assignment-1']}]);
    fireEvent.click(screen.getByRole('button',{name:'Open candles for SPY · Turtle'}));
    await screen.findByRole('group',{name:'Assigned bot candle view'});
    expect(screen.getByText('Executed fills (0)')).toBeTruthy();
    expect(screen.getByText('Recorded parameters')).toBeTruthy();
    expect(screen.queryByRole('button',{name:'Edit research draft'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Backtest'})).toBeNull();
    expect(screen.queryByRole('button',{name:'Optimize parameters'})).toBeNull();
    expect(fetch.mock.calls.some(([url])=>String(url).includes('/forecast/history?'))).toBe(false);
    expect(fetch.mock.calls.some(([url])=>String(url).includes('/forecast/backtests?'))).toBe(false);
  });
  it('loads saved and pending results in Quant Backtests and keeps forecast controls with the models', async () => {
    const quant:AgentCardInstance={...trader,id:'quant-one',title:'Quant',
      runtime:{kind:'hermes',mode:'delegate',profile:'quant-analyst'},runtimeOptions:{tools:['backtest_market_bars']}};
    const run={id:'active-study',title:'Active study',status:'running'};
    const rows=[{
      id:'SPY/channel_20_10/base',instrument:'SPY',bot:'channel_20_10',mode:'Original bot',status:'completed',pnl:25,
      details:{equity:[],fills:[],countHistory:[]},
    },{id:'SPY/channel_20_10/complete',instrument:'SPY',bot:'channel_20_10',mode:'Full Confidence Count',status:'pending'}];
    const fetch=vi.fn(async (url:string|URL|Request)=>String(url).includes('/forecast/backtests?')
      ? new Response(JSON.stringify({runs:[run],selected:{...run,rows}}))
      : readResponse(url));
    vi.stubGlobal('fetch',fetch);
    const chart=render(<TradingUI workspace="quant" symbol="SPY" projectId="project-one" card={quant} forecastCard={quant}/>);
    fireEvent.click(screen.getByRole('tab',{name:'Backtests'}));
    const base=await screen.findByRole('cell',{name:'Original bot'});
    expect(base.closest('tr')?.textContent).toContain('$25.00');
    const pending=screen.getByRole('cell',{name:'Full Confidence Count'}).closest('tr');
    expect(pending?.querySelector('input[type=checkbox]')).toBeNull();
    expect(screen.queryByText('Confidence Count settings')).toBeNull();
    expect(fetch.mock.calls.some(([url])=>String(url).includes('/forecast/backtests?projectId=project-one'))).toBe(true);
    fireEvent.click(screen.getByRole('tab',{name:'Forecast Models'}));
    await screen.findByRole('group',{name:'Sort forecast models'});
    expect(screen.queryByRole('button',{name:'Initialize Count fit'})).toBeNull();
    chart.unmount();

    render(<QuantBacktests projectId="project-one" deckId="deck_builder" cardId={quant.id}/>);
    await screen.findByText(/0 of 1 Count comparisons saved · 1 baseline saved/);
    expect(screen.getByText('Full Confidence Count · Pending')).toBeTruthy();
    const baseDetail=screen.getByRole('row',{name:/Original bot/}).querySelector('button');
    expect(baseDetail).toBeTruthy();
    fireEvent.click(baseDetail!);
    expect(screen.getByText('No fills were recorded for this simulation.')).toBeTruthy();
  });
  it('compares saved annual results and opens the matching candle without running forecasts', async () => {
    const quant:AgentCardInstance={...trader,id:'quant-one',title:'Quant',
      runtime:{kind:'hermes',mode:'delegate',profile:'quant-analyst'},runtimeOptions:{tools:['trading.backtest','backtest_market_bars']}};
    const sessions=['2025-12-01','2025-12-02'];
    const run={id:'annual-study',title:'Annual study',status:'partial',start:sessions[0],end:sessions[1],sessions};
    const common={instrument:'SPY',bot:'supertrend_long'};
    const rows=[{...common,id:'SPY/supertrend_long/base',mode:'Original bot',modeKey:'base',status:'completed',pnl:25},
      {...common,id:'SPY/supertrend_long/raw_adds',mode:'Raw Count pyramiding',modeKey:'raw_adds',status:'completed',pnl:40},
      {...common,id:'SPY/supertrend_long/raw_adds_exits',mode:'Adaptive exits',modeKey:'raw_adds_exits',status:'pending'}];
    const origin={timestamp:'2025-12-01T05:00:00Z',open:100,high:103,low:99,close:102,volume:123};
    const fetch=vi.fn(async (url:string|URL|Request)=>{
      if(!String(url).includes('/forecast/backtests?'))return readResponse(url);
      const params=new URL(String(url),'http://test.local').searchParams;
      if(params.has('replayDate'))return new Response(JSON.stringify({replay:{...common,symbol:'SPY',timeframe:'1Day',
        cutoff:'2025-12-01T21:00:00Z',date:params.get('replayDate'),resultId:params.get('results'),title:'Raw Count pyramiding',
        origin,actual:[],overlays:[],history:[origin],context:{profile:{status:'unavailable'}},coverage:[],volatilityModels:{}}}));
      return new Response(JSON.stringify({runs:[run],selected:{...run,rows:rows.map(row=>params.get('results')?.includes(row.id)
        ? {...row,details:{equity:[],fills:[],countHistory:[]}}:row)}}));
    });
    vi.stubGlobal('fetch',fetch);
    render(<TradingUI workspace="quant" symbol="SPY" projectId="project-one" card={quant} forecastCard={quant}/>);
    fireEvent.click(screen.getByRole('tab',{name:'Backtests'}));
    const raw=await screen.findByRole('button',{name:/Open candles for .*Raw Count pyramiding/});
    expect(raw.closest('tr')?.textContent).toContain('$40.00');
    expect(screen.getByText('Adaptive exits').closest('tr')?.querySelector('input[type=radio]')).toBeNull();
    fireEvent.click(raw);
    await screen.findByText('Saved session 2025-12-02');
    expect(screen.getByRole('tab',{name:'Backtests'}).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tab',{name:'Forecast Models'}).getAttribute('aria-selected')).toBe('false');
    expect(fetch.mock.calls.some(([url])=>String(url).includes('replayDate=2025-12-02'))).toBe(true);
    fireEvent.click(screen.getByRole('button',{name:'Previous session'}));
    await waitFor(()=>expect(fetch.mock.calls.some(([url])=>String(url).includes('replayDate=2025-12-01'))).toBe(true));
    expect(fetch.mock.calls.some(([url])=>String(url).includes('/workbench-runs'))).toBe(false);
  });
  it('opens the shared options view on demand and keeps missing quotes visible', async () => {
    const fetch = vi.fn(async (url: string | URL | Request) => String(url).includes('/options/chain?')
      ? new Response(JSON.stringify({ status: 'available', expiry: '2026-12-18', expirations: ['2026-12-18'],
        contracts: [{ contract: 'RDW261218C00005500', expiry: '2026-12-18', right: 'call', strike: 5.5, multiplier: 100 }] }))
      : readResponse(url));
    vi.stubGlobal('fetch', fetch);
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} forecastCard={trader} />);
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/options/chain?'))).toBe(false);
    fireEvent.click(screen.getByRole('tab', { name: 'Options' }));
    await screen.findByText(/Select every leg with a valid quantity/);
    expect(fetch.mock.calls.some(([url]) => String(url).includes('cardId=card_trading_workbench&symbol=RDW'))).toBe(true);
    fireEvent.change(screen.getByRole('combobox', { name: 'Leg 1 contract' }), { target: { value: 'RDW261218C00005500' } });
    expect(screen.getByText(/share deliverable unverified/)).toBeTruthy();
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/options/scenarios'))).toBe(false);
    expect(screen.queryByRole('button', { name: 'Enter trade' })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    expect(screen.queryByRole('button', { name: 'Enter trade' })).toBeNull();
  });
  it.each([0, 1])('keeps an ask of %s below the bid out of option payoffs', async ask => {
    const contract = 'RDW261218C00005500';
    const fetch = vi.fn(async (url: string | URL | Request) => String(url).includes('/options/chain?')
      ? new Response(JSON.stringify({ status: 'available', expiry: '2026-12-18', expirations: ['2026-12-18'],
        contracts: [{ contract, expiry: '2026-12-18', right: 'call', strike: 5.5, multiplier: 100,
          rootSymbol: 'RDW', bid: 2, ask, deliverables: [{ symbol: 'RDW', type: 'equity', amount: '100' }] }] }))
      : readResponse(url));
    vi.stubGlobal('fetch', fetch);
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Options' }));
    await screen.findByRole('option', { name: new RegExp(contract) });
    expect((screen.getByRole('combobox', { name: 'Leg 1 contract' }) as HTMLSelectElement).value).toBe('');
    fireEvent.change(screen.getByRole('combobox', { name: 'Leg 1 contract' }), { target: { value: contract } });
    expect(screen.getByText(/quote unavailable for pricing/)).toBeTruthy();
    expect(fetch.mock.calls.some(([url]) => String(url).includes('/options/scenarios'))).toBe(false);
  });
  it('opens a saved idea at its exact expiration and preserves historical pricing', async () => {
    const expiry = '2026-12-18';
    const contract = 'RKLB261218C00045000';
    const calls: Record<string, unknown>[] = [];
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
      const path = String(url);
      if (path.includes('/options/ideas?')) return new Response(JSON.stringify({ ideas: [{
        proposalId: 'saved', instrument: 'RKLB Dec 18 $45 call', side: 'long', quantity: 1,
        contract: { expiration: expiry + 'T00:00:00Z', right: 'call', strike: 45, multiplier: 100, style: 'american' },
        quote: { bid: 5.01, ask: 5.33, observed_at: '2026-11-20T21:00:00Z' }, scenarios: [],
      }] }));
      if (path.includes('/options/chain?')) return new Response(JSON.stringify({
        status: 'available', expiry: path.includes(expiry) ? expiry : '2026-11-27', expirations: ['2026-11-27', expiry],
        contracts: path.includes(expiry) ? [{
          contract, expiry, right: 'call', strike: 45, multiplier: 100, rootSymbol: 'RKLB',
          bid: 5.2, ask: 5.7, deliverables: [{ symbol: 'RKLB', type: 'equity', amount: '100' }],
        }] : [],
      }));
      if (path.includes('/options/scenarios')) {
        calls.push(JSON.parse(String(init?.body)));
        return new Response(JSON.stringify({ idea: { netPremium: 533, entryCost: 533, maxLoss: 533, maxProfit: null, breakevens: [50.33] },
          curve: [{ price: 35, idea: -533, combined: null }, { price: 60, idea: 967, combined: null }], combined: null,
          heatmap: { dates: ['2026-11-20', expiry], rows: [{ price: 35, values: [-410, -533] }] } }));
      }
      return readResponse(url);
    }));
    render(<TradingUI symbol="RKLB" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Options' }));
    fireEvent.click(screen.getByText('Saved proposal evidence'));
    fireEvent.click(await screen.findByText(/RKLB Dec 18/));
    fireEvent.click(screen.getByRole('button', { name: 'Open in picker' }));
    await screen.findByRole('table', { name: 'Strategy risk comparison' });
    expect((screen.getByRole('combobox', { name: 'Expiration' }) as HTMLSelectElement).value).toBe(expiry);
    expect((screen.getByRole('combobox', { name: 'Leg 1 contract' }) as HTMLSelectElement).value).toBe(contract);
    expect(calls.at(-1)).toMatchObject({ expiry, legs: [{ strike: 45, side: 'buy', quantity: 1, premium: 5.33, multiplier: 100 }] });
    expect(screen.getByRole('columnheader', { name: '11-20' })).toBeTruthy();
    fireEvent.click(screen.getByRole('checkbox', { name: 'Expiry only' }));
    expect(screen.queryByRole('columnheader', { name: '11-20' })).toBeNull();
    expect(screen.getByRole('columnheader', { name: '12-18' })).toBeTruthy();
  });
  it('mounts visible Portfolio candles using TradingView and opens the selected chart', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request) => readResponse(url)));
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
    const observers = new Map<Element,IntersectionObserverCallback>();
    const disconnect = vi.fn();
    vi.stubGlobal('IntersectionObserver', class {
      constructor(private callback: IntersectionObserverCallback) {}
      observe(element:Element) {observers.set(element,this.callback);}
      disconnect = disconnect;
    });
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} forecastCard={trader} />);
    expect(screen.getByRole('tab', { name: 'Portfolio' }).getAttribute('aria-selected')).toBe('true');
    await screen.findByRole('region', { name: 'Exposure map' });
    selectInitialTimeframe();
    expect(screen.getByRole('tab', { name: 'Add trade' }).getAttribute('aria-selected')).toBe('true');
    expect(chartOptions()).toMatchObject({ symbol: 'NYSE:RDW', hide_top_toolbar: '0', interval: '60', theme: 'dark', allow_symbol_change: '1' });
    expect(JSON.parse(new URL(visibleChart().getAttribute('src')!).searchParams.get('disabled_features')!)).toEqual([]);
    expect(screen.queryByRole('button', { name: 'Load ticker' })).toBeNull();
    expect(document.querySelector('#tv-script')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    await screen.findByTestId('trade-job-job-one');
    const tile=screen.getByRole('button',{name:'Open RDW chart'}).parentElement;
    const activeObserver=[...observers].find(([element])=>tile?.contains(element))?.[1];
    expect(activeObserver).toBeDefined();
    expect(screen.getByTestId('trading-candles').closest('[hidden]')).toBeTruthy();
    act(() => activeObserver!([{ isIntersecting: true } as IntersectionObserverEntry], {} as IntersectionObserver));
    expect(chartOptions()).toMatchObject({ symbol: 'RDW', style: '1', hide_top_toolbar: '1', allow_symbol_change: '0' });
    fireEvent.click(screen.getByRole('button', { name: 'Open RDW chart' }));
    expect(chartOptions()).toMatchObject({ symbol: 'RDW', style: '1', hide_top_toolbar: '0', allow_symbol_change: '0' });
    expect(disconnect).toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByTestId('active-trade-job-grid')).toBeTruthy();
  });

  it('leaves broker orders on Portfolio and removes the reusable draft controls', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request) => readResponse(url)));
    render(<TradingUI symbol="RKLB" projectId="project-one" card={trader} forecastCard={trader} />);
    await screen.findByRole('heading', { name: 'Working orders' });
    expect(screen.queryByRole('button', { name: 'New plan' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Save plan' })).toBeNull();
    expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('/portfolio/plans'))).toBe(false);
  });

  it('keeps Portfolio separate from the agent-owned Markdown journal', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request) => readResponse(url)));
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(null);
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} forecastCard={trader} />);
    selectInitialTimeframe();

    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    await waitFor(() => expect(screen.getAllByText('$100,000.00').length).toBeGreaterThan(0));
    expect(screen.getByRole('tab', { name: 'Portfolio' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByTestId('trading-candles').closest('[hidden]')).toBeTruthy();
    expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['Add trade', 'Portfolio', 'Journal', 'Bots', 'Forecast', 'Options']);
    expect(screen.queryByText('Run local proof')).toBeNull();
    expect(screen.queryByText('Paper only')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Enter trade' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Exit trade' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Settings' })).toBeNull();

    expect(screen.getByTestId('active-trade-job-grid')).toBeTruthy();
    fireEvent.click(screen.getByTestId('trade-job-job-one'));
    expect(screen.getByTestId('selected-trade-job')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'PAUSE' })).toBeNull();
    expect(chartOptions()).toMatchObject({ symbol: 'RDW' });
    expect(screen.queryByRole('button', { name: /^Dark$/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: /^Fullscreen$/ }));
    expect(screen.queryByRole('complementary', { name: 'Trading controls' })).toBeNull();
    expect(screen.getByTestId('trading-candles')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Exit Fullscreen' }));
    expect(screen.getByRole('complementary', { name: 'Trading controls' })).toBeTruthy();
    expect(vi.mocked(fetch).mock.calls.every(([, options]) => !options?.method || options.method === 'GET')).toBe(true);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    expect(screen.getByTestId('trading-portfolio')).toBeTruthy();
    expect(screen.getByTestId('trading-candles').closest('[hidden]')).toBeTruthy();
    expect(screen.getByText('Cash balance')).toBeTruthy();
    expect(screen.getByText('$95,000.00')).toBeTruthy();
    expect(screen.queryByText('Stop at the authorized level.')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Journal' }));
    expect(screen.queryByText('Stop at the authorized level.')).toBeNull();
    expect(screen.getByLabelText('Journal file path')).toBeTruthy();
    expect(screen.getByTestId('trading-journal')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    expect(screen.getByTestId('trading-candles')).toBeTruthy();
  });

  it('keeps explicit forecast ticker/timeframe and preserves TradingView controls across tabs without inference', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request) => readResponse(url)));
    render(<TradingUI symbol="RDW" projectId="project-one" forecastCard={trader} />);
    selectInitialTimeframe();
    const chart = visibleChart();
    expect(screen.queryByRole('region', { name: 'Interactive forecast candle chart' })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Forecast' }));
    await screen.findByRole('button', { name: 'Run' });
    expect(Array.from((screen.getByLabelText('Trading timeframe') as HTMLSelectElement).options, option => option.value))
      .toEqual(['1Hour', '2Hour', '4Hour', '1Day', '1Week']);
    expect(screen.getByRole('region', { name: 'Interactive forecast candle chart' })).toBeTruthy();
    expect(screen.queryByLabelText('Backtest')).toBeNull();
    expect(screen.queryByLabelText('Workbench run ID')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Open evidence' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Enter trade' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Exit trade' })).toBeNull();
    expect(chart.closest('[hidden]')).toBeTruthy();
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    expect(visibleChart()).toBe(chart);
    expect(screen.queryByLabelText('Trading ticker')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Forecast' }));
    fireEvent.change(screen.getByLabelText('Trading ticker'), { target: { value: 'SPY' } });
    expect(screen.getByTestId('trading-candles')).toBe(chart); // Typing does not reload the embed.
    fireEvent.submit(screen.getByLabelText('Trading ticker').closest('form')!);
    fireEvent.change(screen.getByLabelText('Trading timeframe'), { target: { value: '1Day' } });
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    expect(chartOptions()).toMatchObject({ symbol: 'SPY', interval: 'D' });
    expect(screen.queryByRole('region', { name: 'Interactive forecast candle chart' })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Forecast' }));
    await waitFor(() => expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes('symbol=SPY&timeframe=1Day'))).toBe(true));
    expect(screen.getByRole('button', { name: 'Run' })).toBeTruthy();
    expect(screen.queryByText(/Forecasts belong to/)).toBeNull();
    expect(vi.mocked(fetch).mock.calls.filter(([url]) => String(url).includes('/forecast')).every(([url]) => String(url).includes('cardId=card_trading_workbench'))).toBe(true);
    expect(vi.mocked(fetch).mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true);
  });

  it.each(['1Hour', '2Hour', '4Hour', '1Day', '1Week'])('uses only supported %s selections without history/research controls or automatic forecasting', async timeframe => {
    const fetcher = vi.fn(async (url: string | URL | Request) => new Response(JSON.stringify(String(url).includes('/history?') ? { history: [], status: 'available' } : snapshot)));
    vi.stubGlobal('fetch', fetcher);
    render(<TradingUI symbol="RDW" projectId="project-one" forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Forecast' }));
    fireEvent.change(screen.getByLabelText('Trading timeframe'), { target: { value: timeframe } });
    expect((screen.getByLabelText('Trading timeframe') as HTMLSelectElement).value).toBe(timeframe);
    expect(Array.from((screen.getByLabelText('Trading timeframe') as HTMLSelectElement).options).filter(option => option.value).map(option => option.value)).toEqual(['1Hour', '2Hour', '4Hour', '1Day', '1Week']);
    expect(screen.queryByRole('button', { name: 'Data' })).toBeNull();
    expect(screen.queryByLabelText('Saved forecast')).toBeNull();
    fireEvent.change(screen.getByLabelText('Trading ticker'), { target: { value: 'SPY' } });
    fireEvent.blur(screen.getByLabelText('Trading ticker'));
    await waitFor(() => expect(fetcher.mock.calls.some(([url]) => String(url).includes('symbol=SPY'))).toBe(true));
    expect(vi.mocked(fetch).mock.calls.every(([, init]) => !init?.method || init.method === 'GET')).toBe(true);
  });

  it('retries a genuinely blank frame once, then exposes recovery instead of an endless blank or reload loop', () => {
    vi.useFakeTimers();
    const { unmount } = render(<TradingUI symbol="RDW" />);
    selectInitialTimeframe();
    const blank = () => vi.spyOn(visibleChart() as HTMLIFrameElement, 'contentWindow', 'get').mockReturnValue({ location: { href: 'about:blank' } } as Window);
    blank();
    const first = visibleChart();
    fireEvent.load(first); // A load event for about:blank must not count as success.
    expect(screen.getByRole('status').textContent).toContain('Opening');
    act(() => vi.advanceTimersByTime(8000));
    expect(visibleChart()).not.toBe(first);
    blank();
    const retried = visibleChart();
    act(() => vi.advanceTimersByTime(8000));
    expect(screen.getByRole('alert').textContent).toContain('did not open');
    act(() => vi.advanceTimersByTime(60000));
    expect(visibleChart()).toBe(retried);
    fireEvent.click(screen.getByRole('button', { name: 'Reload chart' }));
    expect(visibleChart()).not.toBe(retried);
    expect(screen.queryByRole('alert')).toBeNull();
    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });

  it('refreshes observed capital without exposing archived research or settings in Portfolio', async () => {
    let body: TradingState = { ...snapshot, jobs: [], researchDecisions: [] };
    const fetcher = vi.fn(async (url:string|URL|Request, _init?:RequestInit) => {
      const path=new URL(String(url),'http://test.local').pathname;
      if(path==='/api/trading/tickers')return Response.json({tickers:[]});
      if(path==='/api/trading/state')return Response.json(body);
      return readResponse(url);
    });
    const expectRefreshes=(count:number)=>{
      for(const path of ['/api/trading/state','/api/trading/tickers']){
        expect(fetcher.mock.calls.filter(([url])=>new URL(String(url),'http://test.local').pathname===path))
          .toHaveLength(count);
      }
    };
    vi.stubGlobal('fetch', fetcher);
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} forecastCard={trader} />);
    await waitFor(() => expectRefreshes(1));
    body = { ...body, researchDecisions: [{
      decisionId: 'research-one', jobId: null, kind: 'research', subject: 'RDW investment thesis',
      producerCardId: trader.id, cardRevisionId: 'trader-revision', action: 'HOLD',
      rationale: 'Wait for the next filing before considering a position.', confidence: .5,
      evidence: [{ backtestId: 'quant-receipt' }, { backtestId: 'missing-receipt' }],
      missingTerms: ['Current filing'], executionRequested: false, sourceExecution: execution,
      createdAt: snapshot.observedAt,
    }] };
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    fireEvent.click(screen.getByRole('button', { name: 'Refresh portfolio' }));
    await screen.findByText('$100,000.00');
    await waitFor(() => expectRefreshes(2));
    expect(screen.queryByText('Wait for the next filing before considering a position.')).toBeNull();
    expect(screen.getByTestId('trading-portfolio').querySelector('form, details, [role="tablist"]')).toBeNull();
    expect(screen.queryByText(/Historical simulation/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Download journal .md' })).toBeNull();
    expect(screen.queryByText('Maximum loss')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Enter trade' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Refresh portfolio' }));
    await waitFor(() => expectRefreshes(3));
    expect(fetcher.mock.calls.every((call: unknown[]) => !((call[1] as RequestInit)?.method))).toBe(true);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    expect(screen.queryByTestId('trade-job-research-one')).toBeNull();
    expect(screen.getByText('$100,000.00')).toBeTruthy();
  });

  it('shows saved paper ceilings and the costed loss of a scoped ticker assignment in Portfolio', async () => {
    const configured:AgentCardInstance={...trader,runtimeOptions:{configuration:{trading:{
      paperBudgetUsd:100_000,maxPlanLossPercent:2,strategyParameters:{scalp_budget:10_000},
    }}}};
    const mandate={tickerId:'fixture-gld',symbol:'GLD',status:'monitoring',direction:'long',
      thesis:'Paper portfolio fixture',holdings:{status:'available',brokerShares:0},assignments:[{
        assignmentId:'fixture-starter',strategy:'initializer',sleeve:'core',status:'awaiting_qualification',
        budgetUsd:5000,openQuantity:0,riskAdmission:{permittedLossUsd:100,requestedStressLossUsd:100.2},
      }]};
    const fetcher=vi.fn(async (input:string|URL|Request)=>{
      const url=new URL(String(input),'http://test.local');
      if(url.pathname==='/api/trading/tickers'){
        expect(url.searchParams.get('projectId')).toBe('project-one');
        expect(url.searchParams.get('cardId')).toBe(trader.id);
        return Response.json(url.searchParams.get('symbol')==='GLD'?mandate:{tickers:[mandate]});
      }
      return readResponse(input);
    });
    vi.stubGlobal('fetch',fetcher);
    render(<TradingUI symbol="GLD" projectId="project-one" card={configured}/>);
    await screen.findByText('$100.20 / $100.00');
    expect(screen.getByText('Main paper ceiling').parentElement?.textContent).toContain('$100,000.00');
    expect(screen.getByText('Scalp paper ceiling').parentElement?.textContent).toContain('$10,000.00');
    expect(screen.getByText('2% of its budget')).toBeTruthy();
  });

  it('does not reload a frame that has navigated cross-origin, and clears old timers on ticker change', () => {
    vi.useFakeTimers();
    const { rerender } = render(<TradingUI symbol="RDW" />);
    selectInitialTimeframe();
    const chart = visibleChart();
    vi.spyOn(chart as HTMLIFrameElement, 'contentWindow', 'get').mockReturnValue({ get location() { throw new DOMException('Cross-origin', 'SecurityError'); } } as unknown as Window);
    fireEvent.load(chart);
    act(() => vi.advanceTimersByTime(8000));
    expect(visibleChart()).toBe(chart);
    expect(screen.queryByRole('alert')).toBeNull();
    rerender(<TradingUI symbol="SPY" />);
    selectInitialTimeframe();
    expect(visibleChart()).not.toBe(chart);
    expect(vi.getTimerCount()).toBe(1);
  });

  it.each(['day', 'opg'])('keeps model membership pinned and submits a %s limit close using its broker-authorized request ID', async timing => {
    const orders: Record<string,unknown>[] = [];
    const scope={projectId:'project',deckId:'deck',cardId:'trader'};
    vi.stubGlobal('fetch',vi.fn(async(url:string|URL|Request,init?:RequestInit)=>{
      if(init?.method==='POST'){
        expect(String(url)).toContain('/paper-orders/executions/close');
        orders.push(JSON.parse(String(init.body)));
        return new Response(JSON.stringify({mode:'paper',status:'accepted'}));
      }
      return new Response(JSON.stringify({mode:'paper',assetClass:'equity',lifecycleStatus:'FILLED',managementStatus:orders.length?'pending':'open',
        entry:{mode:'paper',clientOrderId:'entry',status:'filled',symbol:'SPY',filledQuantity:3},
        openQuantity:3,nextCloseRequestId:orders.length?null:'receipt-close-id',closes:[],
        executedPlan:{qualificationRunId:'pinned-run'},adaptiveForecasts:{members:[
          {configurationId:'qualified',component:'mlp.return',state:'PARTICIPATING',fitFactor:.6,resolved:10},
          {configurationId:'invalidated',component:'ar.return',state:'INVALIDATED',fitFactor:0,resolved:10},
        ],validations:[],countHistory:[]}}));
    }));
    render(<PaperExecutionOrder scope={scope} executionId="paper-execution" liveForecastReview onDismiss={()=>{}}/>);
    const submit=await screen.findByRole<HTMLButtonElement>('button',{name:'Submit paper close'});
    expect(screen.getByText(/ar.return.*invalidated/)).toBeTruthy();
    expect(screen.queryByRole('checkbox',{name:'ar.return'})).toBeNull();
    expect(submit.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('Quantity to close'),{target:{value:'4'}});
    fireEvent.change(screen.getByLabelText('Limit price'),{target:{value:'112.50'}});
    expect(submit.disabled).toBe(true);
    expect(orders).toHaveLength(0);
    fireEvent.change(screen.getByLabelText('Quantity to close'),{target:{value:'2'}});
    fireEvent.change(screen.getByLabelText('Order timing'),{target:{value:timing}});
    fireEvent.click(submit);
    await screen.findByText('Paper close · accepted');
    expect(orders).toEqual([{...scope,executionId:'paper-execution',requestId:'receipt-close-id',quantity:2,limitPrice:'112.50',
      ...(timing==='opg'?{timeInForce:'opg'}:{})}]);
    await waitFor(()=>expect(screen.queryByRole('button',{name:'Submit paper close'})).toBeNull());
  });
});
