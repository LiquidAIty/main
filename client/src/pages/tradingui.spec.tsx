// @vitest-environment jsdom

/**
 * Entity: Trading
 * Relationship: Verifies Trading workspace views, scoped option reads, plan evidence and order-control boundaries.
 */

import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import type { TradingState } from '../features/trading/tradingState';
import { PaperExecutionOrder } from '../features/trading/PaperOpeningOrder';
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
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('Trading agent UI', () => {
  const readResponse = (url: string | URL | Request) => {
    const path = String(url);
    if (path.includes('/api/trading/automation')) return Response.json({ running: false, available: true, assignments: [] });
    if (path.includes('/api/trading/tickers')) return Response.json({ tickers: [] });
    if (path.includes('/api/trading/forecast/models')) return Response.json({ models: [], bots: [], indicators: [], examples: [] });
    if (path.includes('/forecasts?')) return Response.json({ forecasts: [] });
    if (path.includes('/history?')) return Response.json({ history: [], status: 'available' });
    return Response.json(snapshot);
  };
  it('starts on Portfolio and opens the current Add trade forecast workbench', async () => {
    const fetcher = vi.fn(async (url: string | URL | Request, _init?: RequestInit) => readResponse(url));
    vi.stubGlobal('fetch', fetcher);
    render(<TradingUI symbol="RDW" projectId="project-one" card={trader} forecastCard={trader} />);
    expect(screen.getAllByRole('tab').map(tab => tab.textContent)).toEqual(['Add trade', 'Portfolio', 'Journal', 'Options']);
    expect(screen.getByRole('tab', { name: 'Portfolio' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByTestId('trading-portfolio')).toBeTruthy();
    await waitFor(() => expect(fetcher.mock.calls.some(([url]) => String(url).includes('/api/trading/state?'))).toBe(true));
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    expect(screen.getByRole('tab', { name: 'Add trade' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByRole('tablist', { name: 'Load into chart' })).toBeTruthy();
    expect(['Bots', 'Forecast Models', 'Indicators', 'Backtests'].every(name => screen.queryByRole('tab', { name }))).toBe(true);
    expect(screen.getByRole('region', { name: 'Interactive forecast candle chart' })).toBeTruthy();
    expect(screen.getByLabelText('Trading timeframe')).toBeTruthy();
  });
  it('shows saved automation assignments in Portfolio and opens their candle review', async () => {
    const assignments = ['SPY', 'QQQ'].map((instrument, index) => ({
      id: `assignment-${index}`, instrument, bot: 'channel_20_10', strategy: 'channel_20_10',
      status: index === 0 ? 'open' : 'waiting_for_entry', running: true,
      openQuantity: index === 0 ? 1 : 0, timeframe: '1Day',
    }));
    const fetcher = vi.fn(async (url: string | URL | Request) => {
      const path = String(url);
      if (path.includes('assignmentId=assignment-0')) return Response.json({
        ...assignments[0], history: [], parameters: { strategy: { donchianEntryLength: 20 } }, fills: [],
      });
      if (path.includes('/api/trading/automation')) return Response.json({ running: false, available: true, assignments });
      return readResponse(url);
    });
    vi.stubGlobal('fetch', fetcher);
    render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);
    const open = await screen.findByRole('button', { name: 'Highlight SPY Turtle' });
    expect(screen.getByRole('button', { name: 'Highlight QQQ Turtle' })).toBeTruthy();
    fireEvent.click(open);
    await screen.findByRole('group', { name: 'Assigned bot candle view' });
    expect(screen.getByText('Executed fills (0)')).toBeTruthy();
    expect(screen.getByText('Recorded parameters')).toBeTruthy();
    expect(screen.getByText(/SPY · 1Day · channel 20 10/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Edit research draft' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Backtest' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Optimize parameters' })).toBeNull();
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('/forecast/history?'))).toBe(false);
    expect(fetcher.mock.calls.some(([url]) => String(url).includes('/forecast/backtests?'))).toBe(false);
  });
  it.each(['1Hour', '2Hour', '4Hour', '1Day', '1Week'])('offers only the supported %s timeframe in Add trade without automatic forecasting', async timeframe => {
    const fetcher = vi.fn(async (url: string | URL | Request, _init?: RequestInit) => readResponse(url));
    vi.stubGlobal('fetch', fetcher);
    render(<TradingUI symbol="RDW" projectId="project-one" forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Add trade' }));
    fireEvent.change(screen.getByLabelText('Trading timeframe'), { target: { value: timeframe } });
    expect((screen.getByLabelText('Trading timeframe') as HTMLSelectElement).value).toBe(timeframe);
    expect(Array.from((screen.getByLabelText('Trading timeframe') as HTMLSelectElement).options).filter(option => option.value).map(option => option.value)).toEqual(['1Hour', '2Hour', '4Hour', '1Day', '1Week']);
    expect(screen.queryByRole('button', { name: 'Data' })).toBeNull();
    expect(screen.queryByLabelText('Saved forecast')).toBeNull();
    fireEvent.change(screen.getByLabelText('Trading ticker'), { target: { value: 'SPY' } });
    fireEvent.blur(screen.getByLabelText('Trading ticker'));
    await waitFor(() => expect(fetcher.mock.calls.some(([url]) => String(url).includes('symbol=SPY'))).toBe(true));
    for (const [url, init] of fetcher.mock.calls.filter(([, init]) => init?.method && init.method !== 'GET')) {
      expect(String(url)).toContain('/api/trading/forecast/optimization');
      expect(JSON.parse(String(init?.body))).toMatchObject({ previewOnly: true });
    }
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
  it('keeps the original workbook and opens Strategies in the inspector', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string | URL | Request) => readResponse(url)));
    render(<TradingUI symbol="RKLB" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Options' }));
    expect(screen.queryByText('Saved proposal evidence')).toBeNull();
    const scrollHandle = screen.getByRole('separator', { name: 'Scroll payoff and lower Options workspace' });
    const canvas = document.querySelector<HTMLElement>('.studio-canvas')!;
    Object.defineProperty(canvas, 'clientHeight', { value: 500, configurable: true });
    Object.defineProperty(canvas, 'scrollHeight', { value: 1500, configurable: true });
    fireEvent.scroll(canvas);
    expect(scrollHandle.getAttribute('aria-valuemax')).toBe('1000');
    const pointer = (type: string, y: number) => fireEvent(scrollHandle,
      Object.assign(new MouseEvent(type, { bubbles: true, button: 0, clientY: y }), { isPrimary: true, pointerId: 1 }));
    pointer('pointerdown', 200);
    pointer('pointermove', 100);
    expect(canvas.scrollTop).toBe(100);
    pointer('pointerup', 100);
    expect(screen.getByRole('button', { name: 'Chain' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('table', { name: 'Listed contracts' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Price × date' }));
    expect(screen.queryByRole('table', { name: 'Listed contracts' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Chain' }));
    expect(screen.getByRole('table', { name: 'Listed contracts' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Strategies' }));
    const inspector = screen.getByTestId('options-context-inspector');
    expect(inspector.getAttribute('data-open')).toBe('true');
    expect(within(inspector).getByText('Target Harvest & Reversion')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Risk' }));
    expect(inspector.getAttribute('data-open')).toBe('true');
    expect(screen.getByLabelText('Round-trip fees per contract')).toBeTruthy();
    expect(screen.queryByText('Trading settings')).toBeNull();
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
