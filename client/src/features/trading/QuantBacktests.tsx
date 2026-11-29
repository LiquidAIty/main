/**
 * Entity: Trading
 * Relationship: Shows Quant's saved backtests and the attached study with their recorded outcomes and fills.
 */
import { useEffect, useState, type ReactNode } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import type { TradingState } from './tradingState';

type Equity = TradingState['portfolio']['equityCurve'];
type Fill = {id:number;session:string;side:string;quantity:number;price:number;tradeCost?:number|null;
  countExit?:{count:number|null;threshold:number|null;status?:string|null}};
type CountStep = {session:string;count?:number|null;sizingCount?:number|null;exitThreshold?:number|null;pyramidThreshold?:number|null;action?:string|null};
type Evidence = {equity:Equity;fills:Fill[];countHistory:CountStep[];realized?:number|null;open?:number|null;
  entryImpact?:number|null;lossAvoided?:number|null;missedGain?:number|null;pyramidRealized?:number|null;pyramidOpen?:number|null;
  exitBenefit?:number|null;drawdownImprovement?:number|null;improvedExits?:number;worsenedExits?:number;
  unmatchedExits?:number;reentryCount?:number;reentryFees?:number|null};
type Run = {id:string;title:string;status:string;createdAt?:string;start?:string;end?:string;endExclusive?:string};
type Row = {id:string;instrument:string;bot:string;mode:string;status:string;reason?:string;
  pnl?:number|null;returnRate?:number|null;drawdown?:number|null;costs?:number|null;exposure?:number|null;details?:Evidence};
type BacktestsResponse = {runs:Run[];selected:(Run & {rows:Row[]})|null};

const usd = new Intl.NumberFormat(undefined,{style:'currency',currency:'USD'});
const pct = new Intl.NumberFormat(undefined,{style:'percent',maximumFractionDigits:2});
const count = new Intl.NumberFormat(undefined,{maximumFractionDigits:3});
const show = (value:number|null|undefined, format: Intl.NumberFormat) => value==null?'—':format.format(value);
const botName = (name:string) => name==='channel_20_10'?'Turtle':name.replaceAll('_',' ');
const statusName:Record<string,string>={completed:'Completed',running:'Running',pending:'Pending',failed:'Failed',partial:'Partial'};

