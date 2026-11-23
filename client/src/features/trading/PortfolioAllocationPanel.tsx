// Entity: Trading
// Relationship: Displays observed versus target Investment Category allocations and edits the user's saved Trader policy through the existing Card configuration callback, without submitting orders.
import { useEffect, useState } from 'react';
import type { AllocationCategory, AllocationPolicy, PaperPosition, PortfolioAllocation } from './tradingState';
import type { OptionsSizing } from './OptionPayoff';

const COLORS = ['#dba65b', '#719bc3', '#62b4b0', '#b98cbd', '#5796ae', '#9da86a', '#ba7d74', '#8a91c9', '#677887'];
const cash = (value: number | null) => value == null ? '—' : value.toLocaleString(undefined, { style: 'currency', currency: 'USD' });
const percent = (value: number | null) => value == null ? '—' : `${value.toFixed(1)}%`;

export function OptionsSizingGuide({ guidance, onSave }: { guidance: OptionsSizing; onSave?: (percent: number) => void }) {
  const [draft, setDraft] = useState(String(guidance.percent));
  useEffect(() => setDraft(String(guidance.percent)), [guidance.percent]);
  return <section aria-label="Options sizing" className="portfolio-allocation">
    <header><strong>Options sizing</strong><span>{guidance.percent}% of paper equity · {cash(guidance.capacityUsd)} guideline</span></header>
    {onSave && <form className="options-controls" onSubmit={event => {
      event.preventDefault();
      if (draft.trim() && Number(draft) >= 0 && Number(draft) <= 100) onSave(Number(draft));
    }}>
      <label>Options guideline %<input type="number" min="0" max="100" step="0.5" required value={draft}
        onChange={event => setDraft(event.target.value)} /></label>
      <button type="submit" disabled={Number(draft) === guidance.percent}>Save guideline</button>
    </form>}
    <dl className="trading-plan-terms">
      <div><dt>Paper equity</dt><dd>{cash(guidance.equityUsd)}</dd></div>
      <div><dt>Options buying power</dt><dd>{cash(guidance.optionsBuyingPowerUsd)}</dd></div>
      <div><dt>Open options net premium basis</dt><dd>{cash(guidance.netPremiumCostBasisUsd)}</dd></div>
      <div><dt>Broker options collateral used</dt><dd>{cash(guidance.brokerCollateralUsedUsd)}</dd></div>
    </dl>
    <p className="allocation-note">Option premiums can lose their full value. This guideline does not reserve cash or cap orders.</p>
    <details><summary>Risk per trade</summary>
      <table><thead><tr><th>Trade</th><th>Options guide share</th><th>Example loss budget</th></tr></thead>
        <tbody>{guidance.riskTiers.map(row => <tr key={row.name}><th scope="row">{row.name}</th>
          <td>{row.highPercent == null ? `Above ${row.lowPercent}%` : `${row.lowPercent}–${row.highPercent}%`}</td>
          <td>{row.lowRiskUsd == null ? '—' : row.highRiskUsd == null ? `Above ${cash(row.lowRiskUsd)}` : `${cash(row.lowRiskUsd)}–${cash(row.highRiskUsd)}`}</td>
        </tr>)}</tbody>
      </table>
    </details>
  </section>;
}

