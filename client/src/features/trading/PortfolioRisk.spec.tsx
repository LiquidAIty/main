// @vitest-environment jsdom
// Entity: Trading
// Relationship: Checks saved proposal evidence, comparison warnings and actionable calculation failures in Quant risk.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { applicationFetch } from '../../lib/applicationApi';
import PortfolioRisk from './PortfolioRisk';

vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
afterEach(() => {
  cleanup();
  vi.mocked(applicationFetch).mockReset();
});

it('distinguishes saved quotes, missing costs and unmatched alternatives before comparison', async () => {
  const proposals = [
    { proposalId: 'one', author: 'Designer', cardId: 'a', symbol: 'RKLB', type: 'equity', side: 'long',
      analystForecastId: 'original-book', quoteObservedAt: '2026-11-23T17:00:00Z', informationCutoff: '2026-11-24T01:00:00Z' },
    { proposalId: 'two', author: 'Hedger', cardId: 'b', symbol: 'PL', type: 'equity', side: 'long',
      informationCutoff: '2026-11-23T01:00:00Z', costRecorded: true },
  ];
  vi.mocked(applicationFetch).mockResolvedValueOnce(Response.json({ proposals }));
  render(<PortfolioRisk projectId="project" deckId="deck" cardId="quant" portfolioCardId="trader" />);
  expect(await screen.findByText(/Different tickers/)).toBeTruthy();
  expect(screen.getByText(/different cutoffs/i)).toBeTruthy();
  expect(screen.getByText(/8h before cutoff/)).toBeTruthy();
  expect(screen.getByText(/original-book/)).toBeTruthy();
  expect(screen.getByText(/Costs unknown/)).toBeTruthy();
  expect(screen.getByText(/Quote time unavailable/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Alternative'), { target: { value: '' } });
  expect(screen.queryByText(/Different tickers/)).toBeNull();
  expect(screen.queryByText(/Quote time unavailable/)).toBeNull();
});

it('requires a successful proposal read and retries only that read after a transport failure', async () => {
  const fetch = vi.mocked(applicationFetch).mockReset()
    .mockResolvedValueOnce(Response.json({ error: 'PYTHON_RAILS_UNAVAILABLE: baseUrl=http://127.0.0.1:8003' }, { status: 500 }))
    .mockResolvedValueOnce(Response.json({ proposals: [] }));
  render(<PortfolioRisk projectId="project" deckId="deck" cardId="quant" portfolioCardId="trader" />);
  const retry = await screen.findByRole('button', { name: 'Retry proposals' });
  const compare = screen.getByRole<HTMLButtonElement>('button', { name: 'Compare risk' });
  expect(compare.disabled).toBe(true);
  expect(screen.getByRole('alert').textContent).not.toContain('127.0.0.1');
  fireEvent.click(retry);
  await waitFor(() => expect(compare.disabled).toBe(false));
  expect(screen.queryByRole('alert')).toBeNull();
  expect(fetch.mock.calls).toHaveLength(2);
  expect(fetch.mock.calls.every(([path, init]) =>
    String(path).includes('risk-proposals?') && (init?.method ?? 'GET') === 'GET')).toBe(true);
});

it('shows the failed operation, reference, reason and correction without drawing a risk result', async () => {
  vi.mocked(applicationFetch)
    .mockResolvedValueOnce(Response.json({ proposals: [] }))
    .mockResolvedValueOnce(Response.json({ status: 'ERROR', operation: 'portfolio.risk_distribution',
      reference: { contributionId: 'exact-contribution' }, reason: 'Historical bars are unavailable.',
      correctiveAction: 'Restore completed bars through the shared cutoff.' }, { status: 400 }));
  render(<PortfolioRisk projectId="project" deckId="deck" cardId="quant" portfolioCardId="trader" />);
  const compare = screen.getByRole<HTMLButtonElement>('button', { name: 'Compare risk' });
  await waitFor(() => expect(compare.disabled).toBe(false));
  fireEvent.click(compare);

  const alert = within(await screen.findByRole('alert'));
  expect(alert.getByText('ERROR')).toBeTruthy();
  expect(alert.getByText(/portfolio\.risk_distribution/)).toBeTruthy();
  expect(alert.getByText('Historical bars are unavailable.')).toBeTruthy();
  expect(alert.getByText('Restore completed bars through the shared cutoff.')).toBeTruthy();
  expect(alert.getByText(/exact-contribution/)).toBeTruthy();
  expect(screen.queryByRole('img', { name: 'Modeled P&L by share of historical scenarios' })).toBeNull();
});