export function QuantBacktests({projectId,deckId,cardId,renderEquity}: {
  projectId:string;deckId:string;cardId:string;renderEquity:(points:Equity)=>ReactNode;
}) {
  const [runId,setRunId]=useState('');
  const [instrument,setInstrument]=useState('');
  const [bot,setBot]=useState('');
  const [rowId,setRowId]=useState('');
  const [refresh,setRefresh]=useState(0);
  const [data,setData]=useState<BacktestsResponse>();
  const [error,setError]=useState('');
  const [loading,setLoading]=useState(true);

  useEffect(()=>{
    const controller=new AbortController();
    const params=new URLSearchParams({projectId,deckId,cardId});
    if(runId)params.set('runId',runId);
    setLoading(true);
    setError('');
    (async()=>{
      try {
        const response=await applicationFetch('/api/trading/forecast/backtests?'+params,{credentials:'include',signal:controller.signal});
        const value=await response.json();
        if(!response.ok)throw new Error(value.error||'Could not load saved backtests.');
        if(!controller.signal.aborted)setData(value as BacktestsResponse);
      } catch(cause){
        if(!controller.signal.aborted)setError(cause instanceof Error?cause.message:'Could not load saved backtests.');
      } finally {
        if(!controller.signal.aborted)setLoading(false);
      }
    })();
    return ()=>controller.abort();
  },[projectId,deckId,cardId,runId,refresh]);

  const run=data?.selected;
  const rows=run?.rows??[];
  const availableMarkets=[...new Set(rows.map(row=>row.instrument))];
  const availableBots=[...new Set(rows.map(row=>row.bot))];
  const displayed=rows.filter(row=>(!instrument||row.instrument===instrument)&&(!bot||row.bot===bot));
  const selected=displayed.find(row=>row.id===rowId);
  const details=selected?.details;
  const showExitFills=details?.fills.some(fill=>!!fill.countExit);
  const completed=rows.filter(row=>row.status==='completed').length;
  const comparisons=run?.id==='active-study' ? rows.filter(row=>!row.id.endsWith('/base')) : null;
  const completedComparisons=comparisons?.filter(row=>row.status==='completed').length ?? 0;
  const completedBaselines=completed-completedComparisons;

  return <section className="quant-backtests" aria-label="Quant Backtests">
    <div className="forecast-topbar quant-backtests-toolbar">
      {!!data?.runs.length&&<label>Saved backtest <select value={runId||run?.id||''}
        onChange={e=>{setRunId(e.target.value);setInstrument('');setBot('');setRowId('');}}>
        {data.runs.map(item=><option value={item.id} key={item.id}>{item.title}{item.createdAt?' · '+item.createdAt.slice(0,10):''}</option>)}
      </select></label>}
      {availableMarkets.length>1&&<label>Instrument <select value={instrument} onChange={e=>{setInstrument(e.target.value);setRowId('');}}>
        <option value="">All instruments</option>{availableMarkets.map(item=><option key={item}>{item}</option>)}
      </select></label>}
      {availableBots.length>1&&<label>Strategy <select value={bot} onChange={e=>{setBot(e.target.value);setRowId('');}}>
        <option value="">All strategies</option>{availableBots.map(item=><option key={item} value={item}>{botName(item)}</option>)}
      </select></label>}
      <button type="button" onClick={()=>setRefresh(n=>n+1)} disabled={loading}>Refresh</button>
    </div>
    {error&&<p className="forecast-error" role="alert">{error}</p>}
    {loading&&!run&&<p role="status">Reading saved backtests…</p>}
    {!loading&&!error&&!run&&<p>No backtests have been saved by this Quant Card.</p>}
    {run&&<>
      <p className="quant-backtests-status" role="status">{comparisons
        ? `${completedComparisons} of ${comparisons.length} Count comparisons saved · ${completedBaselines} baseline${completedBaselines===1?'':'s'} saved`
        : `${statusName[run.status]??run.status} · ${completed} of ${rows.length} simulations saved`}
        {run.start&&run.end&&` · ${run.start} to ${run.end}`}
        {run.start&&run.endExclusive&&` · ${run.start} to ${run.endExclusive} (end exclusive)`}</p>
      <div className="options-table-wrap"><table className="options-table">
        <thead><tr>{['Instrument','Strategy','Mode','Status','P&L','Return','Drawdown','Costs','Exposure'].map(label=>
          <th scope="col" key={label}>{label}</th>)}</tr></thead>
        <tbody>{displayed.map(row=><tr key={row.id} data-selected={row.id===rowId}>
          <th scope="row">{row.instrument}</th><td>{botName(row.bot)}</td>
          <td>{row.details?<button type="button" onClick={()=>setRowId(row.id)} aria-pressed={row.id===rowId}>{row.mode}</button>:row.mode}</td>
          <td title={row.reason}>{statusName[row.status]??row.status}</td>
          <td>{show(row.pnl,usd)}</td><td>{show(row.returnRate,pct)}</td><td>{show(row.drawdown,pct)}</td>
          <td>{show(row.costs,usd)}</td><td>{show(row.exposure,usd)}</td>
        </tr>)}</tbody>
      </table></div>
    </>}
    {selected&&details&&<section className="quant-backtest-evidence" aria-label="Selected result evidence">
      <h3>{selected.instrument} · {botName(selected.bot)} · {selected.mode}</h3>
      {!!details.equity.length&&renderEquity(details.equity)}
      <dl className="quant-backtest-metrics">
        {([
          ['Realized P&L',details.realized],['Open P&L',details.open],['Entry sizing impact',details.entryImpact],
          ['Losses avoided',details.lossAvoided],['Gains missed on exits',details.missedGain],
          ['Net exit benefit',details.exitBenefit],['Re-entry fees',details.reentryFees],
          ['Realized pyramid P&L',details.pyramidRealized],['Open pyramid P&L',details.pyramidOpen],
        ] as const).filter(([,value])=>value!=null).map(([label,value])=><div key={label}><dt>{label}</dt><dd>{show(value,usd)}</dd></div>)}
        {details.drawdownImprovement!=null&&<div><dt>Drawdown improvement</dt><dd>{show(details.drawdownImprovement,pct)}</dd></div>}
        {details.improvedExits!=null&&<div><dt>Matched Count exits</dt><dd>{details.improvedExits} improved · {details.worsenedExits} worsened</dd></div>}
        {!!details.unmatchedExits&&<div><dt>Unmatched Count exits</dt><dd>{details.unmatchedExits}</dd></div>}
        {details.reentryCount!=null&&<div><dt>Re-entries after Count exits</dt><dd>{details.reentryCount}</dd></div>}
      </dl>
      <h4>Simulated fills</h4>
      {details.fills.length?<div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Session</th><th>Side</th><th>Shares</th><th>Price</th><th>Cost</th>
          {showExitFills&&<><th>Exit Count</th><th>Threshold</th></>}</tr></thead>
        <tbody>{details.fills.map(fill=><tr key={fill.id}><td>{fill.session}</td><td>{fill.side}</td>
          <td>{fill.quantity}</td><td>{show(fill.price,usd)}</td><td>{show(fill.tradeCost,usd)}</td>
          {showExitFills&&<><td>{show(fill.countExit?.count,count)}</td><td>{show(fill.countExit?.threshold,count)}</td></>}</tr>)}</tbody>
      </table></div>:<p>No fills were recorded for this simulation.</p>}
      {!!details.countHistory.length&&<>
        <h4>Count and adaptive thresholds</h4>
        <div className="options-table-wrap"><table className="options-table">
          <thead><tr><th>Session</th><th>Position Count</th><th>Sizing Count</th><th>Exit threshold</th><th>Pyramid threshold</th><th>Action</th></tr></thead>
          <tbody>{details.countHistory.map(step=><tr key={step.session}>
            <td>{step.session}</td><td>{show(step.count,count)}</td><td>{show(step.sizingCount,count)}</td>
            <td>{show(step.exitThreshold,count)}</td><td>{show(step.pyramidThreshold,count)}</td><td>{step.action??'—'}</td>
          </tr>)}</tbody>
        </table></div>
      </>}
    </section>}
  </section>;
}