export default function PortfolioAllocationPanel({ allocation, positions, onSave, overview = false }: {
  allocation: PortfolioAllocation;
  positions: PaperPosition[];
  onSave?: (policy: AllocationPolicy) => void;
  overview?: boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [showCategories, setShowCategories] = useState(false);
  const [draft, setDraft] = useState(allocation.policy);
  useEffect(() => {
    if (!editing) setDraft(allocation.policy);
  }, [allocation.policy, editing]);
  const total = draft.categories.reduce((sum, row) => sum + row.targetPercent, 0);
  const valid = Math.abs(total - 100) < 0.000001 && draft.categories.every(row =>
    Number.isFinite(row.targetPercent) && row.minimumPercent >= 0 && row.minimumPercent <= row.targetPercent
    && row.maximumPercent >= row.targetPercent && row.maximumPercent <= 100
    && (row.maximumRiskPercent == null || (Number.isFinite(row.maximumRiskPercent) && row.maximumRiskPercent >= 0 && row.maximumRiskPercent <= 100)))
    && draft.permittedInstrumentTypes.length > 0
    && [draft.minimumLiquidReservePercent, draft.maximumPositionLossPercent, draft.maximumPositionWeightPercent]
      .every(value => value == null || (Number.isFinite(value) && value >= 0 && value <= 100))
    && draft.minimumLiquidReservePercent <= (draft.categories.find(row => row.id === 'cash')?.maximumPercent ?? 0);
  const update = (id: string, field: keyof Omit<AllocationCategory, 'id'>, value: string) =>
    setDraft(current => ({ ...current, preset: 'Custom', categories: current.categories.map(row => row.id === id
      ? { ...row, [field]: field === 'maximumRiskPercent' && value === '' ? null : Number(value) } : row) }));
  const categoryName = (id: string) => allocation.categories.find(row => row.id === id)?.name || id;
  const held = allocation.reportedCashUsd !== null && positions.every(p => p.marketValueUsd != null)
    ? positions.reduce((sum, position) => sum + position.marketValueUsd!, 0) : null;
  const capital = [
    ['Cash after pending entries', allocation.reportedCashUsd == null || allocation.reservedCapitalUsd == null
      ? null : Math.max(0, allocation.reportedCashUsd - allocation.reservedCapitalUsd)],
    ['Pending entries', allocation.reservedCapitalUsd],
    ['Held market value', held],
  ] as const;
  const knownCapital = capital.every(([, value]) => value != null && value >= 0);
  const save = () => {
    if (!valid || !onSave) return;
    onSave(draft);
    setEditing(false);
  };
  return <section aria-label="Investment Categories" className="portfolio-allocation">
    <header><strong>Investment Categories</strong>
      {overview && !editing && <button type="button" aria-expanded={showCategories}
        onClick={() => setShowCategories(!showCategories)}>{showCategories?'Hide categories':'Categories'}</button>}
      {onSave && <button type="button" aria-expanded={editing} onClick={() => { setDraft(allocation.policy); setEditing(!editing); }}>
        {editing ? 'Cancel' : 'Edit allocation'}</button>}
    </header>
    {knownCapital && <div aria-hidden="true" style={{ display: 'flex', height: 7, overflow: 'hidden', borderRadius: 4 }}>
      {capital.map(([label, value], index) => <span key={label}
        style={{ flexGrow: value!, backgroundColor: COLORS[index], flexBasis: 0 }} />)}
    </div>}
    <dl aria-label="Observed capital" className="trading-plan-terms">
      {([['Equity', allocation.portfolioValueUsd], ['Cash balance', allocation.reportedCashUsd],
        ['Buying power', allocation.brokerBuyingPowerUsd], ...capital,
        ['Available unreserved', allocation.availableUnreservedCashUsd]] as const).map(([label, value]) =>
        <div key={label}><dt>{label}</dt><dd>{cash(value)}</dd></div>)}
    </dl>
    {overview && !showCategories && !editing && <div className="allocation-table-wrap"><table>
      <thead><tr><th>Allocation</th><th>Target</th><th>Actual</th></tr></thead>
      <tbody>{allocation.categories.filter(row => row.targetPercent || row.currentValueUsd).map(row =>
        <tr key={row.id}><th scope="row">{row.name}</th>
          {[row.targetPercent, row.currentPercent].map((value, index) => <td key={index}>
            <div style={{ fontVariantNumeric: 'tabular-nums' }}>{percent(value)}</div>
            {value != null && <div aria-hidden="true" style={{ height: 4, background: '#28323f', borderRadius: 2 }}>
              <div style={{ width: `${Math.max(0, Math.min(100, value))}%`, height: '100%',
                borderRadius: 2, background: index === 0 ? '#73929a' : '#62b4b0' }} />
            </div>}
          </td>)}
        </tr>)}</tbody>
    </table></div>}
    {(!overview || showCategories || editing) && <>
    {!allocation.policySaved && <p className="allocation-note">High Options preset · not yet saved. Targets do not authorize investment.</p>}
    <div className="allocation-table-wrap"><table>
      <thead><tr><th>Investment Category</th><th>Target</th><th>Observed</th>{editing && <><th>Min</th><th>Max</th><th>Risk limit</th></>}</tr></thead>
      <tbody>{draft.categories.map((row, index) => {
        const actual = allocation.categories.find(item => item.id === row.id);
        return <tr key={row.id}>
          <th scope="row"><span aria-hidden="true" style={{ color: COLORS[index] }}>● </span>{categoryName(row.id)}</th>
          <td>{editing ? <input aria-label={`${categoryName(row.id)} target percent`} type="number" min="0" max="100" step="0.5"
            value={row.targetPercent} onChange={event => update(row.id, 'targetPercent', event.target.value)} /> : percent(row.targetPercent)}</td>
          <td title={cash(actual?.currentValueUsd ?? null)}>{percent(actual?.currentPercent ?? null)}</td>
          {editing && (['minimumPercent', 'maximumPercent', 'maximumRiskPercent'] as const).map(field => <td key={field}>
            <input aria-label={`${categoryName(row.id)} ${field}`} type="number" min="0" max="100" step="0.5"
              value={row[field] ?? ''} placeholder={field === 'maximumRiskPercent' ? 'Unset' : ''}
              onChange={event => update(row.id, field, event.target.value)} /></td>)}
        </tr>;
      })}</tbody>
    </table></div>
    {editing && <form onSubmit={event => {
      event.preventDefault();
      void save();
    }}>
      <p role={valid ? 'status' : 'alert'}>Targets: {total.toFixed(1)}%{valid ? '' : ' · require 100% and valid limits'}</p>
      <details><summary>Risk limits and holdings</summary><div className="allocation-fields">
        {([['minimumLiquidReservePercent', 'Minimum liquid reserve %'], ['maximumPositionLossPercent', 'Maximum position loss %'],
          ['maximumPositionWeightPercent', 'Maximum position allocation %']] as const).map(([field, label]) => <label key={field}>{label}
          <input type="number" min="0" max="100" step="0.5" aria-label={label} value={draft[field] ?? ''} placeholder="Unset"
            onChange={event => setDraft(current => ({ ...current, preset: 'Custom', [field]: event.target.value === '' && field !== 'minimumLiquidReservePercent' ? null : Number(event.target.value) }))} /></label>)}
        <fieldset><legend>Permitted instruments</legend>{['equity', 'etf', 'option'].map(instrument => <label key={instrument}>
          <input type="checkbox" checked={draft.permittedInstrumentTypes.includes(instrument)} onChange={event => setDraft(current => ({
            ...current, preset: 'Custom', permittedInstrumentTypes: event.target.checked
              ? [...current.permittedInstrumentTypes, instrument] : current.permittedInstrumentTypes.filter(item => item !== instrument),
          }))} />{instrument === 'etf' ? 'ETF' : instrument === 'equity' ? 'Equity' : 'Option'}</label>)}</fieldset>
        {positions.map(position => { const id = position.instrumentId || position.symbol;
          return <label key={id}>{position.symbol}<select aria-label={`${position.symbol} Investment Category`}
            value={draft.positionCategories[id] || ''} onChange={event => setDraft(current => {
              const assigned = { ...current.positionCategories };
              if (event.target.value) assigned[id] = event.target.value; else delete assigned[id];
              return { ...current, preset: 'Custom', positionCategories: assigned };
            })}><option value="">Unassigned</option>{allocation.categories.filter(row => row.id !== 'cash')
              .map(row => <option key={row.id} value={row.id}>{row.name}</option>)}</select></label>;
        })}
      </div></details>
      <button type="submit" disabled={!valid}>Apply allocation</button>
    </form>}
    <details><summary>Capital and allocation headroom</summary>
      <dl className="trading-plan-terms">{([
        ['Reported cash', allocation.reportedCashUsd], ['Broker buying power', allocation.brokerBuyingPowerUsd],
        ['Settled cash', allocation.settledCashUsd], ['Pending entry commitments', allocation.reservedCapitalUsd],
        ['Expected exit proceeds', allocation.expectedExitProceedsUsd], ['Liquid reserve', allocation.minimumLiquidReserveUsd],
        ['Unreserved cash ceiling', allocation.availableUnreservedCashUsd],
      ] as const).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{cash(value)}</dd></div>)}</dl>
      <table><thead><tr><th>Allocation Lane</th><th>To target</th><th>To maximum</th></tr></thead><tbody>
        {allocation.categories.map(row => <tr key={row.id}><th>{row.name}</th><td>{cash(row.targetHeadroomUsd)}</td><td>{cash(row.maximumHeadroomUsd)}</td></tr>)}
      </tbody></table>
      {allocation.unassignedPositions.length > 0 && <p>Unassigned holdings: {allocation.unassignedPositions.join(', ')}</p>}
      {allocation.positionsWithMissingValue.length > 0 && <p>Missing market value: {allocation.positionsWithMissingValue.join(', ')}</p>}
      {allocation.shortPositions.length > 0 && <p>Short positions require margin-aware comparison: {allocation.shortPositions.join(', ')}</p>}
      {!allocation.allocationComplete && <p>Observed category totals are not fully reconciled to account equity.</p>}
      {allocation.limitations.map(line => <p key={line} className="allocation-note">{line}</p>)}
    </details></>}
  </section>;
}
