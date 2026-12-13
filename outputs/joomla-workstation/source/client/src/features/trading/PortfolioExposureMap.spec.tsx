// @vitest-environment jsdom
/**
 * Entity: Trading
 * Relationship: Verifies the Portfolio map distinguishes broker-held value, unfilled entry commitments, and unpriced or closing orders.
 */
import { cleanup, render, screen, within } from '@testing-library/react';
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

it('shows priced pending entries without controls when there are no held positions', () => {
  render(<PortfolioExposureMap positions={[]} orders={[
    order,
    { ...order, orderId: 'exit-id', symbol: 'RDW', positionIntent: 'sell_to_close', pendingEntryValueUsd: null },
    { ...order, orderId: 'unpriced-id', symbol: 'SPCX', pendingEntryValueUsd: null },
  ]} />);
  expect(screen.getByRole('img', { name: 'PL · Pending · $4,972.26' })).toBeTruthy();
  expect(screen.queryByRole('img', { name: /RDW|SPCX/ })).toBeNull();
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.getByText('Some exposures have no observed value.')).toBeTruthy();
});

it('puts held market value and pending commitment on the same map', () => {
  render(<PortfolioExposureMap positions={[held]} orders={[order]} />);
  const map = within(screen.getByRole('group', { name: 'Held value and pending entries' }));
  expect(map.getByRole('img', { name: 'SPY · Held · $1,040.00' })).toBeTruthy();
  expect(map.getByRole('img', { name: 'PL · Pending · $4,972.26' })).toBeTruthy();
});
