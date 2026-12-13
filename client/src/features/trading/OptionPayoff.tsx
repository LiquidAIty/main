/**
 * Entity: Trading
 * Relationship: Displays the calculated dollar payoff and interactive price-by-date scenarios for the active Options draft.
 */
import { useState } from 'react';
import type { Forecast } from './KronosForecastPanel';

type Bounds = { netPremium: number; entryCost: number; maxLoss: number | null; maxProfit: number | null; breakevens: number[] };
type Point = { price: number; idea: number; combined: number | null };
type RiskTier = { name: string; lowPercent: number; highPercent: number | null; lowRiskUsd: number | null; highRiskUsd: number | null };
export type OptionsSizing = {
  percent: number; equityUsd: number | null; capacityUsd: number | null; optionsBuyingPowerUsd: number | null;
  netPremiumCostBasisUsd: number | null; brokerCollateralUsedUsd: number | null; riskTiers: RiskTier[];
};
export type OptionSizingImpact = {
  grossUnderlyingNotionalUsd: number | null; deltaEquivalentShares: number | null;
  underlying: string; expiryMonth: string; greeks: Record<string, number | null>; brokerCollateralUsd: number | null;
  riskTiers: Array<RiskTier & { lowContracts: number | null; highContracts: number | null }>;
  quantityScenarios: Array<{ quantity: number; netPremiumUsd: number; maxLossUsd: number | null }>;
  aboveOptionsGuide: boolean | null; aboveConcentratedRiskReference: boolean | null;
  relatedPlans?: Array<{ planId: string; title: string; symbol: string; sharedUnderlying: boolean; sharedSleeve: boolean }>;
};
export type Scenarios = {
  condor?: {putWidth:number;callWidth:number;multiplier:number;maxLoss:number;maxProfit:number}|null;
  rangeEvidence?: {completePaths:number;containment:number;terminalMean:number;expectedBreach:number;
    coveredWeight:number;independentSessions:number;touches:{strike:number;fraction:number}[];
    distribution:{p10:number;p90:number;unweighted:number[];empirical:number[]|null;persistence:number;realizedMove:number|null}}|null;
  idea: Bounds; combined: Bounds | null; curve: Point[];
  heatmap: { dates: string[]; rows: { price: number; values: number[] }[] } | null;
  heatmapReason?: string;
  sizingImpact?: OptionSizingImpact;
  forecastExpiry?: { model:string;lead:number;samples:number;completeRangeSamples:number;validTerminalSamples:number;
    chart:Forecast|null;targets:string[];
    sampledLows:number[];sampledHighs:number[];
    positivePayoffs:number;touches:{right:'call'|'put';strike:number;observed:number;unknown:number}[] };
};
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
export const optionMoney = (value?: number | null) => value == null ? '—' : usd.format(Math.abs(value) < .005 ? 0 : value);
const fraction = (value: number, total: number) => (value / total * 100).toFixed(2) + '%';

export function payoffAt(curve: Point[], price: number, field: 'idea' | 'combined') {
  const i = Math.max(1, curve.findIndex(point => point.price >= price));
  const left = curve[i - 1], right = curve[i];
  if (left[field] == null || right[field] == null) return null;
  return left[field] + (right[field] - left[field]) * (price - left.price) / (right.price - left.price);
}

