/**
 * Entity: Trading
 * Relationship: Displays the Project's saved strategy rankings and Quant study results for a ticker in Quant and Trader.
 */
import { useEffect, useState } from 'react';
import { studyTitle } from './useNativeTrials';
import { applicationFetch } from '../../lib/applicationApi';
import type { SavedReplaySelection } from './QuantBacktests';

type Scope={projectId:string;deckId:string;cardId:string};
type BotDetail={simulation:{id:string;realized:number;unrealized:number;fees:number};months:{month:string;pnl:number;equity:number}[];
  fills:{session:string;side:string;price:number;quantity:number;fee:number}[]};
type Bot={id:string;bot:string;mode:string;pnl:number;drawdown:number;trades:number;pyramid_fills:number;original:{pnl:number}|null};
export type SavedStudyChoice={id:string;definition:{name:string;first:string;last:string;bot:string;ticker:string;
  objectives:Record<string,string>;limits:Record<string,[number|null,number|null]>}};
type Study=SavedStudyChoice & {status:string;
  candidates?:{id:string;status:string;phase?:string;family?:string;reason?:string;metrics?:{pnl:number;net_return:number;drawdown:number;pyramid_fills:number}}[]};
type Evidence={ticker:string;markets:string[];modes:string[];period:string[];simulations:number;startingCapital:number|null;
  ranking:Bot[];studies:Study[];replay:SavedReplaySelection|null};
const usd=new Intl.NumberFormat('en-US',{style:'currency',currency:'USD',maximumFractionDigits:2});
const percent=new Intl.NumberFormat('en-US',{style:'percent',maximumFractionDigits:2});
const botName=(id:string)=>id.split('/')[0].replace('channel_20_10','Turtle').replaceAll('_',' ');

export async function readTickerResults(scope:Scope,ticker:string,mode:string,signal:AbortSignal,previewOnly=false):Promise<Evidence>{
  const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({...scope,action:'ticker_results',ticker,mode,previewOnly})});
  const value=await response.json();
  if(!response.ok)throw new Error(value.error||'Could not load saved ticker results.');
  return value;
}

