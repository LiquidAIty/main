/**
 * Entity: Trading
 * Relationship: Lets Quant explore saved parametric simulations, compare objectives and inspect individual solutions.
 */
import { useEffect, useState } from 'react';
import { applicationFetch } from '../../lib/applicationApi';
import { QuantStudyControls } from './QuantStudyControls';
import type { SavedStudyChoice } from './SavedBotResults';
import './quantOptimization.css';

type Point = { id:string; bot:string; mode:string } & Record<string,string|number|null>;
type Design = {ticker:string; bot:string; parameters:Record<string,string[]>; objectives:Record<string,string>;
  limits:Record<string,[number|null,number|null]>};
type Detail = {simulation:Point; configuration:Record<string,string>; strategy:{engine:string;settings:unknown};
  statistics?:{sr_annual:number|null;dsr_all:number|null;trials:number;valid_trials:number;reason?:string}|null;
  neighborhood?:{trainingNeighbors:number;medianTrainingPnl:number|null;worstTrainingDrawdown:number|null};
  baseline:{id:string;pnl:number;drawdown:number;exposure:number}|null;validation:string;referenceModels:Record<string,string[]>;
  months:{month:string;pnl:number;equity:number}[];
  fills:{order_id:string;session:string;side:string;quantity:number;price:number;fee:number}[]};
type Results = {period:string[]; markets:string[]; bots:string[]; parameters:string[]; metrics:Record<string,string>;
  search?:{phase?:string;currentGeneration?:number;seconds?:number};studyStatus?:string;expected?:number;settled?:number;reused?:number;failures?:string[];failure?:string;
  configurations:Record<string,Record<string,string>>;rows:Point[];frontier:string[];detail:Detail|null;
  generations:{train_end:string;generation:number;evaluated:number;pareto:number;bestPnl:number;frontierChanged?:boolean;population?:string[]}[]};
const initial:Design = {ticker:'',bot:'',parameters:{},objectives:{pnl:'max',drawdown:'min',peak_commitment:'min'},limits:{}};
const names:Record<string,string>={entry:'Entry',pyramid:'Pyramiding',exit:'Exit',volatilityPyramid:'Volatility sizing',kronos:'Kronos'};
const pct = new Intl.NumberFormat(undefined,{style:'percent',maximumFractionDigits:2});
const num = new Intl.NumberFormat(undefined,{maximumFractionDigits:2});
function format(key:string,val:unknown) {
  if(typeof val !== 'number') return '—';
  return (['drawdown','capital_return','net_return','commitment_return'].includes(key)?pct:num).format(val);
}
function readSaved(key:string):Record<string,Design> {
  try { return JSON.parse(localStorage.getItem(key) || '{}') ?? {}; } catch { return {}; }
}
function exportSolution(data:unknown) {
  const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
  const link=document.createElement('a'); link.href=url; link.download='quant-solution.json'; link.click();
  window.setTimeout(()=>URL.revokeObjectURL(url),1000);
}