export default function OptionPayoff({ data, spot, strikes, price, onPrice }: {
  data: Scenarios; spot?: number; strikes: number[]; price: number; onPrice: (value: number) => void;
}) {
  const { curve } = data;
  const priceMin = curve[0].price, priceMax = curve[curve.length - 1].price;
  const numbers = curve.flatMap(point => [point.idea, point.combined ?? 0]);
  const bottom = Math.min(0, ...numbers), top = Math.max(0, ...numbers);
  const pad = Math.max((top - bottom) * .09, 1);
  const width = 760, height = 248, left = 82, right = 24, upper = 18, lower = 32;
  const x = (p: number) => left + (width - left - right) * (p - priceMin) / (priceMax - priceMin);
  const y = (p: number) => upper + (height - upper - lower) * (top + pad - p) / (top - bottom + 2 * pad);
  const xy = (field: 'idea' | 'combined') => curve.map(point => [x(point.price), y(point[field] ?? 0)].join(',')).join(' ');

  return <section className="options-payoff" aria-label="Strategy payoff">
    <div className="options-payoff-head"><h3>Expiration P/L</h3><span>Net of stated costs</span></div>
    <div className="options-payoff-legend"><span>Idea</span>{data.combined && <span>Idea + hedge</span>}</div>
    <svg viewBox={'0 0 ' + width + ' ' + height} aria-label="Expiration P/L by underlying price" role="img"
      onPointerMove={event => {
        const point = event.currentTarget.createSVGPoint();
        point.x = event.clientX;
        point.y = event.clientY;
        const matrix = event.currentTarget.getScreenCTM();
        if (!matrix) return;
        const chartX = point.matrixTransform(matrix.inverse()).x;
        const ratio = Math.min(1, Math.max(0, (chartX - left) / (width - left - right)));
        onPrice(priceMin + ratio * (priceMax - priceMin));
      }}>
      {[top, 0, bottom].filter((v, i, a) => a.indexOf(v) === i).map(value => <g key={value}>
        <line x1={left} y1={y(value)} x2={width - right} y2={y(value)} className={value === 0 ? 'options-wait-line' : 'options-grid-line'} />
        <text x={left - 8} y={y(value) + 4} textAnchor="end">{optionMoney(value)}</text>
      </g>)}
      {[...new Set(strikes)].map(value => <line key={value} x1={x(value)} y1={upper} x2={x(value)} y2={height - lower} className="options-grid-line">
        <title>{optionMoney(value)} strike</title>
      </line>)}
      {spot != null && <line x1={x(spot)} y1={upper} x2={x(spot)} y2={height - lower} className="options-spot-line">
        <title>{optionMoney(spot)} observed underlying</title>
      </line>}
      <polyline points={xy('idea')} className="options-idea-line" />
      {data.combined && <polyline points={xy('combined')} className="options-hedge-line" />}
      {[...new Set([...data.idea.breakevens, ...(data.combined?.breakevens || [])])].map(value =>
        <circle cx={x(value)} cy={y(0)} r={3} className="options-breakeven" key={value}><title>{optionMoney(value)} breakeven</title></circle>)}
      <line x1={x(price)} y1={upper} x2={x(price)} y2={height - lower} className="options-cursor-line" />
      <text x={left} y={height - 8}>{optionMoney(priceMin)}</text>
      <text x={width - right} y={height - 8} textAnchor="end">{optionMoney(priceMax)}</text>
    </svg>
    <label className="options-probe">Underlying at expiration
      <input type="range" aria-label="Underlying at expiration" min={priceMin} max={priceMax} step=".01" value={price}
        onChange={event => onPrice(Number(event.target.value))} />
      <output>{optionMoney(price)} · Idea {optionMoney(payoffAt(curve, price, 'idea'))}
        {data.combined && <> · Idea + hedge {optionMoney(payoffAt(curve, price, 'combined'))}</>}</output>
    </label>
  </section>;
}

export function OptionRiskComparison({ data, spot, allocation, portfolio, rationale, relatedPlans }: {
  data: Scenarios; spot?: number; allocation?: number; portfolio?: number; rationale?: string;
  relatedPlans?: OptionSizingImpact['relatedPlans'];
}) {
  const rows: [string, Bounds | null][] = [['Idea', data.idea]];
  if (data.combined) rows.push(['Idea + hedge', data.combined]);
  const entry = (data.combined ?? data.idea).entryCost;
  const shares = spot && entry > 0 ? Math.floor(entry / spot) : 0;
  if (spot && shares > 0) rows.push(['Underlying · ' + shares + ' shares', {
    netPremium: 0, entryCost: shares * spot, maxLoss: shares * spot, maxProfit: null, breakevens: [spot],
  }]);
  return <>
    <div className="options-table-wrap options-risk">
      <table className="options-table" aria-label="Strategy risk comparison"><thead><tr><th>Alternative</th><th>Net premium</th><th>Entry with costs</th>
        <th>Max loss</th><th>Max profit</th><th>Breakeven</th></tr></thead><tbody>
        {rows.map(([name, result]) => <tr key={name}><th scope="row">{name}</th>
          <td>{optionMoney(result ? result.netPremium : 0)}</td><td>{optionMoney(result ? result.entryCost : 0)}</td>
          <td>{result && result.maxLoss == null ? 'Unbounded' : optionMoney(result?.maxLoss ?? 0)}
            {result?.maxLoss != null && allocation && <small>{fraction(result.maxLoss, allocation)} of target</small>}
            {result?.maxLoss != null && portfolio && <small>{fraction(result.maxLoss, portfolio)} of portfolio</small>}</td>
          <td>{result && result.maxProfit == null ? 'Unbounded' : optionMoney(result?.maxProfit ?? 0)}</td>
          <td>{result?.breakevens.map(optionMoney).join(' / ') || '—'}</td></tr>)}
      </tbody></table>
    </div>
    {shares > 0 && <p className="options-status">Underlying uses whole shares within the modeled entry cost at the observed close. Share fees and cash yield are excluded.</p>}
    {data.sizingImpact && <OptionSizingDetails impact={data.sizingImpact} rationale={rationale} relatedPlans={relatedPlans} />}
  </>;
}