export function SavedBotResults({scope,symbol,onMarket,onStudy}:{scope:Scope;symbol:string;
  onMarket?:(ticker:string,replay:SavedReplaySelection|null)=>void;onStudy?:(study:SavedStudyChoice)=>void}){
  const [ticker,setTicker]=useState(symbol);
  const [mode,setMode]=useState('');
  const [error,setError]=useState('');
  const [data,setData]=useState<Evidence>();
  const [loading,setLoading]=useState(true);
  const [chosen,setChosen]=useState('');
  const [detail,setDetail]=useState<BotDetail>();
  const [detailError,setDetailError]=useState('');
  const [refresh,setRefresh]=useState(0);
  const {projectId,deckId,cardId}=scope;
  useEffect(()=>{
    const controller=new AbortController();setError('');setLoading(true);
    readTickerResults({projectId,deckId,cardId},ticker,mode,controller.signal).then(v=>{
      if(!controller.signal.aborted)setData(v);
    }).catch(e=>{if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Study unavailable.');})
      .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    return ()=>controller.abort();
  },[projectId,deckId,cardId,ticker,mode,refresh]);
  const market=data?.ticker;
  useEffect(()=>{
    setDetail(undefined);setDetailError('');
    if(!chosen||!market)return;
    const ctrl=new AbortController();
    applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',signal:ctrl.signal,
      headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'ticker_results',projectId,deckId,cardId,ticker:market,resultId:chosen})})
      .then(async r=>{const value=await r.json();if(!r.ok)throw new Error(value.error||'Saved receipt unavailable.');
        if(!ctrl.signal.aborted)setDetail(value);})
      .catch(e=>{if(!ctrl.signal.aborted)setDetailError(e.message);});
    return ()=>ctrl.abort();
  },[projectId,deckId,cardId,chosen,market]);
  const top=data?.ranking.filter(row=>row.pnl>0&&(row.original?.pnl??row.pnl)>0).slice(0,10)??[];
  const extent=Math.max(1,...top.flatMap(r=>[Math.abs(r.pnl),Math.abs(r.original?.pnl??0)]));
  const selected=data?.ranking.find(r=>r.id===chosen);
  return <section aria-label="Saved bot performance" className="quant-backtests quant-optimization">
    <div className="lab-heading"><h2>Bot performance</h2><button onClick={()=>setRefresh(n=>n+1)}>Refresh saved work</button></div>
    {error&&<p role="alert">{error}</p>}
    {loading&&<p role="status">{data?'Refreshing Project results…':'Reading Project results…'}</p>}
    {data&&<>
      <div className="forecast-topbar quant-backtests-toolbar"><label>Study ticker <select value={data.ticker} onChange={e=>{setTicker(e.target.value);setData(undefined);setChosen('');}}>
        {[...new Set([data.ticker,...data.markets])].map(s=><option key={s}>{s}</option>)}</select></label>
        <label>Configuration <select value={mode} onChange={e=>{setMode(e.target.value);setData(undefined);setChosen('');}}><option value="">Highest net P&L per bot</option>
          {data.modes.map(s=><option key={s} value={s}>{s.replaceAll('_',' ')}</option>)}</select></label>
        {onMarket&&<button onClick={()=>onMarket(data.ticker,data.replay)}>Review {data.ticker} market</button>}
      </div>
      <p>{data.period.join(' – ')} · {data.simulations.toLocaleString()} annual simulations{data.startingCapital!=null&&' · '+usd.format(data.startingCapital)+' per simulated account'}</p>
      {!!top.length&&<figure><svg viewBox={'0 0 710 '+(top.length*32+30)} aria-label="Top bots by historical net profit" role="img">
        <line x1="400" x2="400" y1="4" y2={top.length*32}/>
        {top.map((row,i)=><g key={row.id} onClick={()=>setChosen(row.id)} style={{cursor:'pointer'}}>
          <title>{botName(row.bot)} · {row.mode} · {usd.format(row.pnl)}</title>
          <text x="4" y={i*32+17}>{botName(row.bot)}</text>
          <rect x={400+Math.min(0,row.pnl/extent*190)} y={i*32+5} width={Math.max(1,Math.abs(row.pnl)/extent*190)} height="10" fill="#75d6cc"/>
          {row.original&&<rect x={400+Math.min(0,row.original.pnl/extent*190)} y={i*32+17} width={Math.max(1,Math.abs(row.original.pnl)/extent*190)} height="4" fill="#879da2"/>}
          <text x="702" textAnchor="end" y={i*32+18}>{usd.format(row.pnl)}</text>
        </g>)}</svg><figcaption>Net P&amp;L after costs. Teal shows the selected configuration and gray shows the original bot.</figcaption></figure>}
      {!top.length&&<p>{data.ranking.length?'No profitable originals in this view.':`No annual simulation for ${data.ticker} in this Project.`}</p>}
      {selected&&<p>{botName(selected.bot)} · {selected.mode.replaceAll('_',' ')} · {percent.format(selected.drawdown)} drawdown · {selected.pyramid_fills} pyramid fills</p>}
      {selected&&detailError&&<p role="alert">{detailError}</p>}
      {selected&&detail?.simulation.id===selected.id&&<section aria-label="Saved bot receipt">
        <p>Realized {usd.format(detail.simulation.realized)} · Open {usd.format(detail.simulation.unrealized)} · Fees {usd.format(detail.simulation.fees)}</p>
        <details><summary>Monthly equity ({detail.months.length})</summary>{detail.months.map(m=><p key={m.month}>{m.month} · {usd.format(m.equity)} equity · {usd.format(m.pnl)} net</p>)}</details>
        <details><summary>Simulated fills ({detail.fills.length})</summary>{detail.fills.map((f,i)=><p key={i}>{f.session} · {f.side} {f.quantity} @ {usd.format(f.price)} · Fee {usd.format(f.fee)}</p>)}</details>
      </section>}
      <details><summary>All strategies ({data.ranking.length})</summary><div className="options-table-wrap"><table className="options-table">
        <thead><tr><th>Strategy</th><th>Configuration</th><th>Net P&amp;L</th><th>Original P&amp;L</th><th>Drawdown</th><th>Closed trades</th></tr></thead>
        <tbody>{data.ranking.map(r=><tr key={r.id}><td><button onClick={()=>setChosen(r.id)}>{botName(r.bot)}</button></td>
          <td>{r.mode.replaceAll('_',' ')}</td><td>{usd.format(r.pnl)}</td><td>{r.original?usd.format(r.original.pnl):'—'}</td><td>{percent.format(r.drawdown)}</td><td>{r.trades}</td></tr>)}</tbody></table></div></details>
      <h3>Saved Quant studies · {data.ticker}</h3>
      {data.studies.length===0&&<p>No bounded study has been saved for this ticker.</p>}
      {data.studies.map(s=><details key={s.id}><summary>{studyTitle(s.definition.name)} · {s.status}</summary>
        <p>{s.definition.first} – {s.definition.last} · {botName(s.definition.bot)}</p>
        {s.candidates?.map(c=><p key={c.id}>{c.phase&&c.phase+' · '}{c.family&&c.family.replaceAll('_',' ')+' · '}Candidate {c.id.slice(0,8)} · {c.status} · {c.metrics?
          usd.format(c.metrics.pnl)+' net · '+percent.format(c.metrics.net_return)+' return · '+percent.format(c.metrics.drawdown)+' drawdown · '+c.metrics.pyramid_fills+' pyramid fills':c.reason}</p>)}
        {onStudy&&<button onClick={()=>onStudy(s)}>Inspect study in Optimization</button>}</details>)}
    </>}
  </section>;
}
