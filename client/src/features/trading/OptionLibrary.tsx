/**
 * Entity: Trading
 * Relationship: Pairs calls and puts by listed strike and offers named strategies with their calculated payoff profiles.
 */
import {useState, type ReactNode} from 'react';
import type { Contract, Strategy } from './OptionsWorkbench';

const groups=['Mean reversion','Portfolio','Range','Bullish','Bearish','Neutral','Volatility','Custom'];
function group(s:Strategy){
  if(s.id.startsWith('count-')||s.id==='blended-condor')return 'Range';
  if(['put-credit','long-call'].includes(s.id))return 'Bullish';
  if(['call-credit','long-put'].includes(s.id))return 'Bearish';
  if(s.family==='Stock and income')return 'Portfolio';
  if(['reverse-fly','reverse-condor','calendar','diagonal'].includes(s.id)||s.family==='Time and volatility')return 'Volatility';
  return groups.includes(s.family)?s.family:'Neutral';
}
function Diagram({series}:{series:number[][]}){
  const xs=series.map(p=>p[0]);
  const inner=xs.slice(1,-1),gap=Math.max(.01,(Math.max(...inner)-Math.min(...inner))*.36,Math.max(...inner)*.009);
  const left=Math.max(xs[0],Math.min(...inner)-gap),right=Math.min(xs.at(-1)!,Math.max(...inner)+gap);
  const cells=series.map(([p,v],i)=>{
    const price=Math.max(left,Math.min(right,p));
    const q=series[p<left?i+1:i-1];
    return [price,price===p||!q?v:v+(price-p)*(q[1]-v)/(q[0]-p)];
  });
  const low=Math.min(0,...cells.map(v=>v[1])),high=Math.max(0,...cells.map(v=>v[1]));
  const y=(v:number)=>28-24*(v-low)/Math.max(high-low,.001);
  const x=(v:number)=>3+60*(v-left)/Math.max(.001,right-left);
  return <svg viewBox="0 0 66 32" aria-hidden="true"><path d={'M0 '+y(0)+'H66'} stroke="#425963" strokeDasharray="2 2"/>
    {cells.slice(1).map(([p,b],i)=><line key={i} x1={x(cells[i][0])} y1={y(cells[i][1])} x2={x(p)} y2={y(b)}
      stroke={b+cells[i][1]>=0?'#58ddba':'#fc848c'} strokeWidth="2" strokeLinecap="round"/>)}</svg>;
}
export function StrategyLibrary({items,selected,choose}:{items:Strategy[];selected:string;choose:(s:Strategy)=>void}){
  const [search,find]=useState('');
  const matches=items.filter(s=>(s.label+' '+group(s)).toLowerCase().includes(search.trim().toLowerCase()));
  return <div className="studio-library">
    <input type="search" aria-label="Search strategies" placeholder="Find a strategy" value={search} onChange={e=>find(e.target.value)}/>
    {groups.map(name=>{
      const rows=matches.filter(s=>group(s)===name&&s.legs.length);
      return !!rows.length&&<section key={name}><h4>{name}</h4>
        {rows.map(s=><button key={s.id} type="button" aria-pressed={s.id===selected} onClick={()=>choose(s)}>
          {!!s.diagram?.length&&<Diagram series={s.diagram}/>}<span>{s.label}</span></button>)}</section>})}
    <details open={!!search}><summary>Unavailable</summary>
      {matches.filter(s=>!s.legs.length).map(s=><p key={s.id}><b>{s.label}</b> · {s.reason??'No qualified strikes'}</p>)}
      <p>Goalposts and Metallicas · Original legs unresolved</p></details>
  </div>;
}
const fields={bid:'Bid',ask:'Ask',delta:'Δ',impliedVolatility:'IV',gamma:'Γ',theta:'Θ',vega:'Vega',bidSize:'Bid size',askSize:'Ask size',last:'Last',openInterest:'OI',optionVolume:'Vol'};
type Key=keyof typeof fields;
const quote=(c:Contract,k:Key)=>c[k]==null?'—':k==='impliedVolatility'?(c[k]!*100).toFixed(1)+'%':
  ['openInterest','optionVolume','bidSize','askSize'].includes(k)?c[k]:c[k]!.toFixed(['bid','ask','last'].includes(k)?2:3);
export function ContractGrid({rows,chosen,pick,spot,leading,meta}:{rows:Contract[];chosen:(string|undefined)[];pick:(c:Contract,side:'buy'|'sell',append:boolean)=>void;spot?:number;leading?:ReactNode;meta?:ReactNode}){
  const [visible,set]=useState<Key[]>(['bid','ask','delta','impliedVolatility']);
  const [append,add]=useState(false);
  const [interest,sort]=useState(false);
  const strikes=Array.from(new Set(rows.map(r=>r.strike)));
  const at=(p:number,right:'call'|'put')=>rows.find(r=>r.right===right&&r.strike===p);
  const oi=(p:number)=>rows.filter(r=>r.strike===p).reduce((n,r)=>n+(r.openInterest??0),0);
  strikes.sort((a,b)=>interest?oi(b)-oi(a)||a-b:a-b);
  const near=spot?strikes.reduce((a,k)=>Math.abs(k-spot)<Math.abs(a-spot)?k:a,Infinity):undefined;
  const cells=(r?:Contract)=>visible.map(k=>{
    const action=k==='bid'?'sell':k==='ask'?'buy':undefined;
    const content=r?quote(r,k):'—';
    return <td key={k} data-chosen={!!r&&chosen.includes(r.contract)} title={r?r.contract+' · '+(r.latestQuoteAt??'Quote unavailable'):undefined}>
      {r&&action?<button disabled={r[k]==null} aria-label={action+' '+r.contract}
        onClick={()=>pick(r,action,append)}>{content}</button>:content}</td>;
  });
  const labels=visible.map(k=><th key={k}>{k==='bid'?'Sell':k==='ask'?'Buy':fields[k]}</th>);
  return <div className="studio-chain">
    <div className="studio-tools studio-sheetbar">{leading}<button aria-pressed={!append} title="Replace selected leg" onClick={()=>add(false)}>Replace</button>
      <button aria-pressed={append} title="Add a leg" onClick={()=>add(true)}>Add</button>
      <button aria-pressed={interest} title="Sort by open interest" onClick={()=>sort(!interest)}>Sort</button>
      <details><summary>Columns</summary>{(Object.keys(fields) as Key[]).map(k=><label key={k}>
        <input type="checkbox" disabled={k==='ask'||k==='bid'} checked={visible.includes(k)} onChange={()=>set(visible.includes(k)?visible.filter(v=>v!==k):[...visible,k])}/>{fields[k]}</label>)}</details>{meta&&<><div className="studio-spacer"/>{meta}</>}
    </div>
    <table aria-label="Listed contracts"><thead><tr><th colSpan={visible.length}>Calls</th><th></th><th colSpan={visible.length}>Puts</th></tr>
      <tr>{labels}<th>Strike</th>{labels}</tr></thead>
      <tbody>{strikes.map(k=><tr key={k} data-atm={k===near}>{cells(at(k,'call'))}<th>{k}</th>{cells(at(k,'put'))}</tr>)}</tbody></table>
  </div>;
}
