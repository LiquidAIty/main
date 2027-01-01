// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies the shared Trader workspace, Add trade forecast overlay and the split pull tab against the existing forecast page.
 */

import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AgentCardInstance } from '../types/agentgraph';
import type { TradingState } from '../features/trading/tradingState';
import TradingUI from './tradingui';

const forecastMock = vi.hoisted(() => ({ last: null as null | Record<string, unknown> }));

vi.mock('../features/trading/KronosForecastPanel', async () => {
  const React = await import('react');
  return {
    default: (props: { assignedBot?: { id?: string } | null } & Record<string, unknown>) => {
      forecastMock.last = props;
      return React.createElement('div', {
        'data-testid': 'forecast-panel',
        'data-assigned': props.assignedBot?.id ?? '',
      }, 'Forecast workbench');
    },
    ForecastCandles: () => React.createElement('div', { 'data-testid': 'forecast-candles' }),
  };
});

const trader: AgentCardInstance = {
  id: 'card_trading_workbench',
  title: 'Trader',
  templateId: 'trader',
  runtime: { kind: 'hermes', mode: 'delegate', profile: 'trading' },
  position: { x: 0, y: 0 },
  runtimeOptions: { tools: ['trading.backtest'], configuration: { trading: { defaultTimeframe: '1Day' } } },
} as AgentCardInstance;

const state = {
  cardId: trader.id,
  timeframe: '1Day',
  jobs: [],
  positions: [{
    symbol: 'SPY', side: 'long', quantity: 2, currentPrice: 520, averageEntryPrice: 510,
    marketValueUsd: 1040, costBasisUsd: 1020, unrealizedPnlUsd: 20, strategy: null,
  }],
  portfolio: { equityCurve: [] },
  researchDecisions: [],
  workingOrders: [],
  managedExecutions: [],
  optionsSizing: { equityUsd: 100000, optionsBuyingPowerUsd: 10000 },
  connection: { status: 'available', provider: 'alpaca', mode: 'paper', accountStatus: 'ACTIVE', fetchedAt: null, diagnostics: null },
} as unknown as TradingState;

const assignments = [
  {
    id: 'assignment-1', instrument: 'SPY', bot: 'channel_20_10', strategy: 'channel_20_10',
    status: 'waiting_for_entry', running: true, openQuantity: 1, timeframe: '1Day',
    accountMode: 'paper', accountEnding: '1234', sleeve: 'core',
  },
  {
    id: 'assignment-2', instrument: 'QQQ', bot: 'laguerre_filter', strategy: 'laguerre_filter',
    status: 'waiting_for_entry', running: true, openQuantity: 0, timeframe: '1Day',
    accountMode: 'paper', accountEnding: '1234', sleeve: 'core',
  },
];

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

