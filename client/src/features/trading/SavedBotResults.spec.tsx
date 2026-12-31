// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies that saved ticker results render from the Quant endpoint and can open their saved market replay.
 */
import React from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { applicationFetch } from '../../lib/applicationApi';
import { SavedBotResults } from './SavedBotResults';

vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
afterEach(() => { cleanup(); vi.resetAllMocks(); });

const evidence = {
  ticker: 'SPY', markets: ['SPY'], modes: [], period: ['2026-01-02', '2026-01-05'],
  simulations: 12, startingCapital: 100000,
  ranking: [{ id: 'r1', bot: 'supertrend_long', mode: '', pnl: 1200, drawdown: 0.05,
    trades: 3, pyramid_fills: 1, original: { pnl: 800 } }],
  studies: [], replay: null,
};

it('loads saved ticker results and offers the recorded market', async () => {
  const api = vi.mocked(applicationFetch);
  api.mockResolvedValue(new Response(JSON.stringify(evidence)));
  const onMarket = vi.fn();
  render(<SavedBotResults scope={{ projectId: 'p', deckId: 'd', cardId: 'c' }} symbol="SPY" onMarket={onMarket} />);
  expect(await screen.findByText('Bot performance')).toBeTruthy();
  expect(api).toHaveBeenCalled();
  expect(JSON.parse(String(api.mock.calls[0]?.[1]?.body))).toMatchObject({ action: 'ticker_results', ticker: 'SPY' });
  fireEvent.click(screen.getByRole('button', { name: 'Review SPY market' }));
  expect(onMarket).toHaveBeenCalledWith('SPY', null);
});

it('reports an unavailable saved-results endpoint without inventing a result', async () => {
  const api = vi.mocked(applicationFetch);
  api.mockResolvedValue(new Response(JSON.stringify({ error: 'Ticker results unavailable.' }), { status: 503 }));
  render(<SavedBotResults scope={{ projectId: 'p', deckId: 'd', cardId: 'c' }} symbol="SPY" />);
  await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Ticker results unavailable.'));
});
