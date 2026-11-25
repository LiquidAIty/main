// @vitest-environment jsdom
// Entity: Trading
// Relationship: Verifies read-only saved allocation targets and distinguishes unknown broker observations.
import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import PortfolioAllocationPanel from './PortfolioAllocationPanel';
import { readTradingConfiguration, type PortfolioAllocation } from './tradingState';

const categories = [
  ['options', 'Options', 25], ['day_trading', 'Day Trading', 0], ['swing_trading', 'Swing Trading', 10],
  ['microcaps', 'Microcaps', 5], ['core', 'Core Investments', 35], ['defensive', 'Bonds / Defensive Investments', 10],
  ['crypto', 'Crypto', 0], ['prediction_markets', 'Prediction Markets', 0], ['cash', 'Cash / Liquid Reserves', 15],
] as const;
const policy = {
  schemaVersion: 'portfolio.policy.v1' as const, preset: 'High Options' as const,
  categories: categories.map(([id, , targetPercent]) => ({ id, targetPercent, minimumPercent: 0, maximumPercent: 100, maximumRiskPercent: null })),
  positionCategories: {}, permittedInstrumentTypes: ['equity', 'etf', 'option'], minimumLiquidReservePercent: 0,
  maximumPositionLossPercent: null, maximumPositionWeightPercent: null,
};
export const allocation: PortfolioAllocation = {
  policy, policyHash: 'initial', policySaved: false,
  categories: categories.map(([id, name, targetPercent]) => ({ id, name, targetPercent, minimumPercent: 0, maximumPercent: 100, maximumRiskPercent: null,
    currentValueUsd: null, currentPercent: null, targetValueUsd: null, maximumHeadroomUsd: null, targetHeadroomUsd: null })),
  portfolioValueUsd: null, reportedCashUsd: null, settledCashUsd: null, brokerBuyingPowerUsd: null, reservedCapitalUsd: 0,
  expectedExitProceedsUsd: null, minimumLiquidReserveUsd: null, availableUnreservedCashUsd: null,
  unassignedValueUsd: null, unassignedPositions: [], positionsWithMissingValue: [], shortPositions: [],
  allocationComplete: false, executionAuthorized: false, limitations: [],
};

afterEach(cleanup);
describe('Portfolio allocation display', () => {
  it('shows the saved target and leaves an unavailable observation blank', () => {
    render(<PortfolioAllocationPanel allocation={{ ...allocation, policySaved: true }} />);
    const options = screen.getByRole('rowheader', { name: 'Options', exact: true }).closest('tr')!;
    expect(within(options).getAllByRole('cell').map(cell => cell.textContent)).toEqual(['25%', '—']);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByRole('spinbutton')).toBeNull();
  });

  it('omits the fallback allocation when the Project has no saved targets', () => {
    render(<PortfolioAllocationPanel allocation={allocation} />);
    expect(screen.queryByRole('region', { name: 'Allocation and sizing' })).toBeNull();
  });
  it('retains the complete policy when the existing settings reader handles an unrelated risk edit', () => {
    const config = readTradingConfiguration({ trading: { paperBudgetUsd: 12345, allocationPolicy: policy } });
    expect(config.trading.allocationPolicy).toEqual(policy);
    expect(config.trading.paperBudgetUsd).toBe(12345);
    expect(config.trading.executionApproved).toBe(false);
  });
});