function OptionSizingDetails({ impact, rationale, relatedPlans }: {
  impact: OptionSizingImpact; rationale?: string; relatedPlans?: OptionSizingImpact['relatedPlans'];
}) {
  return <>
    {(impact.aboveOptionsGuide || impact.aboveConcentratedRiskReference) && <p role="status">
      {impact.aboveOptionsGuide ? 'Net debit exceeds the options guideline.' : 'Modeled loss is above the concentrated-risk reference.'}
      {' '}{rationale || 'Review how it concentrates the portfolio before submitting.'}
    </p>}
    <details><summary>Size and exposure</summary>
      <dl className="trading-plan-terms">
        <div><dt>Underlying and expiry</dt><dd>{impact.underlying} · {impact.expiryMonth}</dd></div>
        <div><dt>Gross underlying notional</dt><dd>{optionMoney(impact.grossUnderlyingNotionalUsd)}</dd></div>
        <div><dt>Delta-equivalent shares</dt><dd>{impact.deltaEquivalentShares ?? 'Unavailable'}</dd></div>
        <div><dt>Broker collateral used</dt><dd>{optionMoney(impact.brokerCollateralUsd)}</dd></div>
        {Object.entries(impact.greeks).filter(([, value]) => value != null).map(([greek, value]) =>
          <div key={greek}><dt>{greek}</dt><dd>{value}</dd></div>)}
      </dl>
      {!!relatedPlans?.length && <div><strong>Shared exposures to review</strong><ul>
        {relatedPlans.map(plan => <li key={plan.planId}>{plan.title} · {plan.sharedUnderlying ? 'Same underlying' : 'Same sleeve'}</li>)}
      </ul></div>}
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Strategy units</th><th>Net premium</th><th>Modeled max loss</th></tr></thead>
        <tbody>{impact.quantityScenarios.map(row => <tr key={row.quantity}>
          <th scope="row">{row.quantity}</th><td>{optionMoney(row.netPremiumUsd)}</td><td>{row.maxLossUsd == null ? 'Unbounded' : optionMoney(row.maxLossUsd)}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="options-status">Size examples use this package’s modeled expiry loss. Assignment, exercise and slippage can change actual losses and funding.</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Risk reference</th><th>Whole strategy units</th></tr></thead>
        <tbody>{impact.riskTiers.map(row => <tr key={row.name}><th scope="row">{row.name}</th><td>
          {row.lowContracts == null ? '—' : row.highContracts == null ? `Above ${row.lowContracts}` : `${row.lowContracts}–${row.highContracts}`}
        </td></tr>)}</tbody>
      </table></div>
    </details>
  </>;
}

export type ModeledCell = { date: string; price: number; pnl: number };
export function OptionHeatmap({ data, selected, onSelect }: {
  data?: Scenarios; selected?: ModeledCell; onSelect: (cell: ModeledCell) => void;
}) {
  const [expiryOnly, setExpiryOnly] = useState(false);
  const heatmap = data?.heatmap;
  const dates = heatmap?.dates.map((date, index) => ({ date, index }));
  const visibleDates = expiryOnly ? dates?.slice(-1) : dates;
  return heatmap && visibleDates ? <div className="options-model-grid">
      <label className="options-expiry-toggle"><input type="checkbox" checked={expiryOnly}
        onChange={event => setExpiryOnly(event.target.checked)} /> Expiry only</label>
      <table className="options-table options-heatmap" aria-label="Modeled price by date P/L"><thead><tr><th>Price</th>
        {visibleDates.map(({ date }) => <th key={date} scope="col">{date.slice(5)}</th>)}</tr></thead><tbody>
        {heatmap.rows.map((row, rowIndex) => <tr key={row.price}><th scope="row">{optionMoney(row.price)}</th>
          {visibleDates.map(({ date, index }) => {
            const pnl = row.values[index];
            return <td key={date} data-sign={pnl < 0 ? 'loss' : pnl === 0 ? 'zero' : 'gain'}
              data-zero-edge={rowIndex > 0 && (pnl < 0) !== (heatmap.rows[rowIndex - 1].values[index] < 0)}>
              <button type="button" title={date + ' at ' + optionMoney(row.price)}
                aria-pressed={selected?.date === date && selected.price === row.price}
                onClick={() => onSelect({ date, price: row.price, pnl })}>{optionMoney(pnl)}</button>
            </td>;
          })}</tr>)}
      </tbody></table>
    </div> : <p className="options-status">{data?.heatmapReason || 'Price the legs and set valuation assumptions to model P/L before expiration.'}</p>;
}