function stubTradingFetch() {
  const fetchMock = vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
    const url = new URL(String(input), 'http://localhost');
    const path = url.pathname;
    if (path === '/api/trading/state') return json(state);
    if (path === '/api/trading/automation') {
      if (url.searchParams.has('assignmentId')) {
        return json({
          ...assignments[0], history: [], parameters: {}, fills: [],
        });
      }
      return json({ running: true, available: true, assignments });
    }
    if (path === '/api/trading/forecast/optimization' && init?.method === 'POST') {
      return json({
        ticker: 'SPY', markets: ['SPY'], modes: [], period: ['2026-01-01', '2026-12-31'],
        simulations: 0, startingCapital: null, ranking: [], studies: [], replay: null,
      });
    }
    if (path === '/api/trading/forecast/backtests') return json({ runs: [], selected: null });
    return json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function stubResizeObserver() {
  let observer: ResizeObserverCallback | undefined;
  vi.stubGlobal('ResizeObserver', class {
    constructor(callback: ResizeObserverCallback) { observer = callback; }
    observe() {}
    disconnect() {}
  });
  return (height: number) => act(() => observer?.(
    [{ contentRect: { height } as DOMRectReadOnly } as ResizeObserverEntry],
    {} as ResizeObserver,
  ));
}

beforeEach(() => {
  localStorage.clear();
  forecastMock.last = null;
  localStorage.setItem(`liquid.lastView:project-one:trading:${trader.id}`, 'ticker');
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('Trader workspace layout', () => {
  it('keeps Add trade as the only forecast entry and restores a legacy Forecast choice to Add trade', () => {
    localStorage.setItem(`liquid.lastView:project-one:trading:${trader.id}`, 'forecast');
    stubTradingFetch();
    const openInspector = vi.fn();
    render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader}
      onOpenTradingInspector={openInspector} />);

    const tabs = within(screen.getByRole('tablist', { name: 'Trading' }))
      .getAllByRole('tab').map(tab => tab.textContent);
    expect(tabs).toEqual(['Add trade', 'Portfolio', 'Journal', 'Options']);
    expect(screen.getByRole('tab', { name: 'Add trade' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.getByTestId('forecast-panel')).toBeTruthy();
    expect(forecastMock.last?.quantChartFirst).toBe(true);
    expect(forecastMock.last?.backtestEnabled).toBe(true);
    expect(forecastMock.last?.backtestsSlot).toBeTypeOf('function');
    expect(forecastMock.last?.addTrade).toBe(true);
    expect(forecastMock.last?.onAddTrade).toBe(openInspector);
  });

  it('renders the exposure map without its own heading or wrapper above the shared pull tab', async () => {
    stubTradingFetch();
    const resize = stubResizeObserver();
    const { container } = render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    resize(1000);

    await screen.findByRole('region', { name: 'Exposure map' });
    expect(screen.queryByRole('heading', { name: 'Exposure map' })).toBeNull();
    expect(container.querySelector('.portfolio-overview')).toBeNull();

    const split = container.querySelector('.portfolio-split')!;
    const children = Array.from(split.children);
    expect(children).toHaveLength(3);
    expect(children[0].className).toContain('portfolio-top');
    expect(children[1].getAttribute('role')).toBe('separator');
    expect(children[1].getAttribute('aria-label')).toBe('Resize exposure map and bots');
    expect(children[2].className).toContain('portfolio-sheet');
    expect(children[0].querySelector('.portfolio-exposure-map')).toBeTruthy();
    expect(children[2].querySelector('.trader-bots-view .options-table-wrap')).toBeTruthy();
  });

  it('renders Add trade as the same Candles workbench as Quant, without the Portfolio assignment grid', () => {
    stubTradingFetch();
    const { container } = render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);

    expect(container.querySelector('.portfolio-split')).toBeNull();
    expect(container.querySelector('.trader-bots-view')).toBeNull();
    expect(forecastMock.last?.quantChartFirst).toBe(true);
    expect(forecastMock.last?.backtestEnabled).toBe(true);
    expect(forecastMock.last?.backtestsSlot).toBeTypeOf('function');
    expect(forecastMock.last?.assignedBot).toBeUndefined();
  });

  it('opens a selected Portfolio assignment as the forecast overlay inside Add trade', async () => {
    stubTradingFetch();
    const resize = stubResizeObserver();
    render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    resize(1000);

    const assignment = await screen.findByRole('button', { name: 'Highlight SPY Turtle' }, { timeout: 3000 });
    fireEvent.click(assignment);

    await waitFor(() => expect(forecastMock.last?.assignedBot).toMatchObject({ id: 'assignment-1' }));
    expect(screen.getByRole('tab', { name: 'Add trade' }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('tab', { name: 'Forecast' })).toBeNull();
  });

  it('keeps multi-select checkboxes in Portfolio where they drive batch start/stop actions', async () => {
    stubTradingFetch();
    const resize = stubResizeObserver();
    const { container } = render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    resize(1000);

    await screen.findByRole('button', { name: 'Highlight SPY Turtle' }, { timeout: 3000 });
    expect(container.querySelectorAll('.trader-bots-view input[type=checkbox]').length).toBeGreaterThan(0);
    expect(screen.getByRole('button', { name: 'Start selected' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Stop selected' })).toBeTruthy();
  });

  it('resizes and restores the Portfolio split through the existing shared pull tab', async () => {
    stubTradingFetch();
    const resize = stubResizeObserver();
    render(<TradingUI symbol="SPY" projectId="project-one" card={trader} forecastCard={trader} />);
    fireEvent.click(screen.getByRole('tab', { name: 'Portfolio' }));
    const divider = await screen.findByRole('separator', { name: 'Resize exposure map and bots' });

    resize(1000);
    expect(Number(divider.getAttribute('aria-valuenow'))).toBeGreaterThan(0);
    expect(Number(divider.getAttribute('aria-valuemax'))).toBe(980);

    fireEvent.keyDown(divider, { key: 'ArrowDown', ctrlKey: true });
    expect(divider.getAttribute('aria-valuenow')).toBe('980');
    fireEvent.keyDown(divider, { key: 'Enter' });
    expect(Number(divider.getAttribute('aria-valuenow'))).toBeGreaterThan(0);
    expect(Number(divider.getAttribute('aria-valuenow'))).toBeLessThan(980);
  });
});
