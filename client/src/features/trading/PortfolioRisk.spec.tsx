// @vitest-environment jsdom
// Entity: Trading
// Relationship: Verifies the Quant risk view renders required calculation failures as actionable errors.
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { applicationFetch } from '../../lib/applicationApi';
import PortfolioRisk from './PortfolioRisk';

vi.mock('../../lib/applicationApi', () => ({ applicationFetch: vi.fn() }));
afterEach(cleanup);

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
