/**
 * Entity: Trading
 * Relationship: Displays the calculated dollar payoff and interactive price-by-date scenarios for the active Options draft.
 */
import { useState } from 'react';

type Bounds = { netPremium: number; entryCost: number; maxLoss: number | null; maxProfit: number | null; breakevens: number[] };
type Point = { price: number; idea: number; combined: number | null };
export type Scenarios = {
  idea: Bounds; combined: Bounds | null; curve: Point[];
  heatmap: { dates: string[]; rows: { price: number; values: number[] }[] } | null;
  heatmapReason?: string;
};
const usd = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' });
export const optionMoney = (value?: number | null) => value == null ? '—' : usd.format(Math.abs(value) < .005 ? 0 : value);
const fraction = (value: number, total: number) => (value / total * 100).toFixed(2) + '%';

function payoffAt(curve: Point[], price: number, field: 'idea' | 'combined') {
  const i = Math.max(1, curve.findIndex(point => point.price >= price));
  const left = curve[i - 1], right = curve[i];
  if (left[field] == null || right[field] == null) return null;
  return left[field] + (right[field] - left[field]) * (price - left.price) / (right.price - left.price);
}

export default function OptionPayoff({ data, spot, strikes, allocation, portfolio, baseline }: {
  data: Scenarios; spot?: number; strikes: number[]; allocation?: number; portfolio?: number; baseline?: boolean;
}) {
  const [selected, setSelected] = useState<number>();
  const [scenarioCell, setScenarioCell] = useState<{ date: string; price: number }>();
  const { curve, heatmap } = data;
  const priceMin = curve[0].price, priceMax = curve[curve.length - 1].price;
  const price = Math.min(priceMax, Math.max(priceMin, selected ?? spot ?? strikes[0]));
  const numbers = curve.flatMap(point => [point.idea, point.combined ?? 0]);
  const bottom = Math.min(0, ...numbers), top = Math.max(0, ...numbers);
  const pad = Math.max((top - bottom) * .09, 1);
  const width = 760, height = 248, left = 82, right = 24, upper = 18, lower = 32;
  const x = (p: number) => left + (width - left - right) * (p - priceMin) / (priceMax - priceMin);
  const y = (p: number) => upper + (height - upper - lower) * (top + pad - p) / (top - bottom + 2 * pad);
  const xy = (field: 'idea' | 'combined') => curve.map(point => [x(point.price), y(point[field] ?? 0)].join(',')).join(' ');
  const rows: [string, Bounds | null][] = [['Idea', data.idea], ...(data.combined
    ? [['Idea + hedge', data.combined] as [string, Bounds]] : []), ['WAIT', null]];
  const selectedPnl = scenarioCell && heatmap?.rows.find(row => row.price === scenarioCell.price)
    ?.values[heatmap.dates.indexOf(scenarioCell.date)];

  return <section className="options-payoff" aria-label="Strategy payoff">
    <div className="options-payoff-head"><h3>Expiration P/L</h3><span>Net of stated costs</span></div>
    <div className="options-payoff-legend"><span>Idea</span>{data.combined && <span>Idea + hedge</span>}<span>WAIT · $0</span></div>
    <svg viewBox={'0 0 ' + width + ' ' + height} aria-label="Expiration P/L by underlying price" role="img"
      onPointerMove={event => {
        const point = event.currentTarget.createSVGPoint();
        point.x = event.clientX;
        point.y = event.clientY;
        const matrix = event.currentTarget.getScreenCTM();
        if (!matrix) return;
        const chartX = point.matrixTransform(matrix.inverse()).x;
        const ratio = Math.min(1, Math.max(0, (chartX - left) / (width - left - right)));
        setSelected(priceMin + ratio * (priceMax - priceMin));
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
        onChange={event => setSelected(Number(event.target.value))} />
      <output>{optionMoney(price)} · Idea {optionMoney(payoffAt(curve, price, 'idea'))}
        {data.combined && <> · Idea + hedge {optionMoney(payoffAt(curve, price, 'combined'))}</>}</output>
    </label>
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
    {portfolio != null && <p className="options-status">5% combined risk ceiling {optionMoney(portfolio * .05)}
      {' · '}{baseline ? 'Initial research baseline' : 'Reported portfolio value'} {optionMoney(portfolio)}
      {((data.combined ?? data.idea).maxLoss ?? Infinity) > portfolio * .05 && ' · Outside the research ceiling'}</p>}
    <div className="options-payoff-head"><h3>Price × date P/L</h3><span>{data.combined ? 'Idea + hedge' : 'Idea'}</span></div>
    {heatmap ? <div className="options-table-wrap options-heatmap">
      <table className="options-table" aria-label="Modeled price by date P/L"><thead><tr><th>Price</th>
        {heatmap.dates.map(date => <th key={date} scope="col">{date.slice(5)}</th>)}</tr></thead><tbody>
        {heatmap.rows.map(row => <tr key={row.price}><th scope="row">{optionMoney(row.price)}</th>
          {row.values.map((pnl, index) => <td key={heatmap.dates[index]} data-sign={pnl < 0 ? 'loss' : 'gain'}>
            <button type="button" title={heatmap.dates[index] + ' at ' + optionMoney(row.price)}
              aria-pressed={scenarioCell?.date === heatmap.dates[index] && scenarioCell.price === row.price}
              onClick={() => setScenarioCell({ date: heatmap.dates[index], price: row.price })}>{optionMoney(pnl)}</button>
          </td>)}</tr>)}
      </tbody></table>
      {scenarioCell && selectedPnl != null && <p className="options-status"><output>{scenarioCell.date} exit ·
        {' '}{optionMoney(scenarioCell.price)} underlying · {optionMoney(selectedPnl)} modeled P/L</output></p>}
    </div> : <p className="options-status">{data.heatmapReason || 'Pre-expiry scenario unavailable.'}</p>}
  </section>;
}
