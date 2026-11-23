// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies the Portfolio map distinguishes broker-held value, unfilled entry commitments, and unpriced or closing orders.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import PortfolioExposureMap from './PortfolioExposureMap';
import type { PaperOrder, PaperPosition } from './tradingState';

afterEach(cleanup);

const order: PaperOrder = {
  orderId: 'entry-id', clientOrderId: 'paper-entry', symbol: 'PL', side: 'buy',
  quantity: 474, filledQuantity: 0, limitPrice: 10.49, positionIntent: 'buy_to_open',
  pendingEntryValueUsd: 4972.26, type: 'limit', status: 'accepted', stopPrice: null,
  averageFillPrice: null, createdAt: null, updatedAt: null, filledAt: null,
};
const held: PaperPosition = {
  symbol: 'SPY', side: 'long', quantity: 2, currentPrice: 520, averageEntryPrice: 510,
  marketValueUsd: 1040, costBasisUsd: 1020, unrealizedPnlUsd: 20, strategy: null,
};

it('opens on priced pending entries when the account has no positions', () => {
  render(<PortfolioExposureMap positions={[]} orders={[
    order,
    { ...order, orderId: 'exit-id', symbol: 'RDW', positionIntent: 'sell_to_close', pendingEntryValueUsd: null },
    { ...order, orderId: 'unpriced-id', symbol: 'SPCX', pendingEntryValueUsd: null },
  ]} />);
  fireEvent.click(screen.getByText('Exposure map'));
  expect(screen.getByRole('button', { name: 'Pending entries' }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.click(screen.getByRole('button', { name: /PL · \$4,972\.26/ }));
  const detail = within(screen.getByLabelText('Selected exposure'));
  expect(detail.getByText('accepted')).toBeTruthy();
  expect(detail.getByText('474')).toBeTruthy();
  expect(screen.queryByRole('button', { name: /RDW/ })).toBeNull();
  expect(screen.getByText('Some orders lack verified entry pricing or terms.')).toBeTruthy();
});

it('keeps held value and cost basis separate from unfilled entry commitments', () => {
  render(<PortfolioExposureMap positions={[held]} orders={[order]} />);
  fireEvent.click(screen.getByText('Exposure map'));
  expect(screen.getByText('$1,040.00 · gross market value')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /SPY · \$1,040\.00/ }));
  expect(screen.getByText('$1,020.00')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Pending entries' }));
  expect(screen.queryByText('$1,020.00')).toBeNull();
  expect(screen.getByText('$4,972.26 · unfilled at entry limits')).toBeTruthy();
});
