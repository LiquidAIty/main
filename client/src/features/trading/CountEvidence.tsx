/**
 * Entity: Trading
 * Relationship: Displays candle-level Count contributions and the retained validation evidence for a forecast.
 */
import { useState } from 'react';

export type CountCandle = {
  target: string; availableAfter: string; count: number | null;
  votes: { configurationId: string; component: string; vote: -1 | 0 | 1; fitFactor: number | null; contribution: number;
    marketVote?:-1|0|1; marketContribution?:number;
    prediction?: unknown; actual?: unknown; correct?: boolean | null }[];
};
export type CountGroup = {
  timeframe: string | null; horizon: number | null; cutoff: string | null; count: number | null;
  candles?: CountCandle[]; nextCandle?: string; participating: number;
  supporting: number; opposing: number; neutral: number; sizingPopulation?: number; populationVersion?: string;
  hasVotingEvidence?: boolean; management?: string;
  investmentCount?:number|null; kronosFutureContribution?:number|null;
  recordedKronosPolicy?:'K1'|'K2'|'K3'|null;
  countManagement?:{entry:boolean;exit:boolean;pyramid:boolean};
  countThresholds?:Record<'exit'|'pyramid',{value:number|null;status:string;eligible:number;decisionSteps:number}>;
  openingSize?:{baseInvestmentUsd?:number|null;multiplier?:number|null;requestedInvestmentUsd?:number|null;
    quantity?:number|null;status:string};
  pyramidSizing?:{targetInvestmentUsd?:number;additionalInvestmentUsd?:number;quantity:number};
  unavailableModels?: string[]; intervalModels?: string[];
};
export type CountDiagnostics = {
  byLead: { component: string; timeframe: string; lead: number; correct: number; incorrect: number; neutral: number; unresolved: number }[];
  fitHistory: { component: string; timeframe: string; points: { origin: string; fitFactor: number | null }[] }[];
  correlations: { timeframe: string; a: string; b: string; vote: number | null; error: number | null; voteSamples: number; errorSamples: number }[];
  outcomes: { timeframe: string; sign: string; magnitude: number; favorable: number; adverse: number; flat: number }[];
};
export type CountReview = {
  diagnostics?: CountDiagnostics; entry?: { groups: CountGroup[]; quantity?: number; sizing?:CountGroup['openingSize'] };
  management?: { action: string; quantity: number; forecastEvidence: CountGroup[] }[];
};

const amount = (n: number | null) => n == null ? 'Unavailable' : (n > 0 ? '+' : '') + Number(n.toFixed(3));
const pct = (n: number) => (100 * n).toLocaleString(undefined, { maximumFractionDigits: 1 }) + '%';
const dollars = (n?: number | null) => n == null ? 'Unavailable' : n.toLocaleString(undefined,{style:'currency',currency:'USD'});
const thresholdStatus:Record<string,string>={calibrated:'Calibrated',manual:'Manual',stale:'Last calibrated',unsupported:'Fallback'};