export function QuantOptimization({projectId,deckId,cardId,initialStudy}:{projectId:string;deckId:string;cardId:string;initialStudy?:SavedStudyChoice}) {
  const storage=JSON.stringify(['quant-designs',projectId,deckId,cardId]);
  const [saved,setSaved]=useState(()=>readSaved(storage));
  const [name,setName]=useState('');
  const [design,setDesign]=useState<Design>(()=>initialStudy?{ticker:initialStudy.definition.ticker,bot:initialStudy.definition.bot+'/long',
    parameters:{},objectives:initialStudy.definition.objectives,limits:initialStudy.definition.limits}:initial);
  const [solution,select]=useState('');
  const [studyId,setStudyId]=useState(initialStudy?.id??'');
  const [cohort,setCohort]=useState<"training"|"validation"|null>(null);
  const [savedSolution,setSavedSolution]=useState('');
  const [result,setResult]=useState<Results>();
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(true);
  const [refresh,setRefresh]=useState(0);
  const [dimensions,setAxes]=useState(['drawdown','pnl','capital_return','exposure']);
  const [colorBy,setColorBy]=useState('mode');
  const [view,setView]=useState('Bubble chart');
  const [onlyFront,setOnlyFront]=useState(false);
  const [histogram,setHistogram]=useState('pyramid');
  const axes=dimensions.map((key,i)=>view==='Bubble chart'&&i===2&&colorBy!=='mode'&&colorBy!=='bot'?colorBy:key);
  const change=(delta:Partial<Design>)=>{select('');setDesign({...design,...delta});};
  useEffect(()=>{
    const controller=new AbortController(); setBusy(true);setError('');
    (async()=>{
      try {
        const response=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
          headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,...design,cohort,solution,studyId:studyId||null}),signal:controller.signal});
        const payload=await response.json();
        if(!response.ok)throw new Error(payload.error||'Could not read the optimization study.');
        if(!controller.signal.aborted)setResult(payload);
      }catch(e){if(!controller.signal.aborted)setError(e instanceof Error?e.message:'Study unavailable.');}
      finally{if(!controller.signal.aborted)setBusy(false);}
    })();
    return ()=>controller.abort();
  },[projectId,deckId,cardId,design,solution,refresh,studyId,cohort]);
  useEffect(()=>{
    if(!studyId||!['running','stopping'].includes(result?.studyStatus??'')||busy||error)return;
    const timer=window.setTimeout(()=>setRefresh(v=>v+1),4000);
    return ()=>window.clearTimeout(timer);
  },[studyId,result,busy,error]);
  const front=new Set(result?.frontier);
  const rows=error||busy?[]:result?.rows.filter(row=>!onlyFront||front.has(row.id))??[];
  const domains=axes.map(axis=>{
    const values=rows.map(row=>row[axis]).filter((v):v is number=>typeof v==='number');
    return values.length?[Math.min(...values),Math.max(...values)]:[0,0];
  });
  function scale(row:Point,index:number){
    const v=row[axes[index]], [lo,hi]=domains[index];
    if(typeof v!=='number')return null;
    return hi===lo?0.5:(v-lo)/(hi-lo);
  }
  const histogramCounts=new Map<string,number>();
  for(const row of rows){
    const value=String(result?.configurations[row.mode]?.[histogram]??'unspecified');
    histogramCounts.set(value,(histogramCounts.get(value)??0)+1);
  }
  const largestBin=Math.max(1,...histogramCounts.values());
  const categories=[...new Set(rows.map(row=>String(row[colorBy])))].sort();
  const categoryColor=(value:string)=>'hsl('+Math.round((categories.indexOf(value)*137.508)%360)+' 70% 58%)';
  const tableRows=rows.filter(row=>row.id===solution||front.has(row.id));
  function toggleParameter(key:string,value:string) {
    const selected=design.parameters[key]??[];
    change({parameters:{...design.parameters,[key]:selected.includes(value)?selected.filter(v=>v!==value):[...selected,value]}});
  }
  return <section className="quant-backtests quant-optimization" aria-label="Quant optimization laboratory">
    <header className="lab-heading"><h2>Optimization</h2><button onClick={()=>setRefresh(n=>n+1)} disabled={busy}>Refresh results</button></header>
    {error&&<p role="alert">{error}</p>}
    {busy&&<p role="status">Reading evaluated solutions…</p>}
    {result&&<>
      <div className="forecast-topbar quant-backtests-toolbar">
        <label>Market <select value={design.ticker||result.markets[0]} onChange={e=>change({ticker:e.target.value})}>
          {result.markets.map(s=><option key={s}>{s}</option>)}</select></label>
        <label>Strategy <select value={design.bot} onChange={e=>change({bot:e.target.value})}><option value="">All strategies</option>
          {result.bots.map(s=><option key={s} value={s}>{s.replace('/long','').replaceAll('_',' ')}</option>)}</select></label>
        <span>{studyId?'Project study':'Saved annual simulations'} · {result.period.join(' – ')} · Daily</span>
      </div>
      {result.studyStatus&&<p role="status">{result.studyStatus} · {result.settled}/{result.expected} settled · {result.reused} reused
        {result.search?.phase&&' · '+result.search.phase}{result.search?.currentGeneration&&' · generation '+result.search.currentGeneration}{result.search?.seconds!=null&&' · '+Math.round(result.search.seconds)+' seconds'}{result.failure&&' · '+result.failure}{result.failures?.map((msg,i)=><span key={i}> · {msg}</span>)}</p>}
      <details><summary>Design space and constraints</summary>
        <p>Choose alternatives within each parameter. An empty selection includes all its evaluated alternatives.</p>
        <div className="lab-parameters">{result.parameters.map(key=><fieldset key={key}><legend>{names[key]||key}</legend>
          {[...new Set(Object.values(result.configurations).map(c=>String(c[key]??'unspecified')))].map(v=><label key={v}>
            <input type="checkbox" checked={design.parameters[key]?.includes(v)??false} onChange={()=>toggleParameter(key,v)}/>{v.replaceAll('_',' ')}</label>)}</fieldset>)}</div>
        <div className="options-table-wrap"><table className="options-table"><thead><tr><th>Metric</th><th>Objective</th><th>Minimum</th><th>Maximum</th></tr></thead>
          <tbody>{Object.entries(result.metrics).map(([key,label])=><tr key={key}><th>{label}</th><td><select aria-label={label+' objective'}
            value={design.objectives[key]??''} onChange={e=>{const objectives={...design.objectives};if(e.target.value)objectives[key]=e.target.value;else delete objectives[key];change({objectives});}}>
            <option value="" disabled={!!design.objectives[key]&&Object.keys(design.objectives).length===1}>Display only</option>
            {['max','min'].map(s=><option key={s} value={s}>{s==='max'?'Maximize':'Minimize'}</option>)}</select></td>
            {[0,1].map(i=><td key={i}><input type="number" step="any" aria-label={label+(i?' maximum':' minimum')}
              value={design.limits[key]?.[i]??''} onChange={e=>{const bounds:[number|null,number|null]=[...(design.limits[key]??[null,null])];
                bounds[i]=e.target.value===''?null:Number(e.target.value);change({limits:{...design.limits,[key]:bounds}});}}/></td>)}</tr>)}</tbody></table></div>
        <small>Enter return and drawdown bounds as fractions (0.10 = 10%).</small>
        <div className="forecast-topbar quant-backtests-toolbar"><label>Design name <input value={name} onChange={e=>setName(e.target.value)}/></label>
          <button disabled={!name.trim()||busy} onClick={()=>{const next={...saved,[name.trim()]:design};try{localStorage.setItem(storage,JSON.stringify(next));setSaved(next);}catch{setError('This browser could not save the design.');}}}>Save in this browser</button>
          {Object.keys(saved).length>0&&<label>Reopen design <select value="" onChange={e=>{if(saved[e.target.value]){setName(e.target.value);setDesign(saved[e.target.value]);select('');}}}>
            <option value="">Choose saved design</option>{Object.keys(saved).map(k=><option key={k}>{k}</option>)}</select></label>}
        </div>
      </details>
      {studyId&&result.generations.length>0&&<div className="forecast-topbar"><button onClick={()=>{setCohort('training');select('');}}>Training population</button><button onClick={()=>{setCohort('validation');select('');}}>Frozen validation</button></div>}
      <div className="lab-heading"><strong>{busy?'Updating selection…':error?'Results unavailable':result.rows.length.toLocaleString()+' feasible solutions · '+front.size+' Pareto optimal'}</strong>
        <label><input type="checkbox" checked={onlyFront} onChange={e=>setOnlyFront(e.target.checked)}/> Pareto only</label></div>
      <div className="forecast-topbar quant-backtests-toolbar"><label>View <select value={view} onChange={e=>setView(e.target.value)}>
        {(studyId?['Bubble chart','Parallel coordinates',...(result.parameters.length?['Parameter histogram']:[]),...(result.generations.length?['Convergence']:[])]:['Bubble chart','Parallel coordinates','Parameter histogram','Convergence']).map(s=><option key={s}>{s}</option>)}</select></label>
        {(view==='Bubble chart'||view==='Parallel coordinates')&&axes.map((axis,i)=><label key={i}>{view==='Bubble chart'?['X','Y','Color','Area'][i]:'Axis '+(i+1)}
          <select value={view==='Bubble chart'&&i===2?colorBy:axis} onChange={e=>{
            if(view==='Bubble chart'&&i===2)setColorBy(e.target.value);
            else setAxes(dimensions.map((a,j)=>i===j?e.target.value:a));
          }}>
            {view==='Bubble chart'&&i===2&&<><option value="mode">Count policy</option><option value="bot">Base strategy</option></>}
            {Object.entries(result.metrics).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>)}</div>
      {view==='Parameter histogram'?<div><label>Parameter <select value={histogram} onChange={e=>setHistogram(e.target.value)}>
        {result.parameters.map(p=><option key={p} value={p}>{names[p]||p}</option>)}</select></label>
        {[...histogramCounts].map(([v,n])=><button className="lab-bin" key={v} onClick={()=>change({parameters:{...design.parameters,[histogram]:[v]}})}>
          {v} <meter min={0} max={largestBin} value={n}/> {n}</button>)}</div>
        :view==='Convergence'?<div>{result.generations.length?result.generations.map(g=><p key={g.train_end+g.generation}>
          {g.train_end} · Generation {g.generation} · {g.evaluated} evaluated · {g.population?.length??g.evaluated} in population · {g.pareto} on frontier
          {g.frontierChanged!=null&&(g.frontierChanged?' · Frontier changed':' · Same frontier')} · Best P&L ${format('pnl',g.bestPnl)}</p>):
          <p>No evolutionary generations have been published for this market.</p>}</div>
        :<figure><svg viewBox="0 0 720 270" aria-label={view+' of feasible simulations'}>
          {(view==='Bubble chart'?[0,1]:[0,1,2,3]).map(i=>view==='Bubble chart'?<g key={i}>
            <line x1="70" x2={i?70:650} y1="225" y2={i?20:225}/>
            <text x={i?5:70} y={i?22:250}>{format(axes[i],domains[i][i?1:0])}</text>
            <text x={i?5:625} y={i?223:250}>{format(axes[i],domains[i][i?0:1])}</text></g>:
            <g key={i}><line x1={75+i*185} x2={75+i*185} y1="20" y2="225"/>
              <text x={75+i*185} y="247" textAnchor="middle">{result.metrics[axes[i]]}</text></g>)}
          {rows.map(row=>{
            const categorical=view==='Bubble chart'&&(colorBy==='bot'||colorBy==='mode');
            const s=axes.map((_,i)=>i===2&&categorical?0:scale(row,i));if(s.some(v=>v===null))return null;
            const [x,y,c,a]=s as number[]; const title=row.id+' · '+result.metrics[axes[1]]+' '+format(axes[1],row[axes[1]]);
            const magnitude=Number(row[axes[3]]);
            const radius=domains[3][0]>=0&&domains[3][1]>0?Math.max(1,10*Math.sqrt(magnitude/domains[3][1])):Math.sqrt(1+99*a);
            return view==='Bubble chart'?<circle key={row.id} cx={70+580*x} cy={225-205*y} r={radius} fill={categorical?categoryColor(String(row[colorBy])):'hsl('+Math.round(215-175*c)+' 72% 54%)'}
              stroke={row.id===solution?'white':front.has(row.id)?'#ffe295':'none'} opacity={front.has(row.id)||row.id===solution?1:0.55} onClick={()=>select(row.id)}><title>{title}</title></circle>:
              <polyline key={row.id} points={s.map((v,i)=>(75+i*185)+','+(225-205*v!)).join(' ')} fill="none" stroke={row.id===solution?'white':front.has(row.id)?'#ffe295':'#62bdc7'}
                opacity={front.has(row.id)||row.id===solution?1:0.15} onClick={()=>select(row.id)}><title>{title}</title></polyline>;
          })}
        </svg><figcaption>Gold marks the frontier across all selected objectives.{view==='Bubble chart'&&
          (colorBy==='mode'||colorBy==='bot'?' Colors distinguish '+(colorBy==='mode'?'Count policies.':'strategies.'):' Color runs from blue (low) to amber (high).')}</figcaption></figure>}
      <label>Inspect solution <select value={solution} onChange={e=>select(e.target.value)}><option value="">Select a simulation</option>
        {rows.map(row=><option key={row.id} value={row.id}>{studyId?
          [row.bot,result.configurations[row.mode]?.authorization,result.configurations[row.mode]?.kronos,row.id.slice(0,8)].filter(Boolean).join(' · '):row.id}</option>)}</select></label>
      {!!tableRows.length&&<details><summary>Pareto solutions</summary><table className="options-table"><tbody>{tableRows.map(row=><tr key={row.id}>
        <td><button onClick={()=>select(row.id)}>{row.id}</button></td>{Object.keys(design.objectives).map(k=><td key={k}>{result.metrics[k]} {format(k,row[k])}</td>)}</tr>)}</tbody></table></details>}
      {result.detail&&result.detail.simulation.id===solution&&!busy&&<section><div className="lab-heading"><h3>{solution}</h3>
        {studyId&&<button onClick={async()=>{
          try{
            const r=await applicationFetch('/api/trading/forecast/optimization',{method:'POST',credentials:'include',
              headers:{'Content-Type':'application/json'},body:JSON.stringify({projectId,deckId,cardId,action:'save_solution',studyId,solution})});
            if(!r.ok)throw new Error((await r.json()).error||'Could not save configuration.');
            setSavedSolution(studyId+solution);
          }catch(e){setError(e instanceof Error?e.message:'Could not save configuration.');}
        }}>{savedSolution===studyId+solution?'Configuration saved':'Save bot configuration'}</button>}
        <button onClick={()=>exportSolution({design,period:result.period,...result.detail})}>Export solution</button></div>
        <p>{result.detail.validation}</p>
        {result.detail.statistics&&<p>Annualized Sharpe {format('sharpe',result.detail.statistics.sr_annual)} · Deflated Sharpe probability {format('net_return',result.detail.statistics.dsr_all)}
          {' · '}{result.detail.statistics.valid_trials} estimable of {result.detail.statistics.trials} trials {result.detail.statistics.reason}</p>}
        {result.detail.neighborhood&&<p>{result.detail.neighborhood.trainingNeighbors} measured single-parameter training neighbors
          {result.detail.neighborhood.trainingNeighbors>0&&' · Median training P&L $'+format('pnl',result.detail.neighborhood.medianTrainingPnl)+' · Worst drawdown '+format('drawdown',result.detail.neighborhood.worstTrainingDrawdown)}</p>}
        {result.detail.baseline&&<p>Original bot P&L ${format('pnl',result.detail.baseline.pnl)} · Difference ${format('pnl',Number(result.detail.simulation.pnl)-result.detail.baseline.pnl)}</p>}
        <details><summary>Original strategy settings and reference model roster</summary>
          <pre>{JSON.stringify({strategy:result.detail.strategy,referenceModels:result.detail.referenceModels},null,2)}</pre></details>
        <dl className="quant-backtest-metrics">{Object.entries(result.detail.configuration).map(([k,v])=><div key={k}><dt>{names[k]||k}</dt><dd>{v}</dd></div>)}
          {Object.keys(result.metrics).map(k=><div key={k}><dt>{result.metrics[k]}</dt><dd>{format(k,result.detail!.simulation[k])}</dd></div>)}</dl>
        <details><summary>Monthly equity</summary>{result.detail.months.map(m=><p key={m.month}>{m.month} · Equity ${num.format(m.equity)} · Net P&L ${num.format(m.pnl)}</p>)}</details>
        <details><summary>Simulated fills ({result.detail.fills.length})</summary>{result.detail.fills.map(f=><p key={f.order_id+f.session}>{f.session} · {f.side} {f.quantity} @ ${num.format(f.price)} · Fee ${num.format(f.fee)}</p>)}</details>
      </section>}
    </>}
    <QuantStudyControls scope={{projectId,deckId,cardId}} selected={studyId}
      reference={{ticker:design.ticker||result?.markets[0]||'',bot:design.bot}} onOpen={(id,d)=>{
      setStudyId(id);setCohort(null);select('');setError('');setResult(undefined);setOnlyFront(false);setView('Bubble chart');
      setDesign(d?{ticker:d.ticker,bot:d.bot+'/long',parameters:{},objectives:d.objectives,limits:d.limits}:initial);
    }}/>
  </section>;
}
