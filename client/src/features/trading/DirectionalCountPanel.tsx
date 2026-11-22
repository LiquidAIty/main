/**
 * Entity: Trading
 * Relationship: Edits directional Count settings and displays the Workbench's retained vote evidence.
 */
import React from 'react';

export type CountSetup = { version: 1; enabled: boolean; models: {component:string;weight?:number|null}[];
  fixedLogReturnBand?: number|null; familyPolicy: 'all'|'one-per-family'; representatives: Record<string,string>;
  qualification: 'show'|'qualified-only'; selection?:'all'|'selected' };
export const emptyCountSetup: CountSetup = {version:1,enabled:false,models:[],familyPolicy:'one-per-family',representatives:{},qualification:'qualified-only',selection:'all'};
export type CountResult = {signedCount:number|null; zeroKind:'balanced'|'neutral'|null; cutoff:string|null; horizon:number;
  symbol:string; timeframe:string;
  buyVotes:number;sellVotes:number;neutralVotes:number;admittedVotes:number;qualifiedVotes:number;selectedVotes:number;
  distinctFamilies:number;weightedCount:number|null;qualifiedModels?:number;asOf?:string;latestForecastAt?:string|null;
  representatives?:Record<string,string>;
  paperRsi?: {status:string;action?:string;position?:{symbol:string;quantity:number};
    count?:{signedCount:number|null;cutoff:string;forecastIds:string[]};indicators?:Record<string,{value:number}>};
  votes:{component:string;family:string;mode?:string;vote:number|null;
    admitted:boolean;reason?:string;forecastId?:string;qualification?:{status:string;workbenchRunId?:string;
      score?:number;baselineScore?:number;coverage?:number};native?:Record<string,unknown>}[] };

export function CountReadback({result}: {result?:CountResult}) {
  if (!result) return <p>Count evidence is unavailable for this view.</p>;
  const score = result.signedCount;
  const label = score == null ? 'Unavailable' : score > 0 ? `+${score} · Buy` : score < 0 ? `${score} · Sell`
    : `0 · ${result.zeroKind==='balanced'?'Balanced':'Neutral'}`;
  return <><p><strong>{label}</strong> · {result.buyVotes} Buy / {result.sellVotes} Sell / {result.neutralVotes} Neutral</p>
    <p>{result.admittedVotes} of {result.qualifiedModels??result.selectedVotes} accepted models voted · {result.distinctFamilies} families
      {result.distinctFamilies<result.admittedVotes?' · Family overlap':''}
      {result.weightedCount!=null?` · Weighted ${result.weightedCount}`:''}</p>
    <p>{result.symbol} · {result.timeframe} · {result.horizon} bars · {result.cutoff||'Cutoff unavailable'}</p>
    {result.asOf&&<p>{result.latestForecastAt? `Last forecast ${result.latestForecastAt} · ${Math.max(0,Math.round(
      (Date.parse(result.asOf)-Date.parse(result.latestForecastAt))/60_000))} min before this reading`:'Awaiting a fresh qualified forecast'}</p>}
    {result.paperRsi&&<details><summary>RSI on paper position</summary>
      {result.paperRsi.status==='available'&&result.paperRsi.position&&result.paperRsi.count?<>
        <p>{result.paperRsi.position.symbol} · {result.paperRsi.position.quantity} shares · {result.paperRsi.action==='EXIT_CONDITION'?'RSI exit condition met':'Hold'}</p>
        <p>RSI saw Count {result.paperRsi.count.signedCount??'Unavailable'} · {result.paperRsi.count.cutoff}</p>
        {Object.entries(result.paperRsi.indicators||{}).map(([name,indicator])=><p key={name}>{name} · {indicator.value.toFixed(2)}</p>)}
        {result.paperRsi.count.forecastIds.map(id=><p key={id}>Forecast <code>{id}</code></p>)}
      </>:<p>{result.paperRsi.status==='no_open_position'?'No open paper position for this symbol.':'Paper position evaluation is unavailable.'}</p>}
    </details>}
    {result.votes.map(row=><details key={row.component}>
      <summary>{row.component} · {row.family} · {row.vote===1?'Buy':row.vote===-1?'Sell':row.vote===0?'Neutral':'No vote'}
        {!row.admitted?' · excluded':''}</summary>
      <p>{row.reason || 'Admitted'} · {row.qualification?.status || 'No matching qualification'}{row.mode?` · ${row.mode}`:''}</p>
      {row.qualification?.workbenchRunId&&<p>Qualification <code>{row.qualification.workbenchRunId}</code> ·
        {' '}{row.qualification.coverage??0} matched cases · score {row.qualification.score?.toFixed(3)??'—'} ·
        {' '}benchmark {row.qualification.baselineScore?.toFixed(3)??'—'}</p>}
      {row.forecastId&&<p>Forecast <code>{row.forecastId}</code></p>}
      {row.native&&<pre>{JSON.stringify(row.native,null,2)}</pre>}
    </details>)}</>;
}