export function CountEvidence({ group, selected, onSelect, review, compareObservations }: {
  group?: CountGroup; selected: number | null; onSelect: (target: number) => void; review?: CountReview;
  compareObservations?: boolean;
}) {
  const [model, setModel] = useState('');
  const candles = group?.candles ?? [];
  const current = candles.find(item => Date.parse(item.target) === selected) ?? candles[0];
  const diagnostics = review?.diagnostics;
  const fit = diagnostics?.fitHistory.filter(row => !group?.timeframe || row.timeframe === group.timeframe) ?? [];
  const activeModel = fit.some(row => row.component === model) ? model : fit[0]?.component;
  const frame = group?.timeframe;
  if (!current && !review) return null;
  return <section className="wb-count-evidence" aria-label="Confidence Count inspector">
    {current && <>
      <label>Forecast candle <select value={current.target} onChange={event => onSelect(Date.parse(event.target.value))}>
        {candles.map((item, index) => <option key={item.target} value={item.target}>
          {index + 1} · {new Date(item.target).toLocaleString()} · {amount(item.count)}
        </option>)}
      </select></label>
      <p>Directional Count {amount(current.count)} · {current.votes.length} recorded contributions
        {group?.recordedKronosPolicy==='K2'&&' · Includes later Kronos leads'}</p>
      {group?.investmentCount!=null&&<p>Sizing Count {amount(group.investmentCount)}
        {group.kronosFutureContribution!=null&&' · Later Kronos '+amount(group.kronosFutureContribution)+
          (group.recordedKronosPolicy==='K2'?' included above':group.recordedKronosPolicy==='K3'?' for sizing':' recorded')}</p>}
      {group?.countThresholds&&<p>{(['exit','pyramid'] as const).map(action=>{
        const setting=group.countThresholds![action];
        const status=group.countManagement?.[action]===false?'Off':setting.value==null?'Not calibrated':thresholdStatus[setting.status]??setting.status;
        return <span key={action}>{action==='exit'?'Exit':' · Pyramid'} {amount(setting.value)} ({status}, {setting.eligible} eligible)</span>;
      })}</p>}
      {group?.openingSize&&<p>Original investment {dollars(group.openingSize.baseInvestmentUsd)}
        {' · '}Entry multiplier {group.openingSize.multiplier??'Unavailable'}
        {' · '}Calculated opening investment {dollars(group.openingSize.requestedInvestmentUsd)}
        {group.openingSize.quantity!=null&&` · ${group.openingSize.quantity} shares before broker limits`}</p>}
      {group?.pyramidSizing&&<p>Target investment {dollars(group.pyramidSizing.targetInvestmentUsd)}
        {' · '}Additional investment {dollars(group.pyramidSizing.additionalInvestmentUsd)}</p>}
      {(group?.populationVersion||group?.sizingPopulation!=null)&&<details><summary>Count provenance</summary>
        {group?.cutoff&&<p>Decision cutoff {new Date(group.cutoff).toLocaleString()}</p>}
        {group?.sizingPopulation!=null&&<p>Sizing population {group.sizingPopulation}</p>}
        {group?.populationVersion&&<p>Population version {group.populationVersion}</p>}
      </details>}
      {current.votes.length > 0 && <details open>
        <summary>Model contributions</summary>
        <div className="options-table-wrap"><table><thead><tr><th>Model</th>{compareObservations && <><th>Forecast</th><th>Actual</th><th>Result</th></>}
          <th>Vote</th><th>Fit Factor</th><th>Contribution</th></tr></thead>
          <tbody>{current.votes.map(vote => <tr key={vote.configurationId}>
            <th scope="row">{vote.component}</th>
            {compareObservations && <>
              <td>{JSON.stringify(vote.prediction) ?? 'Unavailable'}</td>
              <td>{vote.actual == null ? 'Unresolved' : JSON.stringify(vote.actual)}</td>
              <td>{vote.correct == null ? 'Unresolved' : vote.correct ? 'Correct' : 'Incorrect'}</td>
            </>}
            <td>{amount(vote.vote)}</td>
            <td>{vote.fitFactor==null?'Unavailable':pct(vote.fitFactor)}</td><td>{amount(vote.contribution)}</td>
          </tr>)}</tbody>
        </table></div>
      </details>}
      {!!(group?.unavailableModels?.length || group?.intervalModels?.length) && <details>
        <summary>Forecast coverage</summary>
        {!!group?.unavailableModels?.length && <p>Unavailable · {group.unavailableModels.join(', ')}</p>}
        {!!group?.intervalModels?.length && <p>Interval only · {group.intervalModels.join(', ')}</p>}
      </details>}
    </>}
    {review?.entry && <details>
      <summary>Quant opening evidence</summary>
      {review.entry.quantity != null && <p>Submitted quantity {review.entry.quantity}</p>}
      {review.entry.sizing&&<p>Original investment {dollars(review.entry.sizing.baseInvestmentUsd)}
        {' · '}Entry multiplier {review.entry.sizing.multiplier??'Unavailable'}
        {' · '}Calculated opening investment {dollars(review.entry.sizing.requestedInvestmentUsd)}</p>}
      {review.entry.groups.map(row => <p key={row.timeframe + '/' + row.horizon}>
        {row.timeframe} · Count {amount(row.count)} · {row.participating} votes
        {row.sizingPopulation != null && ' · Sizing denominator ' + row.sizingPopulation}
      </p>)}
      {!review.entry.groups.length && <p>No opening Count evidence was retained.</p>}
    </details>}
    {!!review?.management?.length && <details>
      <summary>Trader management evidence</summary>
      {review.management.map((event, index) => <p key={index}>
        {event.action} · Quantity {event.quantity}
        {event.forecastEvidence.map(row => ' · Count ' + amount(row.count)).join('')}
      </p>)}
    </details>}
    {diagnostics && <details>
      <summary>Forecast validation</summary>
      {activeModel ? <>
        <label>Model <select value={activeModel} onChange={event => setModel(event.target.value)}>
          {[...new Set(fit.map(row => row.component))].map(name => <option key={name}>{name}</option>)}
        </select></label>
        <details><summary>Accuracy by forecast lead</summary>
          {diagnostics.byLead.filter(row => row.component === activeModel && (!frame || row.timeframe === frame)).map(row => {
            const resolved = row.correct + row.incorrect;
            return <p key={row.timeframe + '/' + row.lead}>
              {row.timeframe} · Lead {row.lead} · {resolved ? pct(row.correct / resolved) : 'Unresolved'}
              {' · '}{row.correct} correct · {row.incorrect} incorrect · {row.unresolved} unresolved · {row.neutral} neutral votes
            </p>;
          })}
        </details>
        <details><summary>Fit Factor history</summary>
          {fit.filter(row => row.component === activeModel).flatMap(row => row.points.map(point =>
            <p key={row.timeframe + '/' + point.origin}>{point.fitFactor!=null&&<meter min={0} max={1} value={point.fitFactor}
              aria-label={`Fit Factor ${pct(point.fitFactor)}`} />} {row.timeframe} · {new Date(point.origin).toLocaleString()} · {point.fitFactor==null?'Unavailable':pct(point.fitFactor)}</p>))}
        </details>
        <details><summary>Next-candle vote and error correlations</summary>
          {diagnostics.correlations.filter(row => (!frame || row.timeframe === frame) && (row.a === activeModel || row.b === activeModel)).map(row =>
            <p key={row.timeframe + '/' + row.a + '/' + row.b}>{row.a === activeModel ? row.b : row.a}
              {' · Votes '}{amount(row.vote)} ({row.voteSamples}) · Errors {amount(row.error)} ({row.errorSamples})</p>)}
        </details>
      </> : <p>No retained forecast contributions.</p>}
      <details><summary>Count and observed next-candle direction</summary>
        {diagnostics.outcomes.filter(row => !frame || row.timeframe === frame).map(row =>
          <p key={row.timeframe + '/' + row.sign + '/' + row.magnitude}>
            {row.timeframe} · {row.sign} {row.sign === 'zero' ? '0' : row.magnitude + '–<' + (row.magnitude + 1)}
            {' · '}{row.favorable} favorable · {row.adverse} adverse · {row.flat} flat
          </p>)}
      </details>
    </details>}
  </section>;
}
