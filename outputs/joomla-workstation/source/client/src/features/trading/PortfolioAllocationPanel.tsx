// Entity: Trading
// Relationship: Displays the selected Project’s saved allocation targets alongside broker-observed allocation.
import type { PortfolioAllocation } from './tradingState';
import { optionMoney, type OptionsSizing } from './OptionPayoff';

const percent = (value: number | null) => value == null ? '—' : `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;

export default function PortfolioAllocationPanel({ allocation, sizing }: {
  allocation?: PortfolioAllocation;
  sizing?: OptionsSizing;
}) {
  const categories = allocation?.policySaved
    ? allocation.categories.filter(row => row.targetPercent !== 0 || (row.currentValueUsd ?? 0) !== 0) : [];
  if (!categories.length && !sizing) return null;

  return <section aria-label="Allocation and sizing" className="portfolio-allocation">
    <header><strong>Allocation and sizing</strong></header>
    {categories.length > 0 && <table>
      <thead><tr><th>Category</th><th>Target</th><th>Observed</th></tr></thead>
      <tbody>{categories.map(row => <tr key={row.id}>
        <th scope="row">{row.name}</th>
        <td>{percent(row.targetPercent)}</td>
        <td>{percent(row.currentPercent)}</td>
      </tr>)}</tbody>
    </table>}
    {sizing && <dl className="trading-plan-terms">
      <div><dt>Options sizing target</dt><dd>{percent(sizing.percent)}</dd></div>
      {sizing.capacityUsd != null && <div><dt>Target value</dt><dd>{optionMoney(sizing.capacityUsd)}</dd></div>}
    </dl>}
  </section>;
}
